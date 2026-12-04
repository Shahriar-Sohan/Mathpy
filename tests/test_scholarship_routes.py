"""TDD tests for AWARD04-B/AWARD05-A: the scholarship deadline routes.

Contract under test
-------------------
* ``create_scholarship_router`` takes exactly one trusted ``connection_scope``
  callable returning a context manager that yields a caller-owned SQLite
  connection; the router never opens a default database and leaves the
  connection lifetime to that scope;
* the router carries exactly the relative routes ``GET /deadlines`` (read)
  and ``POST /deadlines`` (create) which the future app can mount under
  ``/api/scholarships``; it is not mounted in production here;
* ``limit`` defaults to 20 and accepts only integers in ``1..50``;
  ``after_award_id`` is an optional keyset cursor;
* the existing :func:`~mathmentor.scholarship_store.list_award_deadlines`
  page is returned verbatim — same items and ``next_after_award_id``;
* an absent schema reads as an empty page and is never created by a read;
* malformed query text or a malformed cursor answers a generic, content-free
  422 without opening a connection;
* ``POST`` requires the ``application/json`` request media type
  (case-insensitive; an optional UTF-8 ``charset`` parameter is allowed) and
  otherwise answers a fixed generic 415 before any body or database access;
* ``POST`` accepts only the explicit learner fields ``award_id``,
  ``display_name``, ``precision``, ``iso_value`` and ``source``; unknown
  fields, non-string values, non-canonical ISO text and a bounded oversized
  body are rejected with a generic 422/413 before any connection opens;
* a date requires a canonical plain ISO date; an instant requires a canonical
  offset-aware ISO datetime whose offset is retained; ``unknown`` carries no
  value; a known deadline requires ``source``; there is no guessed award;
* a new or identically repeated payload answers 200 with the stored record; a
  reused award id with different data answers a generic 409 and changes
  nothing;
* a connection-scope, database or stored-schema failure answers a generic 503
  — never an empty page and never the raw error text.

Every test uses a fresh, disposable ``sqlite3`` in-memory database. No
production/default learner database, app factory, migration or network is
touched.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import AbstractContextManager, contextmanager
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from mathmentor.scholarship_criteria import SourceReference
from mathmentor.scholarship_routes import (
    DEADLINE_BODY_TOO_LARGE_DETAIL,
    DEADLINE_CONFLICT_DETAIL,
    DEADLINE_STORAGE_FAILURE_DETAIL,
    DEADLINE_UNSUPPORTED_MEDIA_TYPE_DETAIL,
    DEADLINE_WRITE_FAILURE_DETAIL,
    INVALID_DEADLINE_QUERY_DETAIL,
    INVALID_DEADLINE_REQUEST_DETAIL,
    MAX_DEADLINE_BODY_BYTES,
    create_scholarship_router,
)
from mathmentor.scholarship_store import (
    get_award_deadline,
    list_award_deadlines,
    save_award_deadline,
)

REF = SourceReference("Awards Handbook", "2026.1")
SOURCE = {"reference": "Awards Handbook", "version": "2026.1"}
META_TABLE = "mathmentor_scholarship_deadline_meta"
QUERY_SENTINEL = 'SENTINEL<script>alert("leak")</script>'
REJECTED_SENTINEL = "sentinel-rejected-value"


# --- helpers ----------------------------------------------------------------


class RecordingScope:
    """A trusted scope that yields one explicit connection and records use."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self.entered = 0
        self.exited = 0

    @contextmanager
    def _manager(self):
        self.entered += 1
        try:
            yield self._conn
        finally:
            self.exited += 1

    def __call__(self):
        return self._manager()


def _app(scope):
    app = FastAPI()
    app.include_router(create_scholarship_router(scope))
    return app


def _save_date(conn, award_id: str, display_name: str):
    return save_award_deadline(
        conn,
        award_id=award_id,
        display_name=display_name,
        precision="date",
        deadline=date(2026, 6, 1),
        source=REF,
    )


