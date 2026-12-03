"""Focused TDD tests for the EXAM06 app-level mock-router wiring.

Contract under test:
* ``create_app`` mounts the existing isolated ``create_mock_router`` under
  ``/api/mock`` without changing any current caller — the default app wires
  the trusted original catalog (``build_mock_catalog()``); an explicitly
  passed ``{}`` remains an empty registry and a custom injected registry
  replaces the default (defaults are never mixed in);
* ``GET /api/mock/definitions`` returns a privacy-whitelist metadata view of
  the enumerable registry (deterministic ID order), or an explicit empty
  ``enumerable=false`` body for a callable-only provider — it never starts
  a sitting, reads the archive or grants mastery;
* the mock router runs against the SAME explicit database the app store
  resolved (never a new default path, never a different DB), and no mock
  state leaks into unrelated app routes;
* start -> save -> finish -> result over real HTTP via TestClient, with the
  archived receipt retrievable after a fresh app is created over the same
  temporary database and NOT visible from a different database;
* bad ids (unknown definition / session / item) fail with 4xx;
* no duplicate mock route registration and no routes/gates break.

Fixtures live entirely under the per-test ``tmp_path`` — the default learner
DB (``.scratch/mathmentor.db``) is never opened by any fixture or import in
this file.
"""
from __future__ import annotations

import re
import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.contracts import AnswerSpec
from mathmentor.exam_scoring import Exam, ExamItem, MarkingRule
from mathmentor.mock_routes import (
    ORIGIN_ORIGINAL_PRACTICE,
    MockDefinition,
    MockPrompt,
)

DEF_ID = "tiny-unit-i"
OTHER_DEF_ID = "other-unit-i"
PROFILE = "cbse-041-2026-27"
PROFILE_VERSION = 7

# Distinct private-key sentinel. Never a submitted answer or prompt.
SENTINEL = "314159265"

UTC_START = "2026-12-03T09:00:00Z"
SESSION_RE = re.compile(r"^ms_[A-Za-z0-9_-]{20,}$")

MOCK_PATHS = {
    "/api/mock/definitions",
    "/api/mock/sessions",
    "/api/mock/sessions/active",
    "/api/mock/sessions/{session_id}/answers/{item_id}",
    "/api/mock/sessions/{session_id}/finish",
    "/api/mock/sessions/{session_id}/result",
    "/api/mock/history",
}


class FakeClock:
    def __init__(self, iso=UTC_START):
        self._iso = iso

    def __call__(self):
        return self._iso


def _tiny_definition(*, definition_id=DEF_ID, duration=600):
    exam = Exam((
        ExamItem("q1", "algebra", 2, MarkingRule.full_credit()),
        ExamItem("q2", "algebra", 2, MarkingRule.full_credit()),
    ))
    answer_specs = {
        "q1": AnswerSpec("integer", "4"),
        "q2": AnswerSpec("integer", SENTINEL),
    }
    prompts = {
        "q1": MockPrompt("Tiny practice: what is 2 + 2?", ORIGIN_ORIGINAL_PRACTICE),
        "q2": MockPrompt("Tiny practice: what is 2 + 3?", ORIGIN_ORIGINAL_PRACTICE),
    }
    return MockDefinition(
        definition_id=definition_id,
        title="Tiny integration mock",
        profile_id=PROFILE,
        profile_version=PROFILE_VERSION,
        duration_seconds=duration,
        exam=exam,
        answer_specs=answer_specs,
        prompts=prompts,
        partial_syllabus=False,
        syllabus_disclosure="Tiny synthetic mock for app-level integration tests.",
    )


def _app(db_path, clock, definitions=None):
    if definitions is None:
        return create_app(db_path=db_path, clock=clock)
    return create_app(db_path=db_path, clock=clock, mock_definitions=definitions)


@pytest.fixture()
def clock():
    return FakeClock()


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "app-mock-integration.db"


@pytest.fixture()
def definitions():
    return {DEF_ID: _tiny_definition()}


def _start(client, definition_id=DEF_ID):
    response = client.post("/api/mock/sessions", json={"definition_id": definition_id})
    assert response.status_code == 201, response.text
    return response.json()


def _session_url(session_id):
    return f"/api/mock/sessions/{session_id}"


# --- /api/mock/definitions helpers ──────────────────────────────────────────

DEFAULT_DEFINITION_ID = "counting-starter-v1"
DEFAULT_PROFILE_ID = "fieldnotes-foundations"
DEFAULT_PROFILE_VERSION = 1
DEFAULT_DURATION_SECONDS = 300
# Independently derived: 9+4, 18-6, 8+7. Never a prompt or a known answer key.
DEFAULT_ANSWERS = {"count-on": "13", "count-back": "12", "two-groups": "15"}

