"""TDD RED contract tests for NOTES-08B: revision-safe note edits (PUT).

Contract under test
-------------------
The mounted notebook note router (``create_app`` mounts it at
``/api/notes``) gains exactly one new operation alongside the existing
list/detail/create routes:

* ``PUT /api/notes/{note_id}`` takes a strict JSON object with exactly the
  keys ``title``, ``body`` and ``expected_revision`` and a canonical
  lower-case UUID v4 ``note_id`` path segment. ``expected_revision`` must be
  a real strict ``int`` (never ``bool``) in ``1..9007199254740991``;
* a successful change, verified against the stored ``expected_revision``,
  answers ``200`` with the stored record shape
  ``{note_id, title, body, revision}`` (revision incremented by exactly one)
  and ``Cache-Control: no-store``; an identical payload at the expected
  revision is a no-op answer 200 with the unchanged record;
* a stale ``expected_revision`` answers ``409`` even when the payload is
  identical to the stored record, and the row is never overwritten;
* an absent canonical id answers ``404``; an invalid body (including a
  boolean ``expected_revision``) answers a fixed, content-free ``422``; an
  oversized streamed body answers a fixed, content-free ``413``;
* failures never echo note ids, learner title/body text or raw error text.

These are red tests: the mounted router currently has no ``PUT`` operation,
so each test fails at the first ``PUT`` with the expected ``405`` before any
fixture or setup error is possible. Each app is built from the real
``create_app`` with an explicit disposable ``tmp_path`` SQLite database; no
production database, port or network is touched.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.note_routes import (
    INVALID_NOTE_REQUEST_DETAIL,
    MAX_NOTE_REQUEST_BODY_BYTES,
    NOTE_NOT_FOUND_DETAIL,
    NOTE_PAYLOAD_TOO_LARGE_DETAIL,
    UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL,
    create_note_router,
)
from mathmentor.note_store import MAX_REVISION

NOTE_ID = str(uuid.UUID(int=0x08B0B, version=4))
UNKNOWN_NOTE_ID = str(uuid.UUID(int=0x08B0C, version=4))
ORIGINAL_TITLE = "Original notebook title"
ORIGINAL_BODY = "Original body text.\nSecond line."
NEW_TITLE = "Changed notebook title"
NEW_BODY = "Changed body text.\nSecond line."
NOTE_URL = f"/api/notes/{NOTE_ID}"


@pytest.fixture()
def seeded_client(tmp_path):
    """One app over an explicit disposable database with a created note.

    The POST precondition is verified here, so a failure lands at the first
    PUT under test rather than in fixture setup.
    """
    db_path = tmp_path / "notes-update.sqlite3"
    app = create_app(db_path=db_path)
    assert app.state.store.db_path == db_path
    with TestClient(app) as client:
        created = client.post(
            "/api/notes",
            json={"note_id": NOTE_ID, "title": ORIGINAL_TITLE, "body": ORIGINAL_BODY},
        )
        assert created.status_code == 200, created.text
        assert created.json() == {
            "note_id": NOTE_ID,
            "title": ORIGINAL_TITLE,
            "body": ORIGINAL_BODY,
            "revision": 1,
        }
        yield client


def _assert_unchanged_original(client, detail_text):
    """The stored note is still the rev-1 original after the bad request."""
    detail = client.get(NOTE_URL)
    assert detail.status_code == 200, detail_text
    assert detail.json() == {
        "note_id": NOTE_ID,
        "title": ORIGINAL_TITLE,
        "body": ORIGINAL_BODY,
        "revision": 1,
    }


def test_changed_update_is_persisted_then_same_payload_is_noop_on_get(
    seeded_client,
):
    client = seeded_client

    changed = client.put(
        NOTE_URL,
        json={"title": NEW_TITLE, "body": NEW_BODY, "expected_revision": 1},
    )
    assert changed.status_code == 200, changed.text
    assert set(changed.json()) == {"note_id", "title", "body", "revision"}
    assert changed.json() == {
        "note_id": NOTE_ID,
        "title": NEW_TITLE,
        "body": NEW_BODY,
        "revision": 2,
    }
    assert changed.headers["cache-control"] == "no-store"

    persisted = client.get(NOTE_URL)
    assert persisted.status_code == 200, persisted.text
    assert persisted.json() == changed.json()

    noop = client.put(
        NOTE_URL,
        json={"title": NEW_TITLE, "body": NEW_BODY, "expected_revision": 2},
    )
    assert noop.status_code == 200, noop.text
    assert noop.json() == changed.json()
    assert noop.headers["cache-control"] == "no-store"

    after = client.get(NOTE_URL)
    assert after.status_code == 200, after.text
    assert after.json() == {
        "note_id": NOTE_ID,
        "title": NEW_TITLE,
        "body": NEW_BODY,
        "revision": 2,
    }


def test_stale_expected_revision_is_rejected_without_overwrite(seeded_client):
    client = seeded_client

    changed = client.put(
        NOTE_URL,
        json={"title": NEW_TITLE, "body": NEW_BODY, "expected_revision": 1},
    )
    assert changed.status_code == 200, changed.text

    # Same payload, stale expected revision: still a conflict, never a write.
    stale = client.put(
        NOTE_URL,
        json={"title": NEW_TITLE, "body": NEW_BODY, "expected_revision": 1},
    )
    assert stale.status_code == 409, stale.text
    assert set(stale.json()) == {"detail"}
    assert NOTE_ID not in stale.text
    assert NEW_TITLE not in stale.text
    assert NEW_BODY not in stale.text

    detail = client.get(NOTE_URL)
    assert detail.status_code == 200, detail.text
    assert detail.json() == {
        "note_id": NOTE_ID,
        "title": NEW_TITLE,
        "body": NEW_BODY,
        "revision": 2,
    }


def test_boolean_expected_revision_is_fixed_422_without_overwrite(
    seeded_client,
):
    client = seeded_client

    rejected = client.put(
        NOTE_URL,
        json={"title": NEW_TITLE, "body": NEW_BODY, "expected_revision": True},
    )
    assert rejected.status_code == 422, rejected.text
    assert rejected.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
    assert rejected.text == '{"detail":"' + INVALID_NOTE_REQUEST_DETAIL + '"}'
    assert NOTE_ID not in rejected.text
    assert NEW_TITLE not in rejected.text
    assert NEW_BODY not in rejected.text
    assert ORIGINAL_TITLE not in rejected.text
    assert ORIGINAL_BODY not in rejected.text

    detail = client.get(NOTE_URL)
    assert detail.status_code == 200, detail.text
    assert detail.json() == {
        "note_id": NOTE_ID,
        "title": ORIGINAL_TITLE,
        "body": ORIGINAL_BODY,
        "revision": 1,
    }


def test_absent_canonical_id_is_fixed_404_without_echo_or_mutation(
    seeded_client,
):
    client = seeded_client

    response = client.put(
        f"/api/notes/{UNKNOWN_NOTE_ID}",
        json={"title": NEW_TITLE, "body": NEW_BODY, "expected_revision": 1},
    )
    assert response.status_code == 404, response.text
    assert response.json() == {"detail": NOTE_NOT_FOUND_DETAIL}
    assert response.text == '{"detail":"' + NOTE_NOT_FOUND_DETAIL + '"}'
    assert UNKNOWN_NOTE_ID not in response.text
    assert NOTE_ID not in response.text
    assert NEW_TITLE not in response.text
    assert NEW_BODY not in response.text
    assert ORIGINAL_TITLE not in response.text
    assert ORIGINAL_BODY not in response.text

    _assert_unchanged_original(client, response.text)


def test_extra_json_member_is_fixed_422_without_mutation(seeded_client):
    client = seeded_client

    rejected = client.put(
        NOTE_URL,
        json={
            "title": NEW_TITLE,
            "body": NEW_BODY,
            "expected_revision": 1,
            "unexpected": "SECRET-EXTRA-FIELD-VALUE",
        },
    )
    assert rejected.status_code == 422, rejected.text
    assert rejected.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
    assert rejected.text == '{"detail":"' + INVALID_NOTE_REQUEST_DETAIL + '"}'
    assert NOTE_ID not in rejected.text
    assert NEW_TITLE not in rejected.text
    assert NEW_BODY not in rejected.text
    assert ORIGINAL_TITLE not in rejected.text
    assert ORIGINAL_BODY not in rejected.text
    assert "SECRET-EXTRA-FIELD-VALUE" not in rejected.text

    _assert_unchanged_original(client, rejected.text)


def test_oversized_streamed_body_is_fixed_413_without_mutation(seeded_client):
    client = seeded_client

    secret = b"SECRET-LEARNER-TITLE-TEXT"
    first_chunk = secret + b" " * (64 * 1024 - len(secret))
    chunks = [
        first_chunk,
        b" " * (64 * 1024),
        b" " * (64 * 1024),
        b" " * (64 * 1024),
    ]
    total = sum(len(part) for part in chunks)
    assert total > MAX_NOTE_REQUEST_BODY_BYTES

    rejected = client.put(
        NOTE_URL,
        content=iter(chunks),
        headers={"Content-Type": "application/json"},
    )
    assert rejected.status_code == 413, rejected.text
    assert rejected.json() == {"detail": NOTE_PAYLOAD_TOO_LARGE_DETAIL}
    assert rejected.text == '{"detail":"' + NOTE_PAYLOAD_TOO_LARGE_DETAIL + '"}'
    assert NOTE_ID not in rejected.text
    assert NEW_TITLE not in rejected.text
    assert NEW_BODY not in rejected.text
    assert ORIGINAL_TITLE not in rejected.text
    assert ORIGINAL_BODY not in rejected.text
    assert "SECRET-LEARNER-TITLE-TEXT" not in rejected.text

    _assert_unchanged_original(client, rejected.text)


# --- rejection before trusted scope and maximum revision --------------------


class _CountingScope:
    """Trusted scope that records entry; rejection must happen first."""

    def __init__(self) -> None:
        self.opened = 0

    @contextmanager
    def __call__(self):
        self.opened += 1
        conn = sqlite3.connect(":memory:")
        try:
            yield conn
        finally:
            conn.close()


def _standalone_client(scope) -> TestClient:
    """Mount the real router in-process; no listener, no create_app."""
    app = FastAPI()
    app.include_router(create_note_router(scope), prefix="/api/notes")
    return TestClient(app)


@pytest.fixture()
def max_revision_client(seeded_client):
    """The seeded note at MAX_REVISION, seeded by explicit disposable SQL."""
    db_path = seeded_client.app.state.store.db_path
    conn = sqlite3.connect(str(db_path))
    try:
        with conn:
            updated = conn.execute(
                "UPDATE learner_notes SET revision = ? WHERE note_id = ?",
                (MAX_REVISION, NOTE_ID),
            ).rowcount
    finally:
        conn.close()
    assert updated == 1
    detail = seeded_client.get(NOTE_URL)
    assert detail.status_code == 200, detail.text
    assert detail.json()["revision"] == MAX_REVISION
    yield seeded_client


def test_wrong_content_type_is_fixed_415_without_entering_scope():
    scope = _CountingScope()
    with _standalone_client(scope) as client:
        response = client.put(
            NOTE_URL,
            content=json.dumps(
                {
                    "title": NEW_TITLE,
                    "body": NEW_BODY,
                    "expected_revision": 1,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "text/plain"},
        )

    assert response.status_code == 415, response.text
    assert response.json() == {"detail": UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL}
    assert response.text == (
        '{"detail":"' + UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL + '"}'
    )
    assert NEW_TITLE not in response.text
    assert NEW_BODY not in response.text
    assert scope.opened == 0


def test_malformed_body_and_invalid_uuid_are_fixed_422_without_scope():
    scope = _CountingScope()
    malformed = b'{"title": "SECRET-LEARNER-TITLE-TEXT", "body": "'
    with _standalone_client(scope) as client:
        bad_body = client.put(
            NOTE_URL,
            content=malformed,
            headers={"Content-Type": "application/json"},
        )
        bad_id = client.put(
            "/api/notes/not-a-uuid",
            json={
                "title": NEW_TITLE,
                "body": NEW_BODY,
                "expected_revision": 1,
            },
        )

    for response in (bad_body, bad_id):
        assert response.status_code == 422, response.text
        assert response.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
        assert response.text == (
            '{"detail":"' + INVALID_NOTE_REQUEST_DETAIL + '"}'
        )
        assert NEW_TITLE not in response.text
        assert NEW_BODY not in response.text
    assert "SECRET-LEARNER-TITLE-TEXT" not in bad_body.text
    assert "not-a-uuid" not in bad_id.text
    assert NOTE_ID not in bad_body.text
    assert NOTE_ID not in bad_id.text
    assert scope.opened == 0


def test_max_revision_changed_payload_is_fixed_422_and_same_payload_noop(
    max_revision_client,
):
    client = max_revision_client

    changed = client.put(
        NOTE_URL,
        json={
            "title": NEW_TITLE,
            "body": NEW_BODY,
            "expected_revision": MAX_REVISION,
        },
    )
    assert changed.status_code == 422, changed.text
    assert changed.json() == {"detail": INVALID_NOTE_REQUEST_DETAIL}
    assert changed.text == (
        '{"detail":"' + INVALID_NOTE_REQUEST_DETAIL + '"}'
    )
    assert NOTE_ID not in changed.text
    assert NEW_TITLE not in changed.text
    assert NEW_BODY not in changed.text

    unchanged = client.get(NOTE_URL)
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json() == {
        "note_id": NOTE_ID,
        "title": ORIGINAL_TITLE,
        "body": ORIGINAL_BODY,
        "revision": MAX_REVISION,
    }

    same = client.put(
        NOTE_URL,
        json={
            "title": ORIGINAL_TITLE,
            "body": ORIGINAL_BODY,
            "expected_revision": MAX_REVISION,
        },
    )
    assert same.status_code == 200, same.text
    assert same.json() == {
        "note_id": NOTE_ID,
        "title": ORIGINAL_TITLE,
        "body": ORIGINAL_BODY,
        "revision": MAX_REVISION,
    }
    assert same.headers["cache-control"] == "no-store"

    after = client.get(NOTE_URL)
    assert after.status_code == 200, after.text
    assert after.json() == same.json()