def _date_payload(
    award_id: str = "alpha",
    display_name: str = "Alpha Award",
    iso_value: str = "2026-06-01",
    source=SOURCE,
):
    return {
        "award_id": award_id,
        "display_name": display_name,
        "precision": "date",
        "iso_value": iso_value,
        "source": source,
    }


def _instant_payload(
    award_id: str = "delta",
    display_name: str = "Delta Award",
    iso_value: str = "2026-06-01T13:30:00+05:30",
    source=SOURCE,
):
    return {
        "award_id": award_id,
        "display_name": display_name,
        "precision": "instant",
        "iso_value": iso_value,
        "source": source,
    }


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row[0] for row in rows}


@pytest.fixture()
def conn():
    """One explicit disposable in-memory database per test.

    ``check_same_thread=False`` lets FastAPI's synchronous endpoint run the
    read in TestClient's worker thread while the fixture owns the same
    explicit in-memory handle. No file-backed or default database is used.
    """
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    try:
        yield connection
    finally:
        connection.close()


# --- factory / route shape --------------------------------------------------


def test_factory_requires_a_callable_connection_scope():
    with pytest.raises(TypeError):
        create_scholarship_router(None)  # type: ignore[arg-type]


def test_router_is_relative_and_mountable_under_the_future_prefix(conn):
    scope = RecordingScope(conn)
    app = FastAPI()
    app.include_router(create_scholarship_router(scope), prefix="/api/scholarships")

    with TestClient(app) as client:
        mounted = client.get("/api/scholarships/deadlines")
        assert mounted.status_code == 200, mounted.text
        assert mounted.json() == {"items": [], "next_after_award_id": None}
        created = client.post(
            "/api/scholarships/deadlines", json=_date_payload()
        )
        assert created.status_code == 200, created.text
        assert created.json()["award_id"] == "alpha"
        # Both routes are relative: they do not exist without a prefix.
        assert client.get("/deadlines").status_code == 404
        assert client.post("/deadlines", json=_date_payload()).status_code == 404


def test_router_carries_exactly_the_relative_read_and_create_paths():
    def unused_scope() -> AbstractContextManager[sqlite3.Connection]:
        raise AssertionError("connection_scope must not be called")

    router = create_scholarship_router(unused_scope)
    routes = [route for route in router.routes if isinstance(route, APIRoute)]
    assert {route.path for route in routes} == {"/deadlines"}
    methods = {(route.path, method) for route in routes for method in route.methods}
    assert ("/deadlines", "GET") in methods
    assert ("/deadlines", "POST") in methods


# --- empty read -------------------------------------------------------------


def test_empty_database_returns_empty_page_without_creating_schema(conn):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.get("/deadlines")

    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "next_after_award_id": None}
    # A read is a pure read: no namespaced table and no global pragma change.
    assert _tables(conn) == set()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    # The injected scope owns exactly one enter/exit pair; the router neither
    # closes nor caches the connection.
    assert (scope.entered, scope.exited) == (1, 1)
    assert conn.execute("SELECT 1").fetchone() == (1,)


# --- exact page and continuation --------------------------------------------


def test_two_record_page_continuation_matches_the_store_exactly(conn):
    alpha = _save_date(conn, "alpha", "Alpha Award")
    bravo = _save_date(conn, "bravo", "Bravo Award")
    scope = RecordingScope(conn)

    with TestClient(_app(scope)) as client:
        first = client.get("/deadlines", params={"limit": "1"})
        assert first.status_code == 200, first.text
        assert first.json() == list_award_deadlines(conn, limit=1)
        assert first.json() == {
            "items": [alpha],
            "next_after_award_id": "alpha",
        }

        second = client.get(
            "/deadlines",
            params={"limit": "1", "after_award_id": "alpha"},
        )
        assert second.status_code == 200, second.text
        assert second.json() == list_award_deadlines(
            conn, limit=1, after_award_id="alpha"
        )
        assert second.json() == {
            "items": [bravo],
            "next_after_award_id": None,
        }

        # Omitted limit uses the documented default of 20.
        default_page = client.get("/deadlines")
        assert default_page.status_code == 200, default_page.text
        assert default_page.json() == {
            "items": [alpha, bravo],
            "next_after_award_id": None,
        }