# Whitelist of every key allowed anywhere in the definitions listing.
_METADATA_KEYS = {
    "definition_id",
    "title",
    "profile_id",
    "profile_version",
    "duration_seconds",
    "item_count",
    "partial_syllabus",
    "syllabus_disclosure",
}


def _assert_listing_whitelist(body):
    """Every key in the recursive listing must be on the whitelist."""
    assert set(body) == {"items", "enumerable"}
    assert isinstance(body["enumerable"], bool)
    assert isinstance(body["items"], list)

    allowed = {"items", "enumerable", *_METADATA_KEYS}

    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                assert key in allowed, key
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)

    list(walk(body))

    for item in body["items"]:
        assert set(item) == _METADATA_KEYS
        assert isinstance(item["definition_id"], str)
        assert isinstance(item["title"], str)
        assert isinstance(item["profile_id"], str)
        assert isinstance(item["profile_version"], int)
        assert isinstance(item["duration_seconds"], int)
        assert isinstance(item["item_count"], int)
        assert isinstance(item["partial_syllabus"], bool)
        assert isinstance(item["syllabus_disclosure"], str)


# --- journey / wiring ────────────────────────────────────────────────────────


def test_mock_router_is_mounted_and_completes_a_sitting(db_path, clock, definitions):
    app = _app(db_path, clock, definitions)
    # The default app must not have been built with the default DB.
    assert app.state.store.db_path == db_path

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200

        # Mounted exactly once per path; nothing collides with existing routes.
        spec = client.get("/openapi.json").json()
        spec_paths = set(spec["paths"])
        mock_paths = {p for p in spec_paths if p.startswith("/api/mock")}
        assert mock_paths == MOCK_PATHS
        assert "/api/health" in spec_paths
        mock_ops = {
            p: sorted(spec["paths"][p])
            for p in mock_paths
        }
        # Exactly one operation per path/method — no duplicated registration.
        assert mock_ops == {
            "/api/mock/definitions": ["get"],
            "/api/mock/sessions": ["post"],
            "/api/mock/sessions/active": ["get"],
            "/api/mock/sessions/{session_id}/answers/{item_id}": ["delete", "put"],
            "/api/mock/sessions/{session_id}/finish": ["post"],
            "/api/mock/sessions/{session_id}/result": ["get"],
            "/api/mock/history": ["get"],
        }

        started = _start(client)
        sid = started["session_id"]
        assert SESSION_RE.fullmatch(sid)
        assert started["definition_id"] == DEF_ID
        assert started["hints"] == "off"
        assert SENTINEL not in str(started)

        # Active read is 200 and leaks no private key.
        active = client.get("/api/mock/sessions/active")
        assert active.status_code == 200
        assert SENTINEL not in active.text

        # Save drafts; pre-finish result is 409 and leaks nothing.
        assert client.put(
            f"{_session_url(sid)}/answers/q1", json={"text": "4"}
        ).status_code == 200
        assert client.put(
            f"{_session_url(sid)}/answers/q2", json={"text": "5"}
        ).status_code == 200
        pre = client.get(f"{_session_url(sid)}/result")
        assert pre.status_code == 409
        assert SENTINEL not in pre.text

        finish = client.post(f"{_session_url(sid)}/finish")
        assert finish.status_code == 200, finish.text
        receipt = finish.json()
        assert receipt["submission_id"] == sid
        assert receipt["profile"] == {"id": PROFILE, "version": PROFILE_VERSION}
        assert receipt["timing"]["reason"] == "submitted"
        assert receipt["answers"] == {"q1": "4", "q2": "5"}
        assert SENTINEL not in finish.text

        assert client.get(f"{_session_url(sid)}/result").json() == receipt
        assert client.get("/api/mock/sessions/active").status_code == 404
        # Replay of finish returns the same frozen receipt.
        assert client.post(f"{_session_url(sid)}/finish").json() == receipt

        # The app store and the archive share one explicit database.
        assert db_path.exists()
        assert client.get("/api/health").json()["db"] == "ok"


def test_second_app_over_same_temporary_db_retrieves_archived_result(
    db_path, clock, definitions
):
    app1 = _app(db_path, clock, definitions)
    with TestClient(app1) as client1:
        started = _start(client1)
        sid = started["session_id"]
        assert client1.put(
            f"{_session_url(sid)}/answers/q1", json={"text": "4"}
        ).status_code == 200
        archived = client1.post(f"{_session_url(sid)}/finish")
        assert archived.status_code == 200, archived.text
        model = archived.json()
        assert model["answers"] == {"q1": "4"}

    # A fresh app over the same DB (now with an empty registry) still reads
    # the archived result — but it cannot fabricate a new sitting.
    app2 = _app(db_path, clock, {})
    with TestClient(app2) as client2:
        result = client2.get(f"{_session_url(sid)}/result")
        assert result.status_code == 200, result.text
        assert result.json() == model

        replay = client2.post(f"{_session_url(sid)}/finish")
        assert replay.status_code == 200
        assert replay.json() == model

        assert client2.get("/api/mock/sessions/active").status_code == 404
        assert client2.post(
            "/api/mock/sessions", json={"definition_id": DEF_ID}
        ).status_code == 404


