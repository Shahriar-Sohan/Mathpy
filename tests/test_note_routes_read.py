"""TDD tests for NOTES-04A: the standalone read-only notebook note API.

Contract under test
-------------------
* ``create_note_router`` takes exactly one trusted ``connection_scope``
  callable returning a context manager that yields a caller-owned SQLite
  connection and leaves open/close/commit/rollback ownership to that scope;
* the router's FastAPI read surface is exactly the relative routes
  ``GET ''`` and ``GET /{note_id}``; the router is mounted only inside these
  tests, under the planned ``/api/notes`` prefix. ``GET /api/notes`` is the
  canonical URL and answers without a redirect; no production app or
  migration is touched;
* ``GET ''`` returns explicitly ``{"items": [{"note_id", "title",
  "revision"}], "next_after_id"}`` from the existing ``note_store`` page:
  a list never selects, returns or even reads the body column;
* ``limit`` defaults to 20 and accepts only canonical ASCII decimal text in
  ``1..50``; ``after_id`` is an optional exact canonical lower-case UUID v4
  keyset cursor, and pagination is exclusive, ordered and bounded;
* ``GET /{note_id}`` returns exactly ``{note_id, title, body, revision}``;
  an absent note is a fixed generic 404, while a malformed path id is a
  fixed generic 422 and opens no connection;
* malformed, repeated or oversized query values answer a fixed, content-free
  422 before any connection opens, and no rejected text is reflected;
* a missing schema, SQLite/integrity error, closed connection, broken scope
  or malformed stored row answers a fixed, content-free 503 - never an empty
  page and never a 404 for a note that might exist;
* successful list and detail responses carry ``Cache-Control: no-store``;
* both routes are synchronous, so the scope's enter/read/exit runs on a
  worker thread distinct from the ASGI event loop.

Every test uses a disposable file-backed SQLite database under ``tmp_path``
with the ``learner_notes`` schema created directly by this test module. No
production migration, app factory, default database, network or live data is
touched.
"""
from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from mathmentor.note_routes import (
    DEFAULT_LIST_LIMIT,
    INVALID_NOTE_REQUEST_DETAIL,
    MAX_LIST_LIMIT,
    NOTE_NOT_FOUND_DETAIL,
    NOTE_STORAGE_FAILURE_DETAIL,
    create_note_router,
)

SCHEMA = """
CREATE TABLE learner_notes (
    note_id TEXT PRIMARY KEY NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 1)
)
"""

TABLE = "learner_notes"
BODY_SENTINEL = "SECRET-LEARNER-BODY-TEXT"
QUERY_SENTINEL = 'SENTINEL<script>alert("leak")</script>'
REJECTED_SENTINEL = "sentinel-rejected-value"


# --- helpers ----------------------------------------------------------------


def _note_id(value: int) -> str:
    """Return a deterministic canonical lower-case UUID v4 string."""
    return str(uuid.UUID(int=value, version=4))


def _with_character_at(value: str, index: int, character: str) -> str:
    return value[:index] + character + value[index + 1 :]


VALID_ID = _note_id(0xDEADBEEF)
INVALID_IDS = [
    "not-a-uuid",
    VALID_ID.upper(),
    "{" + VALID_ID + "}",
    VALID_ID.replace("-", ""),
    "urn:uuid:" + VALID_ID,
    VALID_ID + " ",
    # Same shape, but the version nibble is not 4.
    _with_character_at(VALID_ID, 14, "5"),
    # Same version, but the RFC 4122 variant nibble is not 8/9/a/b.
    _with_character_at(VALID_ID, 19, "0"),
    "0" * 36,
    "x" * 100,
]


def _create_db(path, schema: str | None = SCHEMA) -> None:
    """Create one disposable database, optionally with the notes schema."""
    conn = sqlite3.connect(str(path))
    try:
        if schema is not None:
            conn.execute(schema)
        conn.commit()
    finally:
        conn.close()