# --- malformed query --------------------------------------------------------


@pytest.mark.parametrize(
    "params",
    [
        {"limit": "abc"},
        {"limit": ""},
        {"limit": "   "},
        {"limit": "0"},
        {"limit": "51"},
        {"limit": "-1"},
        {"limit": "1.5"},
        {"limit": "999999999999999999999999999999"},
        {"limit": QUERY_SENTINEL},
        {"after_award_id": ""},
        {"after_award_id": "   "},
        {"after_award_id": "x" * 513},
    ],
)
def test_malformed_query_is_generic_422_and_never_opens_a_connection(
    conn, params
):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.get("/deadlines", params=params)

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_DEADLINE_QUERY_DETAIL}
    # No supplied query text or framework validation detail is reflected.
    assert QUERY_SENTINEL not in response.text
    assert "script" not in response.text
    assert scope.entered == 0
    assert _tables(conn) == set()


def test_valid_page_boundaries_are_accepted(conn):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        assert client.get("/deadlines", params={"limit": "1"}).status_code == 200
        assert client.get("/deadlines", params={"limit": "50"}).status_code == 200


# --- storage failures -------------------------------------------------------


def test_partial_deadline_schema_is_generic_503_not_an_empty_page(conn):
    # An unversioned partial schema must fail closed, not read as empty.
    conn.execute(
        f"CREATE TABLE {META_TABLE} ("
        "  key TEXT PRIMARY KEY,"
        "  value TEXT NOT NULL"
        ") WITHOUT ROWID"
    )
    conn.execute(
        f"INSERT INTO {META_TABLE} (key, value) VALUES ('schema_version', '1')"
    )
    scope = RecordingScope(conn)

    with TestClient(_app(scope)) as client:
        response = client.get("/deadlines")

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": DEADLINE_STORAGE_FAILURE_DETAIL}
    assert "items" not in response.json()
    assert META_TABLE not in response.text
    assert "incomplete" not in response.text


def test_connection_scope_failure_is_generic_503_without_leaking_detail():
    secret = "sentinel-database-error-text"

    def broken_scope():
        raise sqlite3.OperationalError(secret)

    app = FastAPI()
    app.include_router(create_scholarship_router(broken_scope))

    with TestClient(app) as client:
        response = client.get("/deadlines")

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": DEADLINE_STORAGE_FAILURE_DETAIL}
    assert "items" not in response.json()
    assert secret not in response.text
    assert "OperationalError" not in response.text


def test_closed_database_is_generic_503_not_an_empty_page(conn):
    scope = RecordingScope(conn)
    conn.close()

    with TestClient(_app(scope)) as client:
        response = client.get("/deadlines")

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": DEADLINE_STORAGE_FAILURE_DETAIL}
    assert "items" not in response.json()
    assert "closed" not in response.text


# --- create: round trip -----------------------------------------------------


def _base_payload(**overrides):
    payload = {
        "award_id": "alpha",
        "display_name": "Alpha Award",
        "precision": "unknown",
    }
    payload.update(overrides)
    return payload


def test_post_date_round_trips_through_get(conn):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        created = client.post("/deadlines", json=_date_payload())
        assert created.status_code == 200, created.text
        expected = {
            "award_id": "alpha",
            "display_name": "Alpha Award",
            "precision": "date",
            "iso_value": "2026-06-01",
            "source": SOURCE,
            "payload_version": 1,
        }
        assert created.json() == expected

        page = client.get("/deadlines")
        assert page.status_code == 200, page.text
        assert page.json() == {"items": [expected], "next_after_award_id": None}

    assert get_award_deadline(conn, "alpha") == expected