def test_different_database_cannot_see_the_archived_result(
    db_path, clock, definitions, tmp_path
):
    app1 = _app(db_path, clock, definitions)
    with TestClient(app1) as client1:
        started = _start(client1)
        sid = started["session_id"]
        assert client1.put(
            f"{_session_url(sid)}/answers/q1", json={"text": "4"}
        ).status_code == 200
        assert client1.post(f"{_session_url(sid)}/finish").status_code == 200

    other_db = tmp_path / "elsewhere.db"
    app2 = _app(other_db, clock, definitions)
    with TestClient(app2) as client2:
        assert app2.state.store.db_path == other_db
        assert client2.get(f"{_session_url(sid)}/result").status_code == 404
        assert client2.post(f"{_session_url(sid)}/finish").status_code == 404
        assert client2.get("/api/mock/sessions/active").status_code == 404


# --- error contract / unconfigured default ───────────────────────────────────


def test_bad_ids_fail(db_path, clock, definitions):
    app = _app(db_path, clock, definitions)
    with TestClient(app) as client:
        unknown_definition = client.post(
            "/api/mock/sessions", json={"definition_id": "ghost"}
        )
        assert unknown_definition.status_code == 404
        assert SENTINEL not in unknown_definition.text

        assert client.get("/api/mock/sessions/active").status_code == 404

        bad_session = "ms_doesnotexist1234567890"
        assert client.get(f"{_session_url(bad_session)}/result").status_code == 404
        assert client.post(f"{_session_url(bad_session)}/finish").status_code == 404
        assert client.put(
            f"{_session_url(bad_session)}/answers/q1", json={"text": "4"}
        ).status_code == 404
        assert client.delete(
            f"{_session_url(bad_session)}/answers/q1"
        ).status_code == 404


def test_explicit_empty_registry_stays_empty(db_path, clock):
    # An explicit {} is honoured exactly as supplied — no defaults mixed in.
    app = _app(db_path, clock, {})
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200

        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        assert listing.json() == {"items": [], "enumerable": True}
        _assert_listing_whitelist(listing.json())

        # Unknown ids still 404 — the empty registry fabricates nothing.
        for body in (
            {"definition_id": DEF_ID},
            {"definition_id": DEFAULT_DEFINITION_ID},
            {"definition_id": "anything"},
        ):
            response = client.post("/api/mock/sessions", json=body)
            assert response.status_code == 404, (body, response.text)
            assert SENTINEL not in response.text

        assert client.get("/api/mock/sessions/active").status_code == 404
        assert client.get(
            "/api/mock/sessions/ms_doesnotexist1234567890/result"
        ).status_code == 404


def test_default_app_serves_the_trusted_catalog_only(db_path, clock):
    # The default app wires build_mock_catalog(); it stays closed to
    # unrelated ids and never fabricates a sitting.
    app = _app(db_path, clock)  # default: no mock_definitions supplied
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200

        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        body = listing.json()
        assert body["enumerable"] is True
        assert [item["definition_id"] for item in body["items"]] == [DEFAULT_DEFINITION_ID]
        _assert_listing_whitelist(body)

        # Anything outside the trusted catalog is still an unknown id.
        for body in (
            {"definition_id": DEF_ID},
            {"definition_id": OTHER_DEF_ID},
            {"definition_id": "anything"},
        ):
            response = client.post("/api/mock/sessions", json=body)
            assert response.status_code == 404, (body, response.text)
            assert SENTINEL not in response.text

        assert client.get("/api/mock/sessions/active").status_code == 404
        assert client.get(
            "/api/mock/sessions/ms_doesnotexist1234567890/result"
        ).status_code == 404


# --- default catalog journey (production wiring) ────────────────────────────


