"""TDD tests for EXAM07: the read-only paginated mock-history endpoint.

Contract under test
-------------------
* ``GET /api/mock/history`` is a pure, read-only route mounted on the existing
  mock router. It is never mutating, never starts or changes a sitting, and
  never writes to the database (no journal schema is created on a read);
* optional ``limit`` (default 20, range 1..100), ``cursor`` (the opaque
  ``next_cursor`` from the previous page), and ``profile_id`` /
  ``profile_version`` exactly mirror the archive's own paging contract;
* the page passes through only the existing privacy-safe summary fields and
  ``next_cursor`` — raw answers, answer keys, item ids, score JSON, mastery,
  result payloads and private errors are never reflected;
* malformed query parameters, a malformed/unbound cursor, or a filter
  mismatch fail closed with a generic 422 detail that reflects nothing;
* a storage failure (unreadable or corrupt journal) is sanitized server-side
  (never rendered as an empty history page);
* the journey is exercised over a real default mock finish using a fresh,
  disposable per-test database, a fresh router, and a re-created app over the
  same database — none of the production/default learner database is touched.

Fixtures live entirely under the per-test ``tmp_path`` (redirected beneath
``.scratch`` by the runner). The default learner DB is never opened.
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.contracts import AnswerSpec
from mathmentor.exam_scoring import Exam, ExamItem, MarkingRule
from mathmentor.mock_routes import (
    ORIGIN_ORIGINAL_PRACTICE,
    MockDefinition,
    MockPrompt,
    create_mock_router,
)

UTC_START = datetime(2026, 12, 3, 9, 0, 0, tzinfo=timezone.utc)
UTC_START_ISO = "2026-12-03T09:00:00Z"
DEF_ID = "tiny-history-i"
PROFILE = "tiny-history-profile"
PROFILE_VERSION = 7
# Sentinel that must never appear anywhere in a history response.
SENTINEL = "314159265"
SESSION_RE = re.compile(r"^ms_[A-Za-z0-9_-]{20,}$")

SUMMARY_KEYS = {
    "submission_id",
    "profile_id",
    "profile_version",
    "finished_at",
    "reason",
    "elapsed_seconds",
    "available_marks",
    "awarded_marks",
    "unverified_marks",
}

DEFAULT_DEFINITION_ID = "counting-starter-v1"
DEFAULT_PROFILE_ID = "fieldnotes-foundations"
DEFAULT_PROFILE_VERSION = 1
# Private prompt sentinels of the default catalog that must never leak.
DEFAULT_FORBIDDEN = (
    "count-on",
    "count-back",
    "two-groups",
    "Ana has 9 counters",
    "A shelf holds 18 books",
    "There are 8 paint pots",
)

# Keys that would leak private material; legitimate history keys are excluded.
LEAK_KEYS = {
    "answers",
    "score",
    "receipt",
    "parsed",
    "correct",
    "verified",
    "mastered",
    "mastery",
    "answer_specs",
    "item_id",
    "topic",
    "timing",
    "prompt",
    "prompts",
    "raw",
    "result",
}

GENERIC_422 = "invalid history request"
GENERIC_503 = "could not read the mock history"


class FakeClock:
    """Fixed-time clock. The app-level factory normalizes via require_utc."""

    def __init__(self, iso=UTC_START_ISO):
        self._iso = iso

    def __call__(self):
        return self._iso


class FixedClock:
    """Router-level clock returning an aware UTC datetime."""

    def __call__(self):
        return UTC_START


# --- helpers ────────────────────────────────────────────────────────────────


def _tiny_definition(*, definition_id=DEF_ID, duration=600):
    exam = Exam((
        ExamItem("q1", "algebra", 2, MarkingRule.full_credit()),
    ))
    return MockDefinition(
        definition_id=definition_id,
        title="Tiny history mock",
        profile_id=PROFILE,
        profile_version=PROFILE_VERSION,
        duration_seconds=duration,
        exam=exam,
        answer_specs={"q1": AnswerSpec("integer", SENTINEL)},
        prompts={
            "q1": MockPrompt("Tiny history prompt: what is 1 + 1?", ORIGIN_ORIGINAL_PRACTICE),
        },
        partial_syllabus=False,
        syllabus_disclosure="Tiny synthetic mock for history API tests.",
    )


def _app(db_path, clock, definitions=None):
    kwargs = {"db_path": db_path, "clock": clock}
    if definitions is not None:
        kwargs["mock_definitions"] = definitions
    return create_app(**kwargs)


def _session_url(session_id):
    return f"/api/mock/sessions/{session_id}"


def _start(client, definition_id=DEFAULT_DEFINITION_ID):
    response = client.post(
        "/api/mock/sessions", json={"definition_id": definition_id}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _finish(client, session_id, answers=None):
    for item_id, text in (answers or {}).items():
        saved = client.put(f"{_session_url(session_id)}/answers/{item_id}", json={"text": text})
        assert saved.status_code == 200, saved.text
    finished = client.post(f"{_session_url(session_id)}/finish")
    assert finished.status_code == 200, finished.text
    return finished.json()


def _archive_tables(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name LIKE 'mathmentor_mock_archive_%'"
        ).fetchall()
        return {row[0] for row in rows}
    finally:
        conn.close()


def _assert_no_leaks(body, *forbidden_values):
    """No forbidden value or private key may appear anywhere in the payload."""
    for forbidden in forbidden_values:
        assert forbidden not in str(body)

    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                assert key not in LEAK_KEYS, key
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)

    list(walk(body))


# --- app-level contracts (default catalog + real finish) ────────────────────


def test_history_empty_on_fresh_database_never_writes(tmp_path):
    db_path = tmp_path / "fresh-history.db"
    app = _app(db_path, FakeClock())

    with TestClient(app) as client:
        response = client.get("/api/mock/history")

        assert response.status_code == 200
        assert response.json() == {"items": [], "next_cursor": None}
        # A read is a pure read: the archive schema was never created.
        assert _archive_tables(db_path) == set()
        # No sitting was started by the history read.
        assert client.get("/api/mock/sessions/active").status_code == 404


def test_real_default_finish_is_visible_in_history_and_survives_restart(tmp_path):
    db_path = tmp_path / "default-journey.db"
    app = _app(db_path, FakeClock())

    with TestClient(app) as client:
        started = _start(client)
        sid = started["session_id"]
        assert SESSION_RE.fullmatch(sid)

        receipt = _finish(client, sid, {
            "count-on": "13",
            "count-back": "12",
            "two-groups": "15",
        })
        assert receipt["submission_id"] == sid

        history = client.get("/api/mock/history")
        assert history.status_code == 200, history.text
        body = history.json()

        assert body["next_cursor"] is None
        assert len(body["items"]) == 1
        item = body["items"][0]
        assert set(item) == SUMMARY_KEYS
        assert item["submission_id"] == sid
        assert item["profile_id"] == DEFAULT_PROFILE_ID
        assert item["profile_version"] == DEFAULT_PROFILE_VERSION
        assert item["finished_at"] == receipt["timing"]["finished_at"]
        assert item["reason"] == "submitted"
        assert item["elapsed_seconds"] == 0
        assert item["available_marks"] == receipt["score"]["available_marks"] == "3"
        assert item["awarded_marks"] == receipt["score"]["awarded_marks"] == "3"
        assert item["unverified_marks"] == receipt["score"]["unverified_marks"] == "0"
        _assert_no_leaks(body, SENTINEL, *DEFAULT_FORBIDDEN)

    # A fresh app over the SAME database still reads the archived history.
    app2 = _app(db_path, FakeClock())
    with TestClient(app2) as client2:
        restart = client2.get("/api/mock/history")
        assert restart.status_code == 200, restart.text
        restart_body = restart.json()
        assert restart_body["items"] == body["items"]
        assert restart_body["next_cursor"] is None
        # No sitting and no active session was created during the read.
        assert client2.get("/api/mock/sessions/active").status_code == 404


def test_history_is_isolated_to_its_database(tmp_path):
    db_path = tmp_path / "journey-one.db"
    app = _app(db_path, FakeClock())
    with TestClient(app) as client:
        started = _start(client)
        sid = started["session_id"]
        _finish(client, sid, {"count-on": "13"})
        assert len(client.get("/api/mock/history").json()["items"]) == 1

    other_db = tmp_path / "journey-two.db"
    app2 = _app(other_db, FakeClock())
    with TestClient(app2) as client2:
        other = client2.get("/api/mock/history")
        assert other.status_code == 200
        assert other.json() == {"items": [], "next_cursor": None}


def test_history_exact_tie_and_continuation(tmp_path):
    db_path = tmp_path / "tie.db"
    app = _app(db_path, FakeClock())
    with TestClient(app) as client:
        sid1 = _start(client)["session_id"]
        _finish(client, sid1)
        sid2 = _start(client)["session_id"]
        _finish(client, sid2)

        full = client.get("/api/mock/history")
        assert full.status_code == 200
        full_body = full.json()
        assert set(i["submission_id"] for i in full_body["items"]) == {sid1, sid2}

        page1 = client.get("/api/mock/history?limit=1")
        assert page1.status_code == 200
        body1 = page1.json()
        assert len(body1["items"]) == 1
        assert body1["next_cursor"] is not None

        page2 = client.get(f"/api/mock/history?limit=1&cursor={body1['next_cursor']}")
        assert page2.status_code == 200
        body2 = page2.json()
        assert len(body2["items"]) == 1
        assert body2["next_cursor"] is None

        ids = [body1["items"][0]["submission_id"], body2["items"][0]["submission_id"]]
        assert set(ids) == {sid1, sid2}

        # The two items share the same finish instant; submission_id ASC breaks the tie.
        assert body1["items"][0]["finished_at"] == body2["items"][0]["finished_at"]
        assert body1["items"][0]["submission_id"] < body2["items"][0]["submission_id"]

        # The concatenated pages are exactly the full history, in order.
        assert ids == [i["submission_id"] for i in full_body["items"]]


def test_history_filters_and_filter_mismatch_reject(tmp_path):
    db_path = tmp_path / "filters.db"
    app = _app(db_path, FakeClock())
    with TestClient(app) as client:
        sid1 = _start(client)["session_id"]
        _finish(client, sid1)
        sid2 = _start(client)["session_id"]
        _finish(client, sid2)

        plain = client.get("/api/mock/history").json()
        assert set(i["submission_id"] for i in plain["items"]) == {sid1, sid2}

        matching = client.get("/api/mock/history?profile_id=fieldnotes-foundations")
        assert matching.status_code == 200
        assert set(i["submission_id"] for i in matching.json()["items"]) == {sid1, sid2}

        versioned = client.get(
            "/api/mock/history?profile_id=fieldnotes-foundations&profile_version=1"
        )
        assert versioned.status_code == 200
        assert set(i["submission_id"] for i in versioned.json()["items"]) == {sid1, sid2}

        no_match = client.get("/api/mock/history?profile_id=no-such-profile")
        assert no_match.status_code == 200
        assert no_match.json() == {"items": [], "next_cursor": None}

        version_mismatch = client.get(
            "/api/mock/history?profile_id=fieldnotes-foundations&profile_version=2"
        )
        assert version_mismatch.status_code == 200
        assert version_mismatch.json() == {"items": [], "next_cursor": None}

        # A cursor is bound to the exact filters that produced it.
        cursor = client.get("/api/mock/history?limit=1").json()["next_cursor"]
        assert cursor is not None
        for bad_query in (
            "profile_id=wrong-profile",
            "profile_id=fieldnotes-foundations&profile_version=2",
            "profile_version=2",
        ):
            response = client.get(f"/api/mock/history?limit=1&cursor={cursor}&{bad_query}")
            assert response.status_code == 422, (bad_query, response.text)
            assert response.json() == {"detail": GENERIC_422}

        # The bound continuation still works under the exact (unfiltered) filters.
        bound = client.get(f"/api/mock/history?limit=1&cursor={cursor}")
        assert bound.status_code == 200
        assert len(bound.json()["items"]) == 1


def test_history_malformed_input_is_generic_422_and_read_only(tmp_path):
    db_path = tmp_path / "malformed.db"
    app = _app(db_path, FakeClock())
    with TestClient(app) as client:
        sid = _start(client)["session_id"]
        _finish(client, sid)

        bad_queries = (
            "limit=abc",
            "limit=0",
            "limit=-1",
            "limit=101",
            "limit=99999",
            "limit=",
            "limit=20.0",
            "limit=1e2",
            "profile_id=",
            "profile_version=abc",
            "profile_version=0",
            "profile_version=-1",
            "profile_version=1.5",
            "profile_version=",
            "cursor=not-a-cursor",
            "cursor=",
        )
        for bad in bad_queries:
            response = client.get(f"/api/mock/history?{bad}")
            assert response.status_code == 422, (bad, response.text)
            assert response.json() == {"detail": GENERIC_422}, (bad, response.text)

        # The rejected requests must reflect no submitted content.
        response = client.get("/api/mock/history?cursor=this-cursor-must-not-appear")
        assert response.status_code == 422
        assert "this-cursor-must-not-appear" not in response.text

        # Rejected requests never changed the in-process sitting state.
        assert client.get("/api/mock/sessions/active").status_code == 404
        response = client.get("/api/mock/history?limit=1")
        assert response.status_code == 200
        assert len(response.json()["items"]) == 1


def test_history_storage_failure_is_sanitized_not_empty(tmp_path):
    db_path = tmp_path / "corrupt.db"
    app = _app(db_path, FakeClock())
    with TestClient(app) as client:
        sid = _start(client)["session_id"]
        _finish(client, sid)
        assert client.get("/api/mock/history").status_code == 200

        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "UPDATE mathmentor_mock_archive_meta SET value = '99' "
                "WHERE key = 'schema_version'"
            )
            conn.commit()
        finally:
            conn.close()

        response = client.get("/api/mock/history")
        assert response.status_code == 503
        assert response.json() == {"detail": GENERIC_503}
        assert "99" not in response.text
        assert sid not in response.text
        assert "answers" not in response.text
        assert "score" not in response.text


def test_history_does_not_change_an_active_sitting(tmp_path):
    db_path = tmp_path / "active-sitting.db"
    app = _app(db_path, FakeClock())
    with TestClient(app) as client:
        started = _start(client)
        sid = started["session_id"]

        history = client.get("/api/mock/history")
        assert history.status_code == 200
        assert history.json() == {"items": [], "next_cursor": None}

        # The sitting is untouched and still active; the read cannot be used
        # to finalise, archive or delete it.
        active = client.get("/api/mock/sessions/active")
        assert active.status_code == 200
        assert active.json()["session_id"] == sid
        assert active.json()["status"] == "active"

        # The sitting can still be finished normally afterwards.
        saved = client.put(f"{_session_url(sid)}/answers/count-on", json={"text": "13"})
        assert saved.status_code == 200
        finished = client.post(f"{_session_url(sid)}/finish")
        assert finished.status_code == 200
        assert client.get("/api/mock/history").json()["items"][0]["submission_id"] == sid


class _TrackingConnectionFactory:
    """Per-request connection factory with open/close counters."""

    def __init__(self, path):
        self.path = path
        self.opened = 0
        self.closed = 0

    @contextmanager
    def __call__(self):
        conn = sqlite3.connect(str(self.path))
        self.opened += 1
        try:
            yield conn
        finally:
            self.closed += 1
            conn.close()


def _build_router_app(tmp_path, *, definitions=None):
    path = tmp_path / "exam07-history.db"
    factory = _TrackingConnectionFactory(path)
    router = create_mock_router(
        definitions={DEF_ID: _tiny_definition()} if definitions is None else definitions,
        clock=FixedClock(),
        connection_factory=factory,
    )
    app = FastAPI()
    app.include_router(router, prefix="/api/mock")
    return app, path, factory


def test_history_connection_released_on_success_and_failure(tmp_path):
    app, path, factory = _build_router_app(tmp_path)

    with TestClient(app) as client:
        assert client.get("/api/mock/history").status_code == 200
        assert factory.opened == factory.closed == 1

        # A malformed request is rejected before any connection opens.
        assert client.get("/api/mock/history?limit=0").status_code == 422
        assert factory.opened == factory.closed == 1

        # A bad cursor opens the connection, fails closed and releases it.
        assert client.get("/api/mock/history?cursor=not-a-cursor").status_code == 422
        assert factory.opened == factory.closed == 2

        # A read after the sitting was archived also closes cleanly.
        sid = client.post(
            "/api/mock/sessions", json={"definition_id": DEF_ID}
        ).json()["session_id"]
        _finish(client, sid, {"q1": "1"})
        response = client.get("/api/mock/history")
        assert response.status_code == 200
        assert len(response.json()["items"]) == 1
        assert factory.opened == factory.closed


def test_history_never_starts_a_sitting_or_archives(tmp_path):
    app, path, factory = _build_router_app(tmp_path)

    with TestClient(app) as client:
        for _ in range(3):
            assert client.get("/api/mock/history").status_code == 200
        assert client.get("/api/mock/sessions/active").status_code == 404
        # The archive was never created by pure reads.
        assert _archive_tables(path) == set()
        assert factory.opened == factory.closed