def test_post_instant_preserves_the_supplied_offset(conn):
    iso_value = "2026-06-01T13:30:00+05:30"
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        created = client.post("/deadlines", json=_instant_payload())
        assert created.status_code == 200, created.text
        assert created.json()["iso_value"] == iso_value

        page = client.get("/deadlines")
        assert page.status_code == 200, page.text

    assert page.json()["items"][0]["iso_value"] == iso_value
    stored = get_award_deadline(conn, "delta")
    assert stored is not None
    assert stored["iso_value"] == iso_value
    assert datetime.fromisoformat(stored["iso_value"]).utcoffset() == timedelta(
        hours=5, minutes=30
    )


def test_post_unknown_precision_carries_no_value(conn):
    payload = {
        "award_id": "gamma",
        "display_name": "Gamma Award",
        "precision": "unknown",
    }
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        created = client.post("/deadlines", json=payload)
        assert created.status_code == 200, created.text
        page = client.get("/deadlines")

    body = created.json()
    assert body["precision"] == "unknown"
    assert body["iso_value"] is None
    assert body["source"] is None
    assert page.json() == {"items": [body], "next_after_award_id": None}


def test_create_scope_runs_off_the_event_loop_thread(conn):
    """The scope's enter, write and exit all run on a worker thread."""
    event_loop_threads: list[int] = []
    scope_threads: list[tuple[str, int]] = []

    @contextmanager
    def recording_scope():
        scope_threads.append(("enter", threading.get_ident()))
        try:
            yield conn
        finally:
            scope_threads.append(("exit", threading.get_ident()))

    app = FastAPI()

    @app.middleware("http")
    async def record_event_loop_thread(request, call_next):
        event_loop_threads.append(threading.get_ident())
        return await call_next(request)

    app.include_router(create_scholarship_router(recording_scope))

    with TestClient(app) as client:
        created = client.post("/deadlines", json=_date_payload())

    assert created.status_code == 200, created.text
    # Exactly one HTTP request passed the async middleware, and the scope
    # entered and left exactly once for the write.
    assert len(event_loop_threads) == 1
    assert [phase for phase, _ in scope_threads] == ["enter", "exit"]

    loop_thread = event_loop_threads[0]
    enter_thread = scope_threads[0][1]
    exit_thread = scope_threads[1][1]
    # Enter and exit share one worker thread, distinct from the ASGI loop.
    assert enter_thread == exit_thread
    assert enter_thread != loop_thread
    # The write completed on that worker thread and used only this
    # disposable in-memory database.
    assert get_award_deadline(conn, "alpha") == created.json()


def test_identical_post_is_idempotent_with_200(conn):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        first = client.post("/deadlines", json=_date_payload())
        second = client.post("/deadlines", json=_date_payload())
        page = client.get("/deadlines")

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json() == first.json()
    # The repeated write did not create a second record.
    assert page.json() == {
        "items": [first.json()],
        "next_after_award_id": None,
    }


def test_same_id_conflict_is_generic_409_and_leaves_the_record_unchanged(conn):
    conflicting = _date_payload(display_name=REJECTED_SENTINEL)
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        created = client.post("/deadlines", json=_date_payload())
        assert created.status_code == 200, created.text

        conflict = client.post("/deadlines", json=conflicting)
        assert conflict.status_code == 409, conflict.text
        assert conflict.json() == {"detail": DEADLINE_CONFLICT_DETAIL}
        assert REJECTED_SENTINEL not in conflict.text

        page = client.get("/deadlines")

    assert page.json()["items"] == [created.json()]
    assert get_award_deadline(conn, "alpha") == created.json()


# --- create: request media type --------------------------------------------