def test_default_app_journey_archive_score_survives_fresh_app(tmp_path, clock):
    """Default wiring: discover the ID, play it, and see the score from a
    fresh app over the SAME temp DB."""
    db_path = tmp_path / "default-catalog-journey.db"
    app1 = create_app(db_path=db_path, clock=clock)  # default wiring
    assert app1.state.store.db_path == db_path

    with TestClient(app1) as client:
        spec = client.get("/openapi.json").json()
        assert "/api/mock/definitions" in spec["paths"]
        assert "get" in spec["paths"]["/api/mock/definitions"]

        # Discover the ID from the listing — no hardcoded guess.
        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        body = listing.json()
        assert body["enumerable"] is True
        assert [i["definition_id"] for i in body["items"]] == [DEFAULT_DEFINITION_ID]
        item = body["items"][0]
        assert item["definition_id"] == DEFAULT_DEFINITION_ID
        assert item["title"] == "Counting starter: local practice"
        assert item["profile_id"] == DEFAULT_PROFILE_ID
        assert item["profile_version"] == DEFAULT_PROFILE_VERSION
        assert item["duration_seconds"] == DEFAULT_DURATION_SECONDS
        assert item["item_count"] == 3
        assert item["partial_syllabus"] is True
        assert "not an official paper" in item["syllabus_disclosure"]
        assert "partial-syllabus" in item["syllabus_disclosure"]
        assert "whole-course readiness" in item["syllabus_disclosure"]
        _assert_listing_whitelist(body)

        # The listing is a pure read: it starts no sitting.
        assert client.get("/api/mock/sessions/active").status_code == 404

        # No private material in the listing text.
        assert SENTINEL not in listing.text
        for answer in DEFAULT_ANSWERS.values():
            assert answer not in listing.text

        returned_id = body["items"][0]["definition_id"]
        started = client.post(
            "/api/mock/sessions", json={"definition_id": returned_id}
        )
        assert started.status_code == 201, started.text
        assert started.json()["definition_id"] == DEFAULT_DEFINITION_ID
        sid = started.json()["session_id"]
        assert SESSION_RE.fullmatch(sid)

        for item_id, text in DEFAULT_ANSWERS.items():
            saved = client.put(
                f"{_session_url(sid)}/answers/{item_id}", json={"text": text}
            )
            assert saved.status_code == 200, saved.text

        finish = client.post(f"{_session_url(sid)}/finish")
        assert finish.status_code == 200, finish.text
        receipt = finish.json()
        assert receipt["submission_id"] == sid
        assert receipt["score"]["available_marks"] == "3"
        assert receipt["score"]["awarded_marks"] == "3"
        assert receipt["score"]["verified_count"] == 3

    # A fresh app over the SAME temp DB reads the archived score.
    app2 = create_app(db_path=db_path, clock=clock)
    with TestClient(app2) as client2:
        assert app2.state.store.db_path == db_path
        result = client2.get(f"{_session_url(sid)}/result")
        assert result.status_code == 200, result.text
        assert result.json() == receipt
        assert result.json()["score"]["awarded_marks"] == "3"
        assert result.json()["score"]["verified_count"] == 3


def test_custom_registry_replaces_default_catalog_and_leaks_nothing(
    db_path, clock, definitions
):
    app = _app(db_path, clock, definitions)
    with TestClient(app) as client:
        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        body = listing.json()
        assert body["enumerable"] is True
        assert [i["definition_id"] for i in body["items"]] == [DEF_ID]
        item = body["items"][0]
        assert item == {
            "definition_id": DEF_ID,
            "title": "Tiny integration mock",
            "profile_id": PROFILE,
            "profile_version": PROFILE_VERSION,
            "duration_seconds": 600,
            "item_count": 2,
            "partial_syllabus": False,
            "syllabus_disclosure": "Tiny synthetic mock for app-level integration tests.",
        }
        _assert_listing_whitelist(body)
        assert SENTINEL not in listing.text
        assert "Tiny practice" not in listing.text  # no prompts leak
        # The trusted default catalog is NOT mixed into the custom registry.
        assert DEFAULT_DEFINITION_ID not in body["items"][0]["definition_id"]

        # Start via the returned id still works; unknowns stay 404.
        started = client.post(
            "/api/mock/sessions", json={"definition_id": DEF_ID}
        )
        assert started.status_code == 201, started.text
        assert started.json()["definition_id"] == DEF_ID
        assert client.post(
            "/api/mock/sessions", json={"definition_id": DEFAULT_DEFINITION_ID}
        ).status_code == 404


def test_callable_provider_listing_is_explicit_empty_and_not_enumerable(
    db_path, clock
):
    definitions = {DEF_ID: _tiny_definition()}

    def provider(definition_id):
        return definitions.get(definition_id)

    app = create_app(db_path=db_path, clock=clock, mock_definitions=provider)
    with TestClient(app) as client:
        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        assert listing.json() == {"items": [], "enumerable": False}
        _assert_listing_whitelist(listing.json())

        # Starting by a known id still works.
        started = client.post(
            "/api/mock/sessions", json={"definition_id": DEF_ID}
        )
        assert started.status_code == 201, started.text
        assert started.json()["definition_id"] == DEF_ID

        # Unknown ids still 404.
        assert client.post(
            "/api/mock/sessions", json={"definition_id": "ghost"}
        ).status_code == 404