def _seed_rows(path, rows) -> None:
    """Seed exact stored rows directly, as the schema owner may do."""
    conn = sqlite3.connect(str(path))
    try:
        conn.executemany(
            "INSERT INTO learner_notes (note_id, title, body, revision)"
            " VALUES (?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def _tables(path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        conn.close()


def _raw_rows(path):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(
            "SELECT note_id, title, body, revision FROM learner_notes"
            " ORDER BY note_id COLLATE BINARY"
        ).fetchall()
    finally:
        conn.close()


class RecordingScope:
    """A trusted scope opening one fresh explicit connection per request."""

    def __init__(self, path) -> None:
        self.path = path
        self.opened = 0
        self.closed = 0
        self.connections: list[sqlite3.Connection] = []

    @contextmanager
    def __call__(self):
        self.opened += 1
        conn = sqlite3.connect(str(self.path))
        self.connections.append(conn)
        try:
            yield conn
        finally:
            self.closed += 1
            conn.close()


def _app(scope):
    """Mount the router only here, under the planned production prefix."""
    app = FastAPI()
    app.include_router(create_note_router(scope), prefix="/api/notes")
    return app


def _item(note_id: str, title: str, revision: int) -> dict:
    return {"note_id": note_id, "title": title, "revision": revision}


def _detail(note_id: str, title: str, body: str, revision: int) -> dict:
    return {
        "note_id": note_id,
        "title": title,
        "body": body,
        "revision": revision,
    }


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "learner-notes.sqlite3"
    _create_db(path)
    return path


# --- factory / route shape --------------------------------------------------


def test_factory_requires_a_callable_connection_scope():
    with pytest.raises(TypeError):
        create_note_router(None)  # type: ignore[arg-type]


def test_router_carries_exactly_the_two_relative_get_paths():
    def unused_scope():
        raise AssertionError("connection_scope must not be called")

    router = create_note_router(unused_scope)
    # The create operation is a standard FastAPI route too, so the read
    # surface is selected by method rather than by excluding POST routes.
    routes = [
        route
        for route in router.routes
        if isinstance(route, APIRoute) and "GET" in (route.methods or set())
    ]

    assert len(routes) == 2
    assert {route.path for route in routes} == {"", "/{note_id}"}
    for route in routes:
        # Starlette adds HEAD automatically for GET; no read route is mutable.
        assert route.methods <= {"GET", "HEAD"}


def test_canonical_mount_url_is_served_without_redirect(db_path):
    scope = RecordingScope(db_path)
    app = FastAPI()
    app.include_router(create_note_router(scope), prefix="/api/notes")

    with TestClient(app) as client:
        canonical = client.get("/api/notes", follow_redirects=False)
        slash = client.get("/api/notes/", follow_redirects=False)

    assert canonical.status_code == 200, canonical.text
    assert canonical.history == []
    assert canonical.headers.get("location") is None
    assert canonical.json() == {"items": [], "next_after_id": None}

    # The single trailing slash is normalized to the canonical URL, proving
    # the route is the prefix itself rather than a separate "" child.
    assert slash.status_code == 307, slash.text
    assert slash.headers["location"].endswith("/api/notes")


# --- list: empty and pure-read ---------------------------------------------


def test_empty_list_returns_empty_page_without_extra_schema(db_path):
    scope = RecordingScope(db_path)
    with TestClient(_app(scope)) as client:
        response = client.get("/api/notes")

    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "next_after_id": None}
    assert response.headers["cache-control"] == "no-store"
    assert (scope.opened, scope.closed) == (1, 1)
    assert _tables(db_path) == {TABLE}
    assert _raw_rows(db_path) == []


# --- list: exact summary shape and body exclusion ---------------------------


def test_list_returns_explicit_summaries_in_ascending_binary_id_order(db_path):
    rows = [
        (_note_id(3), "Third note", BODY_SENTINEL + "-3", 3),
        (_note_id(1), "First note", BODY_SENTINEL + "-1", 1),
        (_note_id(2), "Second note", BODY_SENTINEL + "-2", 2),
    ]
    _seed_rows(db_path, rows)
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        response = client.get("/api/notes")

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "items": [
            _item(_note_id(1), "First note", 1),
            _item(_note_id(2), "Second note", 2),
            _item(_note_id(3), "Third note", 3),
        ],
        "next_after_id": None,
    }
    for item in response.json()["items"]:
        assert set(item) == {"note_id", "title", "revision"}
        assert "body" not in item

    # No learner body text is reflected by a summary list.
    assert BODY_SENTINEL not in response.text
    assert "body" not in response.text