@pytest.mark.parametrize(
    "content_type",
    [
        None,
        "",
        "text/plain",
        "application/x-www-form-urlencoded",
        "application/json-patch+json",
        "application/json, text/plain",
        "application/json; charset=utf-16",
        "application/json; charset=iso-8859-1",
        "application/json; charset=",
        "application/json; charset",
        "application/json; boundary=x",
        "application/json; charset=utf-8; charset=utf-8",
        "text/plain; charset=utf-8",
    ],
)
def test_missing_or_non_json_media_type_is_generic_415_without_db_access(
    conn, content_type
):
    payload = json.dumps(_date_payload()).encode("utf-8")
    headers = {} if content_type is None else {"content-type": content_type}
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post("/deadlines", content=payload, headers=headers)

    assert response.status_code == 415, response.text
    assert response.json() == {"detail": DEADLINE_UNSUPPORTED_MEDIA_TYPE_DETAIL}
    # The rejected header and body text are not reflected back.
    assert "award_id" not in response.text
    assert scope.entered == 0
    assert _tables(conn) == set()


def test_duplicate_content_type_headers_are_generic_415_without_db_access(conn):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post(
            "/deadlines",
            content=json.dumps(_date_payload()).encode("utf-8"),
            headers=[
                ("content-type", "application/json"),
                ("content-type", "text/plain"),
            ],
        )

    assert response.status_code == 415, response.text
    assert response.json() == {"detail": DEADLINE_UNSUPPORTED_MEDIA_TYPE_DETAIL}
    assert scope.entered == 0
    assert _tables(conn) == set()


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "Application/JSON",
        "APPLICATION/JSON",
        "application/json;charset=utf-8",
        "application/json; charset=UTF-8",
        "application/json; Charset = Utf-8",
        'application/json; charset="utf-8"',
        "application/json ; charset = utf-8",
    ],
)
def test_json_media_type_with_optional_utf8_charset_is_accepted(conn, content_type):
    payload = json.dumps(_date_payload()).encode("utf-8")
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post(
            "/deadlines", content=payload, headers={"content-type": content_type}
        )

    assert response.status_code == 200, response.text
    assert response.json()["award_id"] == "alpha"
    assert scope.entered == 1
    assert get_award_deadline(conn, "alpha") == response.json()


def test_non_json_oversized_body_is_415_not_413_without_db_access(conn):
    body = b"x" * (MAX_DEADLINE_BODY_BYTES + 1)
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post(
            "/deadlines", content=body, headers={"content-type": "text/plain"}
        )

    assert response.status_code == 415, response.text
    assert response.json() == {"detail": DEADLINE_UNSUPPORTED_MEDIA_TYPE_DETAIL}
    assert b"xxxx" not in response.content
    assert scope.entered == 0
    assert _tables(conn) == set()


def test_get_deadlines_is_unaffected_by_the_create_media_type_boundary(conn):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.get("/deadlines", headers={"content-type": "text/plain"})

    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "next_after_award_id": None}
    assert scope.entered == 1


