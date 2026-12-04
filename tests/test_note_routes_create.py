"""TDD tests for NOTES-04B: bounded, transactional note creation.

Contract under test
-------------------
* ``POST /api/notes`` is the only mutating operation on the standalone
  router. It is served at the relative empty path, so the canonical URL is
  the mount prefix itself. No PUT, PATCH, DELETE or mount is added, and the
  NOTES-04A read routes keep their exact shape and behaviour;
* the request must declare ``application/json`` (an explicit
  ``charset=utf-8`` parameter is tolerated, every other media type or
  parameter is a fixed 415 answered before the body is streamed);
* the body is read as a bounded stream: more than 208 KiB answers a fixed
  413 before any connection is opened, while an exact 208 KiB body is still
  accepted;
* malformed UTF-8, malformed JSON, duplicate JSON keys, a non-object
  document, missing/extra/non-text members and invalid note fields all
  answer the same fixed 422 before any connection is opened;
* the note id must already be the exact canonical lower-case UUID v4 used by
  ``mathmentor.note_store``, and title/body go through the existing
  ``mathmentor.note_fields`` validator, again before the database is opened;
* the synchronous database phase runs in a threadpool on a trusted,
  freshly-opened caller-owned SQLite connection. The route uses
  ``with conn:`` so a validated write is committed exactly once and an
  exception rolls the whole write back; a connection that arrives with a
  caller transaction already open is refused with a generic 503;
* ``mathmentor.note_store.create_note`` provides immutable idempotency:
  a new note and an identical resend both answer 200 with exactly the stored
  ``{note_id, title, body, revision}`` shape and ``Cache-Control: no-store``;
  a re-used id with a different payload answers a fixed 409 and never
  overwrites; any database/scope failure answers a fixed 503;
* no response reflects submitted text or raw exception text, including
  private learner title/body sentinels.

Every test uses a disposable file-backed SQLite database under ``tmp_path``
with the ``learner_notes`` schema created directly by this test module. No
production migration, app factory, default database, network or live data is
touched.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from typing import Literal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Mount

from mathmentor.note_routes import (
    INVALID_NOTE_REQUEST_DETAIL,
    MAX_NOTE_REQUEST_BODY_BYTES,
    NOTE_CONFLICT_DETAIL,
    NOTE_CREATE_FAILURE_DETAIL,
    NOTE_NOT_FOUND_DETAIL,
    NOTE_PAYLOAD_TOO_LARGE_DETAIL,
    UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL,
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
TITLE_SENTINEL = "SECRET-LEARNER-TITLE-TEXT"
BODY_SENTINEL = "SECRET-LEARNER-BODY-TEXT"
ERROR_SENTINEL = "sentinel-private-error-text"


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
    VALID_ID + "\n",
    # Same shape, but the version nibble is not 4.
    _with_character_at(VALID_ID, 14, "5"),
    # Same version, but the RFC 4122 variant nibble is not 8/9/a/b.
    _with_character_at(VALID_ID, 19, "0"),
    "0" * 36,
    "x" * 100,
]


def _json_bytes(payload: object) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _payload(note_id: str = VALID_ID, title: str = "A note", body: str = "Body."):
    return {"note_id": note_id, "title": title, "body": body}


def _create_db(path) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(SCHEMA)
        conn.commit()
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


def _row_count(path) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT COUNT(*) FROM learner_notes").fetchone()[0]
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


# --- route shape and method surface -----------------------------------------


def test_router_exposes_exact_method_path_pairs_without_other_write_routes():
    def unused_scope():
        raise AssertionError("connection_scope must not be called")

    router = create_note_router(unused_scope)

    # A flat APIRouter: no mounted child, no trailing-slash child route.
    assert not any(isinstance(route, Mount) for route in router.routes)

    paths = set()
    all_methods = set()
    pairs = set()
    for route in router.routes:
        methods = set(getattr(route, "methods", None) or set())
        path = getattr(route, "path", None)
        assert methods, f"route {path!r} exposes no methods"
        assert path is not None
        all_methods |= methods
        paths.add(path)
        for method in methods:
            pairs.add((method, path))

    # Exactly the read/create/update surface; no DELETE/PATCH (or any other)
    # route is registered. The empty path is the mount prefix itself, so the
    # canonical URL is served without a trailing-slash redirect.
    assert all_methods <= {"GET", "POST", "PUT"}
    assert "DELETE" not in all_methods
    assert "PATCH" not in all_methods
    assert paths == {"", "/{note_id}"}
    assert pairs == {
        ("GET", ""),
        ("GET", "/{note_id}"),
        ("POST", ""),
        ("PUT", "/{note_id}"),
    }


def test_openapi_exposes_canonical_post_and_create_is_served_without_redirect(
    db_path,
):
    scope = RecordingScope(db_path)
    app = _app(scope)

    # The generated schema describes the real create endpoint at the canonical
    # mount URL: exactly one POST path, and it is not a trailing-slash child.
    paths = app.openapi()["paths"]
    post_paths = [
        path for path, operations in paths.items() if "post" in operations
    ]
    assert post_paths == ["/api/notes"]
    assert paths["/api/notes"]["post"]["responses"]
    assert "post" not in paths.get("/api/notes/", {})

    with TestClient(app) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(_note_id(17))),
            headers={"Content-Type": "application/json"},
            follow_redirects=False,
        )

    assert response.status_code == 200, response.text
    assert response.history == []
    assert response.headers.get("location") is None
    assert response.json() == _detail(_note_id(17), "A note", "Body.", 1)
    assert scope.opened == 1


def test_put_patch_and_delete_are_not_served(db_path):
    scope = RecordingScope(db_path)
    with TestClient(_app(scope)) as client:
        for method in ("PUT", "PATCH", "DELETE"):
            response = client.request(
                method, "/api/notes", content=_json_bytes(_payload())
            )
            assert response.status_code == 405, (method, response.text)

    assert scope.opened == 0
    assert _raw_rows(db_path) == []


# --- create: stored shape, persistence and no-store --------------------------


def test_create_returns_stored_shape_and_persists_after_connection_reopen(
    db_path,
):
    scope = RecordingScope(db_path)
    note_id = _note_id(1)
    title = "  Équations différentielles — 微分方程式  "
    body = "Résumé:\r\nπ ≈ 3.14159\r数学 📐\n\t<b>&amp;</b>"
    expected_title = "Équations différentielles — 微分方程式"
    expected_body = "Résumé:\nπ ≈ 3.14159\n数学 📐\n\t<b>&amp;</b>"

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(note_id, title, body)),
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 200, response.text
        assert response.json() == _detail(
            note_id, expected_title, expected_body, 1
        )
        assert set(response.json()) == {"note_id", "title", "body", "revision"}
        assert response.headers["cache-control"] == "no-store"

        listed = client.get("/api/notes")
        assert listed.status_code == 200, listed.text
        assert listed.json() == {
            "items": [
                {
                    "note_id": note_id,
                    "title": expected_title,
                    "revision": 1,
                }
            ],
            "next_after_id": None,
        }

        detail = client.get(f"/api/notes/{note_id}")
        assert detail.status_code == 200, detail.text
        assert detail.json() == _detail(
            note_id, expected_title, expected_body, 1
        )

    assert (scope.opened, scope.closed) == (3, 3)
    assert _raw_rows(db_path) == [
        (note_id, expected_title, expected_body, 1)
    ]

    # A real close/reopen proves the write committed before the response.
    reopened = sqlite3.connect(str(db_path))
    try:
        assert reopened.execute(
            "SELECT note_id, title, body, revision FROM learner_notes"
            " WHERE note_id = ?",
            (note_id,),
        ).fetchone() == (note_id, expected_title, expected_body, 1)
    finally:
        reopened.close()


def test_identical_resend_is_200_idempotent_across_a_reopen(db_path):
    note_id = _note_id(2)
    first_scope = RecordingScope(db_path)
    with TestClient(_app(first_scope)) as client:
        first = client.post(
            "/api/notes",
            content=_json_bytes(_payload(note_id, "  Same title  ", "one\r\ntwo")),
            headers={"Content-Type": "application/json"},
        )
    assert first.status_code == 200, first.text
    expected = _detail(note_id, "Same title", "one\ntwo", 1)
    assert first.json() == expected
    assert _row_count(db_path) == 1

    second_scope = RecordingScope(db_path)
    with TestClient(_app(second_scope)) as client:
        second = client.post(
            "/api/notes",
            content=_json_bytes(_payload(note_id, "Same title", "one\ntwo")),
            headers={"Content-Type": "application/json"},
        )
        third = client.post(
            "/api/notes",
            content=_json_bytes(_payload(note_id, "  Same title  ", "one\r\ntwo")),
            headers={"Content-Type": "application/json"},
        )

    for response in (second, third):
        assert response.status_code == 200, response.text
        assert response.json() == expected
        assert response.headers["cache-control"] == "no-store"
    assert _raw_rows(db_path) == [(note_id, "Same title", "one\ntwo", 1)]


@pytest.mark.parametrize(
    "changed",
    [
        {"title": "Different title"},
        {"body": "Different body."},
        {"title": "Different title", "body": "Different body."},
    ],
)
def test_conflicting_payload_is_fixed_409_and_never_overwrites(db_path, changed):
    note_id = _note_id(3)
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        created = client.post(
            "/api/notes",
            content=_json_bytes(_payload(note_id, "Original title", "Original body.")),
            headers={"Content-Type": "application/json"},
        )
        assert created.status_code == 200, created.text

        conflict = client.post(
            "/api/notes",
            content=_json_bytes(
                _payload(
                    note_id,
                    changed.get("title", "Original title"),
                    changed.get("body", "Original body."),
                )
            ),
            headers={"Content-Type": "application/json"},
        )

    assert conflict.status_code == 409, conflict.text
    assert conflict.json() == {"detail": NOTE_CONFLICT_DETAIL}
    assert conflict.text == '{"detail":"' + NOTE_CONFLICT_DETAIL + '"}'
    assert note_id not in conflict.text
    assert _raw_rows(db_path) == [
        (note_id, "Original title", "Original body.", 1)
    ]


# --- content type -----------------------------------------------------------


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "application/json; charset=utf-8",
        "Application/JSON; Charset=UTF-8",
        'application/json;charset="utf-8"',
    ],
)
def test_json_content_type_with_optional_utf8_charset_is_accepted(
    db_path, content_type
):
    scope = RecordingScope(db_path)
    note_id = _note_id(4)

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(note_id)),
            headers={"Content-Type": content_type},
        )

    assert response.status_code == 200, response.text
    assert response.json() == _detail(note_id, "A note", "Body.", 1)
    assert scope.opened == 1


@pytest.mark.parametrize(
    "content_type",
    [
        None,
        "",
        "text/plain",
        "text/json",
        "application/x-www-form-urlencoded",
        "multipart/form-data; boundary=boundary",
        "application/json-patch+json",
        "application/json; charset=latin-1",
        "application/json; charset=utf-16",
        "application/json; charset",
        "application/json; charset=utf-8; charset=utf-8",
        "application/json; foo=bar",
        "application/json, text/plain",
    ],
)
def test_unsupported_content_type_is_fixed_415_without_a_connection(
    db_path, content_type
):
    scope = RecordingScope(db_path)
    headers = {} if content_type is None else {"Content-Type": content_type}

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(_note_id(5))),
            headers=headers,
        )

    assert response.status_code == 415, response.text
    assert response.json() == {"detail": UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL}
    assert response.text == (
        '{"detail":"' + UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL + '"}'
    )
    assert scope.opened == 0
    assert _raw_rows(db_path) == []


# --- bounded body -----------------------------------------------------------


def test_body_larger_than_208_kib_is_fixed_413_without_a_connection(db_path):
    scope = RecordingScope(db_path)
    oversized = b" " * (MAX_NOTE_REQUEST_BODY_BYTES + 1)

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=oversized,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 413, response.text
    assert response.json() == {"detail": NOTE_PAYLOAD_TOO_LARGE_DETAIL}
    assert scope.opened == 0
    assert _raw_rows(db_path) == []


def test_streamed_chunked_body_over_the_bound_is_413_without_a_connection(
    db_path,
):
    scope = RecordingScope(db_path)
    chunk = b" " * (64 * 1024)
    chunks = [chunk, chunk, chunk, chunk]  # 256 KiB, no Content-Length.

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=iter(chunks),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 413, response.text
    assert response.json() == {"detail": NOTE_PAYLOAD_TOO_LARGE_DETAIL}
    assert scope.opened == 0
    assert _raw_rows(db_path) == []


def test_exact_208_kib_body_is_accepted_and_one_more_byte_is_413(db_path):
    note_id = _note_id(6)
    encoded = _json_bytes(_payload(note_id))
    exact = encoded + b" " * (MAX_NOTE_REQUEST_BODY_BYTES - len(encoded))
    assert len(exact) == MAX_NOTE_REQUEST_BODY_BYTES
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        accepted = client.post(
            "/api/notes",
            content=exact,
            headers={"Content-Type": "application/json"},
        )
        over = client.post(
            "/api/notes",
            content=exact + b" ",
            headers={"Content-Type": "application/json"},
        )

    assert accepted.status_code == 200, accepted.text
    assert accepted.json() == _detail(note_id, "A note", "Body.", 1)
    assert over.status_code == 413, over.text
    assert over.json() == {"detail": NOTE_PAYLOAD_TOO_LARGE_DETAIL}
    assert scope.opened == 1
    assert _raw_rows(db_path) == [(note_id, "A note", "Body.", 1)]


def test_streamed_chunked_body_at_the_exact_bound_is_accepted(db_path):
    note_id = _note_id(18)
    encoded = _json_bytes(_payload(note_id))
    exact = encoded + b" " * (MAX_NOTE_REQUEST_BODY_BYTES - len(encoded))
    chunks = [exact[index : index + 65536] for index in range(0, len(exact), 65536)]
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=iter(chunks),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 200, response.text
    assert response.json() == _detail(note_id, "A note", "Body.", 1)
    assert scope.opened == 1
    assert _raw_rows(db_path) == [(note_id, "A note", "Body.", 1)]


# --- malformed JSON and invalid fields --------------------------------------


DUPLICATE_NOTE_ID = (
    '{"note_id": "' + VALID_ID + '", "note_id": "' + VALID_ID + '",'
    ' "title": "T", "body": "B"}'
).encode("utf-8")

MALFORMED_BODIES = [
    pytest.param(b"", id="empty-body"),
    pytest.param(b"{", id="truncated-json"),
    pytest.param(b"not json", id="not-json"),
    pytest.param(b"[]", id="top-level-array"),
    pytest.param(b'"text"', id="top-level-string"),
    pytest.param(b"null", id="top-level-null"),
    pytest.param(b"42", id="top-level-number"),
    pytest.param(
        _json_bytes(_payload()) + b" trailing", id="trailing-json-garbage"
    ),
    pytest.param(
        b'{"note_id": "' + VALID_ID.encode() + b'", "title": "bad \xff",'
        b' "body": "B"}',
        id="malformed-utf8",
    ),
    pytest.param(DUPLICATE_NOTE_ID, id="duplicate-note-id-key"),
    pytest.param(
        b'{"note_id": "' + VALID_ID.encode() + b'", "title": "T",'
        b' "body": "B", "body": "B2"}',
        id="duplicate-body-key",
    ),
    pytest.param(
        _json_bytes(
            {
                "note_id": VALID_ID,
                "title": "T",
                "body": "B",
                "extra": "value",
            }
        ),
        id="extra-key",
    ),
    pytest.param(
        _json_bytes({"note_id": VALID_ID, "title": "T"}), id="missing-body"
    ),
    pytest.param(
        _json_bytes({"title": "T", "body": "B"}), id="missing-note-id"
    ),
    pytest.param(
        _json_bytes({"note_id": VALID_ID, "body": "B"}), id="missing-title"
    ),
    pytest.param(
        _json_bytes({"note_id": 123, "title": "T", "body": "B"}),
        id="non-text-note-id",
    ),
    pytest.param(
        _json_bytes({"note_id": VALID_ID, "title": 123, "body": "B"}),
        id="non-text-title",
    ),
    pytest.param(
        _json_bytes({"note_id": VALID_ID, "title": "T", "body": None}),
        id="non-text-body",
    ),
    pytest.param(
        _json_bytes({"note_id": VALID_ID, "title": "two\nlines", "body": "B"}),
        id="title-with-newline",
    ),
    pytest.param(
        _json_bytes({"note_id": VALID_ID, "title": "   ", "body": "B"}),
        id="blank-title",
    ),
    pytest.param(
        _json_bytes({"note_id": VALID_ID, "title": "x" * 241, "body": "B"}),
        id="raw-title-over-bound",
    ),
    pytest.param(
        _json_bytes(
            {"note_id": VALID_ID, "title": "T", "body": "x" * 32001}
        ),
        id="raw-body-over-bound",
    ),
    pytest.param(
        _json_bytes({"note_id": VALID_ID, "title": "T", "body": " \r\n\t"}),
        id="blank-body",
    ),
    pytest.param(
        _json_bytes(
            {"note_id": VALID_ID, "title": "T", "body": "before\x00after"}
        ),
        id="body-with-nul",
    ),
    pytest.param(
        _json_bytes(
            {"note_id": VALID_ID, "title": "before\x00after", "body": "B"}
        ),
        id="title-with-nul",
    ),
    *[
        pytest.param(
            _json_bytes(_payload(bad_id)),
            id="invalid-id-" + str(index),
        )
        for index, bad_id in enumerate(INVALID_IDS)
    ],
]


@pytest.mark.parametrize("raw_body", MALFORMED_BODIES)
def test_malformed_or_invalid_payload_is_fixed_422_without_a_connection(
    db_path, raw_body
):
    scope = RecordingScope(db_path)

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
    assert response.text == '{"detail":"' + INVALID_NOTE_REQUEST_DETAIL + '"}'
    assert scope.opened == 0
    assert _raw_rows(db_path) == []


def test_private_payload_text_is_never_reflected_by_any_error(db_path):
    secret = TITLE_SENTINEL + " / " + BODY_SENTINEL
    scope = RecordingScope(db_path)
    responses = []

    with TestClient(_app(scope)) as client:
        # 422 from a non-canonical id containing private text.
        responses.append(
            client.post(
                "/api/notes",
                content=_json_bytes(
                    _payload(secret, TITLE_SENTINEL, BODY_SENTINEL)
                ),
                headers={"Content-Type": "application/json"},
            )
        )
        # 422 from invalid fields carrying sentinels.
        responses.append(
            client.post(
                "/api/notes",
                content=_json_bytes(
                    _payload(VALID_ID, TITLE_SENTINEL + "\x00", BODY_SENTINEL)
                ),
                headers={"Content-Type": "application/json"},
            )
        )
        # 415 with a private payload that must never be read or echoed.
        responses.append(
            client.post(
                "/api/notes",
                content=_json_bytes(
                    _payload(VALID_ID, TITLE_SENTINEL, BODY_SENTINEL)
                ),
                headers={"Content-Type": "text/plain"},
            )
        )
        # 413 with a private oversize payload.
        padded = _json_bytes(_payload(VALID_ID, TITLE_SENTINEL, BODY_SENTINEL))
        responses.append(
            client.post(
                "/api/notes",
                content=padded
                + b" " * (MAX_NOTE_REQUEST_BODY_BYTES + 1 - len(padded)),
                headers={"Content-Type": "application/json"},
            )
        )
        # 409 from a private conflicting payload.
        created = client.post(
            "/api/notes",
            content=_json_bytes(_payload(VALID_ID, "Original", "Original body.")),
            headers={"Content-Type": "application/json"},
        )
        assert created.status_code == 200, created.text
        responses.append(
            client.post(
                "/api/notes",
                content=_json_bytes(
                    _payload(VALID_ID, TITLE_SENTINEL, BODY_SENTINEL)
                ),
                headers={"Content-Type": "application/json"},
            )
        )

    assert [response.status_code for response in responses] == [
        422,
        422,
        415,
        413,
        409,
    ]
    for response in responses:
        assert TITLE_SENTINEL not in response.text
        assert BODY_SENTINEL not in response.text
        assert VALID_ID not in response.text
        assert "Traceback" not in response.text


# --- storage failures and transaction ownership -----------------------------


def test_missing_schema_is_fixed_503_and_never_created(tmp_path):
    path = tmp_path / "empty.sqlite3"
    sqlite3.connect(str(path)).close()
    scope = RecordingScope(path)

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(_note_id(7))),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_CREATE_FAILURE_DETAIL}
    assert "no such table" not in response.text
    assert TABLE not in response.text
    assert "OperationalError" not in response.text
    assert scope.opened == 1
    assert _tables(path) == set()


@pytest.mark.parametrize(
    "error_type", [sqlite3.OperationalError, sqlite3.IntegrityError]
)
def test_scope_failure_is_fixed_503_without_leaking_exception_text(
    db_path, error_type
):
    def broken_scope():
        raise error_type(ERROR_SENTINEL)

    with TestClient(_app(broken_scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(_note_id(8))),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_CREATE_FAILURE_DETAIL}
    assert ERROR_SENTINEL not in response.text
    assert error_type.__name__ not in response.text


def test_closed_connection_is_fixed_503(db_path):
    @contextmanager
    def closed_scope():
        conn = sqlite3.connect(str(db_path))
        conn.close()
        try:
            yield conn
        finally:
            conn.close()

    with TestClient(_app(closed_scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(_note_id(9))),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_CREATE_FAILURE_DETAIL}
    assert "closed" not in response.text


def test_scope_with_preexisting_transaction_is_refused_and_not_committed(
    db_path,
):
    incoming_id = _note_id(10)

    @contextmanager
    def dirty_scope():
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "INSERT INTO learner_notes (note_id, title, body, revision)"
                " VALUES (?, ?, ?, ?)",
                (incoming_id, "UNCOMMITTED TITLE", "UNCOMMITTED BODY", 1),
            )
            assert conn.in_transaction
            yield conn
        finally:
            conn.rollback()
            conn.close()

    with TestClient(_app(dirty_scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(_note_id(11))),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_CREATE_FAILURE_DETAIL}
    assert "transaction" not in response.text.lower()
    assert _raw_rows(db_path) == []


def test_write_exception_rolls_back_and_is_fixed_503_without_trigger_text(
    db_path,
):
    trigger_secret = "SENTINEL-TRIGGER-ERROR-TEXT"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "CREATE TRIGGER learner_notes_reject_blocked"
            " BEFORE INSERT ON learner_notes"
            " WHEN NEW.body = 'blocked body'"
            f" BEGIN SELECT RAISE(ABORT, '{trigger_secret}'); END"
        )
        conn.commit()
    finally:
        conn.close()
    scope = RecordingScope(db_path)
    note_id = _note_id(12)

    with TestClient(_app(scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(note_id, "Blocked title", "blocked body")),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_CREATE_FAILURE_DETAIL}
    assert trigger_secret not in response.text
    assert "blocked body" not in response.text
    assert scope.opened == 1
    assert _raw_rows(db_path) == []


def test_transaction_exit_failure_is_fixed_503_without_leaking_exception_text(
    db_path,
):
    class ExitFailingConnection(sqlite3.Connection):
        def __exit__(self, exc_type, exc, traceback) -> Literal[False]:
            # Roll back exactly what the route wrote, then fail the request
            # with private server text that must never reach the response.
            self.rollback()
            raise sqlite3.OperationalError(ERROR_SENTINEL)

    @contextmanager
    def exit_failing_scope():
        conn = sqlite3.connect(
            str(db_path), factory=ExitFailingConnection
        )
        try:
            yield conn
        finally:
            conn.close()

    with TestClient(_app(exit_failing_scope)) as client:
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(_note_id(13))),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 503, response.text
    assert response.json() == {"detail": NOTE_CREATE_FAILURE_DETAIL}
    assert ERROR_SENTINEL not in response.text
    assert "OperationalError" not in response.text
    # The transaction was rolled back, so the write is not durable.
    assert _raw_rows(db_path) == []


# --- synchronous database phase ---------------------------------------------


def test_database_phase_runs_in_a_threadpool_not_the_event_loop(db_path):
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
        response = client.post(
            "/api/notes",
            content=_json_bytes(_payload(_note_id(14))),
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 200, response.text
    assert len(loop_threads) == 1
    assert [phase for phase, _ in events] == ["enter", "exit"]
    assert events[0][1] == events[1][1]
    assert events[0][1] != loop_threads[0]
    assert _row_count(db_path) == 1


def test_created_note_detail_is_independently_readable_with_its_own_connection(
    db_path,
):
    note_id = _note_id(15)
    with TestClient(_app(RecordingScope(db_path))) as client:
        created = client.post(
            "/api/notes",
            content=_json_bytes(_payload(note_id, "Created", "Created body.")),
            headers={"Content-Type": "application/json"},
        )
        assert created.status_code == 200, created.text

    # A new app/scope/connection sees the committed row through the untouched
    # existing read detail route.
    with TestClient(_app(RecordingScope(db_path))) as client:
        detail = client.get(f"/api/notes/{note_id}")
        missing = client.get(f"/api/notes/{_note_id(16)}")

    assert detail.status_code == 200, detail.text
    assert detail.json() == _detail(note_id, "Created", "Created body.", 1)
    assert detail.headers["cache-control"] == "no-store"
    assert missing.status_code == 404
    assert missing.json() == {"detail": NOTE_NOT_FOUND_DETAIL}