def test_list_never_reads_the_body_column(db_path):
    _seed_rows(
        db_path,
        [
            (_note_id(1), "One", BODY_SENTINEL + "-1", 1),
            (_note_id(2), "Two", BODY_SENTINEL + "-2", 1),
        ],
    )
    body_reads: list[str] = []

    @contextmanager
    def no_body_scope():
        conn = sqlite3.connect(str(db_path))

        def authorizer(action, arg1, arg2, database, trigger):
            if (
                action == sqlite3.SQLITE_READ
                and arg1 == TABLE
                and arg2 == "body"
            ):
                body_reads.append(arg2)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorizer)
        try:
            yield conn
        finally:
            conn.set_authorizer(None)
            conn.close()

    with TestClient(_app(no_body_scope)) as client:
        response = client.get("/api/notes")

    assert response.status_code == 200, response.text
    assert body_reads == []
    assert [item["note_id"] for item in response.json()["items"]] == [
        _note_id(1),
        _note_id(2),
    ]


# --- list: pagination -------------------------------------------------------


def test_pagination_is_exclusive_bounded_and_cursor_points_at_last_item(db_path):
    _seed_rows(
        db_path,
        [
            (_note_id(number), f"Note {number}", f"Body {number}", number)
            for number in [5, 1, 4, 2, 3]
        ],
    )
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        first = client.get("/api/notes", params={"limit": "2"})
        assert first.status_code == 200, first.text
        assert [item["note_id"] for item in first.json()["items"]] == [
            _note_id(1),
            _note_id(2),
        ]
        assert first.json()["next_after_id"] == _note_id(2)

        second = client.get(
            "/api/notes",
            params={"limit": "2", "after_id": first.json()["next_after_id"]},
        )
        assert second.status_code == 200, second.text
        assert [item["note_id"] for item in second.json()["items"]] == [
            _note_id(3),
            _note_id(4),
        ]
        assert second.json()["next_after_id"] == _note_id(4)

        third = client.get(
            "/api/notes",
            params={"limit": "2", "after_id": second.json()["next_after_id"]},
        )
        assert third.status_code == 200, third.text
        assert [item["note_id"] for item in third.json()["items"]] == [
            _note_id(5)
        ]
        assert third.json()["next_after_id"] is None

        # A canonical but unknown cursor is valid keyset paging.
        unknown = client.get(
            "/api/notes", params={"limit": "10", "after_id": _note_id(3)}
        )
        assert unknown.status_code == 200, unknown.text
        assert [item["note_id"] for item in unknown.json()["items"]] == [
            _note_id(4),
            _note_id(5),
        ]
        assert unknown.json()["next_after_id"] is None


def test_default_limit_is_twenty_and_exact_boundaries_are_accepted(db_path):
    numbers = list(range(1, 22))
    _seed_rows(
        db_path,
        [
            (_note_id(number), f"Note {number}", f"Body {number}", 1)
            for number in numbers
        ],
    )
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        default_page = client.get("/api/notes")
        assert default_page.status_code == 200, default_page.text
        default_body = default_page.json()
        assert DEFAULT_LIST_LIMIT == 20
        assert len(default_body["items"]) == 20
        assert [item["note_id"] for item in default_body["items"]] == [
            _note_id(number) for number in range(1, 21)
        ]
        assert default_body["next_after_id"] == _note_id(20)

        remainder = client.get(
            "/api/notes", params={"after_id": default_body["next_after_id"]}
        )
        assert remainder.status_code == 200, remainder.text
        assert [item["note_id"] for item in remainder.json()["items"]] == [
            _note_id(21)
        ]
        assert remainder.json()["next_after_id"] is None

        smallest = client.get("/api/notes", params={"limit": "1"})
        assert smallest.status_code == 200, smallest.text
        assert len(smallest.json()["items"]) == 1

        largest = client.get("/api/notes", params={"limit": str(MAX_LIST_LIMIT)})
        assert largest.status_code == 200, largest.text
        assert largest.json() == {
            "items": [
                _item(_note_id(number), f"Note {number}", 1)
                for number in numbers
            ],
            "next_after_id": None,
        }


# --- list: query validation -------------------------------------------------


@pytest.mark.parametrize(
    "bad_limit",
    [
        "",
        " ",
        "0",
        "51",
        "100",
        "-1",
        "+1",
        "1.5",
        "1e1",
        "01",
        "0001",
        "20 ",
        " 20",
        "２0",
        "9" * 100,
        QUERY_SENTINEL,
    ],
)
def test_malformed_limit_is_generic_422_and_never_opens_a_connection(
    db_path, bad_limit
):
    scope = RecordingScope(db_path)
    with TestClient(_app(scope)) as client:
        response = client.get("/api/notes", params={"limit": bad_limit})

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
    assert QUERY_SENTINEL not in response.text
    assert "invalid" in response.json()["detail"]
    assert scope.opened == 0
    assert _raw_rows(db_path) == []