# --- create: malformed input ------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"award_id": "alpha", "display_name": "Alpha Award", "precision": "date"},
        _base_payload(precision="date", iso_value="2026-06-01", source=None),
        _base_payload(precision="date", iso_value="2026-6-1", source=SOURCE),
        _base_payload(precision="date", iso_value="2026-02-30", source=SOURCE),
        _base_payload(
            precision="date", iso_value="2026-06-01T00:00:00", source=SOURCE
        ),
        _base_payload(
            precision="instant", iso_value="2026-06-01T13:30:00", source=SOURCE
        ),
        _base_payload(
            precision="instant", iso_value="2026-06-01T13:30:00Z", source=SOURCE
        ),
        _base_payload(
            precision="instant",
            iso_value="2026-06-01 13:30:00+05:30",
            source=SOURCE,
        ),
        _base_payload(
            precision="instant", iso_value="2026-06-01T13:30+05:30", source=SOURCE
        ),
        _base_payload(precision="unknown", iso_value="2026-06-01"),
        _base_payload(precision="DATE", iso_value="2026-06-01", source=SOURCE),
        _base_payload(precision=1),
        _base_payload(extra=REJECTED_SENTINEL),
        _base_payload(award_id=1),
        _base_payload(award_id=""),
        _base_payload(award_id="   "),
        _base_payload(award_id="a" * 513),
        _base_payload(display_name="n" * 513),
        _base_payload(
            precision="date",
            iso_value="2026-06-01",
            source={"reference": "Awards Handbook"},
        ),
        _base_payload(
            precision="date",
            iso_value="2026-06-01",
            source={
                "reference": "Awards Handbook",
                "version": "2026.1",
                "extra": "x",
            },
        ),
        _base_payload(
            precision="date",
            iso_value="2026-06-01",
            source={"reference": 1, "version": "2026.1"},
        ),
        _base_payload(
            precision="date",
            iso_value="2026-06-01",
            source={"reference": "   ", "version": "2026.1"},
        ),
        _base_payload(precision="date", iso_value=20260601, source=SOURCE),
        _base_payload(
            precision="unknown",
            source={"reference": "Awards Handbook", "version": ""},
        ),
    ],
)
def test_malformed_create_payload_is_generic_422_without_db_access(conn, payload):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post("/deadlines", json=payload)

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_DEADLINE_REQUEST_DETAIL}
    assert scope.entered == 0
    assert _tables(conn) == set()


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"[]",
        b'"plain text"',
        b'{"award_id":"alpha","award_id":"beta",'
        b'"display_name":"Alpha","precision":"unknown"}',
        b"\xff\xfe",
        b'{"award_id":"alpha","display_name":"Alpha Award",'
        b'"precision":"unknown","extra":"sentinel-rejected-value"}',
    ],
)
def test_malformed_raw_create_body_is_generic_422_without_db_access(conn, body):
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post(
            "/deadlines",
            content=body,
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_DEADLINE_REQUEST_DETAIL}
    assert REJECTED_SENTINEL not in response.text
    assert scope.entered == 0
    assert _tables(conn) == set()


def test_oversized_create_body_is_generic_413_without_db_access(conn):
    body = (
        b'{"award_id":"'
        + b"a" * MAX_DEADLINE_BODY_BYTES
        + b'","display_name":"Alpha Award","precision":"unknown"}'
    )
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post(
            "/deadlines",
            content=body,
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 413, response.text
    assert response.json() == {"detail": DEADLINE_BODY_TOO_LARGE_DETAIL}
    assert b"aaaaaaaa" not in response.content
    assert scope.entered == 0
    assert _tables(conn) == set()


def test_streamed_oversized_create_body_is_bounded_without_content_length(conn):
    def chunks():
        yield b'{"award_id":"' + b"a" * (MAX_DEADLINE_BODY_BYTES // 2)
        yield b"a" * (MAX_DEADLINE_BODY_BYTES // 2 + 10)

    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post(
            "/deadlines",
            content=chunks(),
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 413, response.text
    assert response.json() == {"detail": DEADLINE_BODY_TOO_LARGE_DETAIL}
    assert scope.entered == 0
    assert _tables(conn) == set()


def test_rejected_create_never_echoes_the_supplied_text(conn):
    payload = {
        "award_id": "alpha",
        "display_name": REJECTED_SENTINEL,
        "precision": "date",  # known without source: rejected before storage
    }
    scope = RecordingScope(conn)
    with TestClient(_app(scope)) as client:
        response = client.post("/deadlines", json=payload)

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_DEADLINE_REQUEST_DETAIL}
    assert REJECTED_SENTINEL not in response.text
    assert scope.entered == 0


# --- create: storage failures ----------------------------------------------


def test_create_connection_scope_failure_is_generic_503_without_leaking_detail():
    secret = "sentinel-database-error-text"

    def broken_scope():
        raise sqlite3.OperationalError(secret)

    app = FastAPI()
    app.include_router(create_scholarship_router(broken_scope))

    with TestClient(app) as client:
        response = client.post("/deadlines", json=_date_payload())

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": DEADLINE_WRITE_FAILURE_DETAIL}
    assert secret not in response.text
    assert "OperationalError" not in response.text


def test_create_on_closed_database_is_generic_503(conn):
    scope = RecordingScope(conn)
    conn.close()

    with TestClient(_app(scope)) as client:
        response = client.post("/deadlines", json=_date_payload())

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": DEADLINE_WRITE_FAILURE_DETAIL}
    assert "closed" not in response.text