@pytest.mark.parametrize("bad_after_id", INVALID_IDS)
def test_malformed_after_id_is_generic_422_and_never_opens_a_connection(
    db_path, bad_after_id
):
    scope = RecordingScope(db_path)
    with TestClient(_app(scope)) as client:
        response = client.get(
            "/api/notes", params={"after_id": bad_after_id}
        )

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
    assert bad_after_id not in response.text
    assert scope.opened == 0
    assert _raw_rows(db_path) == []


@pytest.mark.parametrize(
    "query",
    [
        "limit=1&limit=2",
        "limit=1&limit=1",
        f"after_id={_note_id(1)}&after_id={_note_id(2)}",
        f"limit=1&after_id={_note_id(1)}&after_id={_note_id(2)}",
    ],
)
def test_repeated_query_parameters_are_generic_422_without_reflection(
    db_path, query
):
    scope = RecordingScope(db_path)
    with TestClient(_app(scope)) as client:
        response = client.get(f"/api/notes?{query}")

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
    # The exact generic body proves no accepted/rejected value was reflected.
    assert response.text == '{"detail":"invalid notebook note request"}'
    assert scope.opened == 0


# --- detail -----------------------------------------------------------------


def test_detail_returns_exact_record_with_no_store(db_path):
    note_id = _note_id(1)
    title = "Équations différentielles — 微分方程式"
    body = "Résumé:\nπ ≈ 3.14159\n数学 📐\n\tindented  \n<b>&amp;</b>"
    _seed_rows(db_path, [(note_id, title, body, 7)])
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        response = client.get(f"/api/notes/{note_id}")

    assert response.status_code == 200, response.text
    assert response.json() == _detail(note_id, title, body, 7)
    assert set(response.json()) == {"note_id", "title", "body", "revision"}
    assert response.headers["cache-control"] == "no-store"
    assert (scope.opened, scope.closed) == (1, 1)


def test_detail_reads_fresh_committed_state_on_a_new_connection(db_path):
    note_id = _note_id(1)
    _seed_rows(db_path, [(note_id, "Original title", "Original body.", 1)])
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        before = client.get(f"/api/notes/{note_id}")
        assert before.status_code == 200, before.text
        assert before.json() == _detail(
            note_id, "Original title", "Original body.", 1
        )

        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "UPDATE learner_notes SET title = ?, body = ?, revision = ?"
                " WHERE note_id = ?",
                ("Revised title", "Revised body.\nSecond line.", 2, note_id),
            )
            conn.commit()
        finally:
            conn.close()

        after = client.get(f"/api/notes/{note_id}")
        assert after.status_code == 200, after.text
        assert after.json() == _detail(
            note_id,
            "Revised title",
            "Revised body.\nSecond line.",
            2,
        )

        listed = client.get("/api/notes")
        assert listed.status_code == 200, listed.text
        assert listed.json() == {
            "items": [_item(note_id, "Revised title", 2)],
            "next_after_id": None,
        }

    # Each request entered the trusted scope once and got its own fresh
    # connection; the router kept no connection or cached record.
    assert (scope.opened, scope.closed) == (3, 3)
    assert scope.connections[0] is not scope.connections[1]
    assert scope.connections[1] is not scope.connections[2]


def test_missing_note_is_generic_404_without_echoing_the_id(db_path):
    note_id = _note_id(9)
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        response = client.get(f"/api/notes/{note_id}")

    assert response.status_code == 404, response.text
    assert response.json() == {"detail": NOTE_NOT_FOUND_DETAIL}
    assert note_id not in response.text
    assert (scope.opened, scope.closed) == (1, 1)


@pytest.mark.parametrize("bad_note_id", INVALID_IDS)
def test_malformed_detail_id_is_generic_422_and_never_opens_a_connection(
    db_path, bad_note_id
):
    scope = RecordingScope(db_path)
    with TestClient(_app(scope)) as client:
        response = client.get(f"/api/notes/{bad_note_id}")

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
    assert bad_note_id not in response.text
    assert scope.opened == 0


# --- failure sanitisation ---------------------------------------------------


def test_missing_schema_is_generic_503_for_list_and_detail(tmp_path):
    path = tmp_path / "empty.sqlite3"
    _create_db(path, schema=None)
    scope = RecordingScope(path)

    with TestClient(_app(scope)) as client:
        listed = client.get("/api/notes")
        detailed = client.get(f"/api/notes/{_note_id(1)}")

    for response in (listed, detailed):
        assert response.status_code == 503, response.text
        assert response.json() == {"detail": NOTE_STORAGE_FAILURE_DETAIL}
        assert "no such table" not in response.text
        assert TABLE not in response.text
        assert "OperationalError" not in response.text

    assert (scope.opened, scope.closed) == (2, 2)
    assert _tables(path) == set()


def test_malformed_stored_row_is_generic_503_without_leaking_text(db_path):
    malformed_id = _note_id(1)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO learner_notes (note_id, title, body, revision)"
            " VALUES (?, ?, ?, ?)",
            (malformed_id, b"SECRET-TITLE-BYTES", BODY_SENTINEL, 1),
        )
        conn.commit()
    finally:
        conn.close()
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        listed = client.get("/api/notes")
        detailed = client.get(f"/api/notes/{malformed_id}")

    for response in (listed, detailed):
        assert response.status_code == 503, response.text
        assert response.json() == {"detail": NOTE_STORAGE_FAILURE_DETAIL}
        assert BODY_SENTINEL not in response.text
        assert "SECRET" not in response.text
        assert "malformed" not in response.text

    assert (scope.opened, scope.closed) == (2, 2)


@pytest.mark.parametrize(
    "error_type", [sqlite3.OperationalError, sqlite3.IntegrityError]
)
@pytest.mark.parametrize("url", ["/api/notes", "/api/notes/" + _note_id(1)])
def test_scope_failure_is_generic_503_without_leaking_detail(url, error_type):
    secret = "sentinel-database-error-text"

    def broken_scope():
        raise error_type(secret)

    with TestClient(_app(broken_scope)) as client:
        response = client.get(url)

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_STORAGE_FAILURE_DETAIL}
    assert secret not in response.text
    assert error_type.__name__ not in response.text


def test_closed_connection_is_generic_503_not_an_empty_page(db_path):
    @contextmanager
    def closed_scope():
        conn = sqlite3.connect(str(db_path))
        conn.close()
        try:
            yield conn
        finally:
            conn.close()

    with TestClient(_app(closed_scope)) as client:
        response = client.get("/api/notes")

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_STORAGE_FAILURE_DETAIL}
    assert "closed" not in response.text
    assert "items" not in response.json()


def test_scope_failure_never_turns_missing_note_into_a_404(db_path):
    secret = "sentinel-database-error-text"

    def broken_scope():
        raise sqlite3.IntegrityError(secret)

    with TestClient(_app(broken_scope)) as client:
        response = client.get(f"/api/notes/{_note_id(7)}")

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_STORAGE_FAILURE_DETAIL}
    assert secret not in response.text


# --- synchronous handler / connection lifecycle -----------------------------


def test_scope_runs_on_a_worker_thread_not_the_event_loop(db_path):
    note_id = _note_id(1)
    _seed_rows(db_path, [(note_id, "Threaded note", "Threaded body.", 1)])
    events: list[tuple[str, int]] = []

    @contextmanager
    def scope():
        events.append(("enter", threading.get_ident()))
        conn = sqlite3.connect(str(db_path))
        try:
            yield conn
        finally:
            events.append(("exit", threading.get_ident()))
            conn.close()

    app = FastAPI()
    loop_threads: list[int] = []

    @app.middleware("http")
    async def record_event_loop_thread(request, call_next):
        loop_threads.append(threading.get_ident())
        return await call_next(request)

    app.include_router(create_note_router(scope), prefix="/api/notes")

    with TestClient(app) as client:
        listed = client.get("/api/notes")
        detailed = client.get(f"/api/notes/{note_id}")

    assert listed.status_code == 200, listed.text
    assert detailed.status_code == 200, detailed.text
    assert len(loop_threads) == 2
    assert [phase for phase, _ in events] == [
        "enter",
        "exit",
        "enter",
        "exit",
    ]
    assert events[0][1] == events[1][1]
    assert events[2][1] == events[3][1]
    assert events[0][1] != loop_threads[0]
    assert events[2][1] != loop_threads[1]
