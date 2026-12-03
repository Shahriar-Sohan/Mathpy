"""TDD tests for the EXAM05 mountable timed-mock HTTP router.

Contract under test:
* the router is a factory-created, independently mountable FastAPI router;
  it has no default database path, no store dependency and no production app;
* it accepts a trusted in-process registry/provider of versioned mock
  definitions plus an injected UTC clock and caller-supplied connection
  factory; sessions are minted server-side and are opaque;
* start -> active read -> save/clear raw draft -> early finish -> archived
  result works over real HTTP, with hints off and no score/key/template
  leakage before finalisation;
* a definition removed from the active registry does not break an in-flight
  sitting;
* expiry closes edits and finalises as a timeout;
* an archived result survives router re-creation over the same SQLite file;
* unknown definitions/sessions are 404, late/finished edits are 409, forged
  fields are 422, and archive write failures can be retried without losing
  the frozen receipt;
* finalisation and edits are serialised within the process;
* connections from the caller's factory are released per request;
* the definitions listing is a pure, privacy-whitelist read of the trusted
  build-time snapshot: deterministic ID order, no sitting, no archive access;
* for a callable provider the listing is explicitly empty (``enumerable``
  False) while starting by a known id still works.
"""
from __future__ import annotations

import inspect
import json
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mathmentor import mock_routes as mock_routes_module
from mathmentor.contracts import AnswerSpec
from mathmentor.exam_scoring import Exam, ExamItem, MarkingRule, RubricCriterion
from mathmentor.mock_routes import (
    ORIGIN_OFFICIAL_IMPORT,
    ORIGIN_ORIGINAL_PRACTICE,
    MockDefinition,
    MockDefinitionError,
    MockPrompt,
    create_mock_router,
)

UTC = timezone.utc
START = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)
PROFILE = "cbse-041-2026-27"
PROFILE_VERSION = 7
DEF_ID = "mock-unit-i-2026-27"

# Distinct private-key sentinels. None is a submitted answer or prompt.
SENTINEL_KEYS = ("314159265", "271828182", "555000111")

SESSION_RE = re.compile(r"^ms_[A-Za-z0-9_-]{20,}$")


# --- fixtures / helpers -----------------------------------------------------


class FakeClock:
    def __init__(self, now=START):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


def _rubric_rule():
    return MarkingRule.rubric(
        (
            RubricCriterion("method", 2, "Method"),
            RubricCriterion("answer", 2, "Answer"),
            RubricCriterion("presentation", 1, "Presentation"),
        )
    )


def _exam():
    return Exam(
        (
            ExamItem("q1", "algebra", 2, MarkingRule.full_credit()),
            ExamItem("q2", "algebra", 2, MarkingRule.penalty("1/2")),
            ExamItem("q3", "proof", 5, _rubric_rule()),
        )
    )


def _specs():
    return {
        "q1": AnswerSpec("integer", "4"),
        "q2": AnswerSpec("integer", SENTINEL_KEYS[0]),
    }


def _prompts():
    return {
        "q1": MockPrompt(
            "Original practice: What is 2 + 2?", ORIGIN_ORIGINAL_PRACTICE
        ),
        "q2": MockPrompt(
            "Original practice: Compute 7 - 3.", ORIGIN_ORIGINAL_PRACTICE
        ),
        "q3": MockPrompt(
            "Official question (verbatim): Prove that the sum of two even "
            "integers is even.",
            ORIGIN_OFFICIAL_IMPORT,
            "CBSE Sample Question Paper 2026-27, Section C, Q4",
        ),
    }


def _definition(*, definition_id=DEF_ID, duration=600):
    return MockDefinition(
        definition_id=definition_id,
        title="Unit I mock",
        profile_id=PROFILE,
        profile_version=PROFILE_VERSION,
        duration_seconds=duration,
        exam=_exam(),
        answer_specs=_specs(),
        prompts=_prompts(),
        partial_syllabus=True,
        syllabus_disclosure=(
            "Partial-syllabus mock: this sitting covers Unit I only and is "
            "not a full-syllabus examination."
        ),
    )


def _build_app(tmp_path, *, definitions=None, clock=None, db_path=None):
    path = db_path if db_path is not None else tmp_path / "exam05-mock.db"
    stats = {"opened": 0, "closed": 0}

    @contextmanager
    def connect():
        conn = sqlite3.connect(str(path))
        stats["opened"] += 1
        try:
            yield conn
        finally:
            stats["closed"] += 1
            conn.close()

    router = create_mock_router(
        definitions={DEF_ID: _definition()} if definitions is None else definitions,
        clock=clock or FakeClock(),
        connection_factory=connect,
    )
    app = FastAPI()
    app.include_router(router, prefix="/api/mock")
    return app, path, stats


def _start(client, definition_id=DEF_ID):
    response = client.post(
        "/api/mock/sessions", json={"definition_id": definition_id}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _session_url(session_id):
    return f"/api/mock/sessions/{session_id}"


def _assert_no_private_keys(payload):
    forbidden = {
        "score",
        "answer_spec",
        "answer_specs",
        "receipt",
        "parsed",
        "correct",
        "verified",
        "expected",
        "template",
        "verifier",
    }

    def walk(value):
        if isinstance(value, dict):
            yield from value.keys()
            for child in value.values():
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)

    assert forbidden.isdisjoint(set(walk(payload)))


def _assert_no_mastery_keys(payload):
    """The definitions listing grants no mastery and reports no mastery state."""
    forbidden = {
        "mastered",
        "mastery",
        "mastery_state",
        "checkpoint",
        "checkpoints",
        "eligible",
        "grade",
        "grades",
    }

    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                assert key not in forbidden, key
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)

    list(walk(payload))


# --- full journey -----------------------------------------------------------


def test_start_edit_early_finish_and_archived_result_round_trip(tmp_path):
    clock = FakeClock()
    app, _, stats = _build_app(tmp_path, clock=clock)

    with TestClient(app) as client:
        active = _start(client)
        sid = active["session_id"]
        assert SESSION_RE.fullmatch(sid)
        assert sid != DEF_ID

        assert active["status"] == "active"
        assert active["definition_id"] == DEF_ID
        assert active["definition"] == {
            "id": DEF_ID,
            "title": "Unit I mock",
            "profile": {"id": PROFILE, "version": PROFILE_VERSION},
            "duration_seconds": 600,
            "partial_syllabus": True,
            "syllabus_disclosure": (
                "Partial-syllabus mock: this sitting covers Unit I only and is "
                "not a full-syllabus examination."
            ),
        }
        assert active["started_at"] == "2026-03-01T09:00:00+00:00"
        assert active["deadline"] == "2026-03-01T09:10:00+00:00"
        assert active["hints"] == "off"
        assert active["drafts"] == {}

        items = {item["item_id"]: item for item in active["items"]}
        assert list(items) == ["q1", "q2", "q3"]
        assert items["q1"]["prompt"] == "Original practice: What is 2 + 2?"
        assert items["q1"]["origin"] == "original_practice"
        assert items["q1"]["source"] is None
        assert items["q1"]["marks"] == "2"
        assert items["q1"]["rule"] == {"kind": "full_credit"}
        assert items["q1"]["draft"] is None

        assert items["q2"]["rule"] == {
            "kind": "penalty",
            "penalty_marks": "1/2",
        }

        assert items["q3"]["origin"] == "official_import"
        assert items["q3"]["source"] == (
            "CBSE Sample Question Paper 2026-27, Section C, Q4"
        )
        assert items["q3"]["prompt"] == (
            "Official question (verbatim): Prove that the sum of two even "
            "integers is even."
        )
        assert items["q3"]["rule"] == {
            "kind": "rubric",
            "criteria": [
                {"criterion_id": "method", "marks": "2", "label": "Method"},
                {"criterion_id": "answer", "marks": "2", "label": "Answer"},
                {
                    "criterion_id": "presentation",
                    "marks": "1",
                    "label": "Presentation",
                },
            ],
        }
        _assert_no_private_keys(active)
        active_text = json.dumps(active)
        for sentinel in SENTINEL_KEYS:
            assert sentinel not in active_text

        saved = client.put(
            f"{_session_url(sid)}/answers/q1", json={"text": " 4 "}
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["drafts"] == {"q1": " 4 "}
        assert saved.json()["items"][0]["draft"] == " 4 "

        client.delete(f"{_session_url(sid)}/answers/q1")
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})
        client.put(f"{_session_url(sid)}/answers/q2", json={"text": "1/3"})
        client.put(
            f"{_session_url(sid)}/answers/q3", json={"text": "A proof."}
        )

        before_finish = client.get(f"{_session_url(sid)}/result")
        assert before_finish.status_code == 409
        assert "score" not in before_finish.text

        clock.advance(90)
        finish = client.post(f"{_session_url(sid)}/finish")
        assert finish.status_code == 200, finish.text
        model = finish.json()

        assert model["submission_id"] == sid
        assert model["profile"] == {"id": PROFILE, "version": PROFILE_VERSION}
        assert model["timing"] == {
            "reason": "submitted",
            "started_at": "2026-03-01T09:00:00.000000+00:00",
            "deadline": "2026-03-01T09:10:00.000000+00:00",
            "finished_at": "2026-03-01T09:01:30.000000+00:00",
            "elapsed_seconds": 90,
        }
        assert model["answers"] == {
            "q1": "4",
            "q2": "1/3",
            "q3": "A proof.",
        }
        assert model["score"]["available_marks"] == "9"
        assert model["score"]["verified_count"] == 1
        assert model["score"]["incorrect_count"] == 1
        assert model["score"]["unverified_count"] == 1
        assert model["score"]["awarded_marks"] == "3/2"

        result = client.get(f"{_session_url(sid)}/result")
        assert result.status_code == 200
        assert result.json() == model

        # No active sitting is claimed once the result is archived.
        assert client.get("/api/mock/sessions/active").status_code == 404

        # Repeated finish is the same archived result.
        assert client.post(f"{_session_url(sid)}/finish").json() == model

    assert stats["opened"] == stats["closed"]
    assert stats["opened"] > 0


def test_expiry_closes_edits_and_finishes_as_timeout(tmp_path):
    clock = FakeClock()
    app, _, _ = _build_app(tmp_path, clock=clock)

    with TestClient(app) as client:
        active = _start(client)
        sid = active["session_id"]
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})

        clock.advance(600)
        late = client.put(
            f"{_session_url(sid)}/answers/q1", json={"text": "999"}
        )
        assert late.status_code == 409
        assert "999" not in late.text
        assert client.delete(
            f"{_session_url(sid)}/answers/q1"
        ).status_code == 409

        finish = client.post(f"{_session_url(sid)}/finish")
        assert finish.status_code == 200, finish.text
        model = finish.json()
        assert model["timing"]["reason"] == "timed_out"
        assert model["timing"]["finished_at"] == (
            "2026-03-01T09:10:00.000000+00:00"
        )
        assert model["timing"]["elapsed_seconds"] == 600
        assert model["answers"] == {"q1": "4"}
        assert client.get(f"{_session_url(sid)}/result").json() == model


def test_definition_removed_from_registry_does_not_break_a_live_sitting(tmp_path):
    definitions = {DEF_ID: _definition()}
    clock = FakeClock()
    app, _, _ = _build_app(tmp_path, definitions=definitions, clock=clock)

    with TestClient(app) as client:
        active = _start(client)
        sid = active["session_id"]

        definitions.clear()
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})
        finish = client.post(f"{_session_url(sid)}/finish")
        assert finish.status_code == 200, finish.text
        assert finish.json()["score"]["verified_count"] == 1
        assert (
            client.get(f"{_session_url(sid)}/result").json()
            == finish.json()
        )

        # The trusted mapping is snapshotted at build time: the caller
        # mutating its own dict cannot shrink the registry the router trusts,
        # so the id stays the known definition — a fresh sitting can start
        # from it. (The in-flight sitting was never affected.)
        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        assert [i["definition_id"] for i in listing.json()["items"]] == [DEF_ID]

        started = client.post(
            "/api/mock/sessions", json={"definition_id": DEF_ID}
        )
        assert started.status_code == 201, started.text
        assert started.json()["definition_id"] == DEF_ID

        # A genuinely unknown id still 404s.
        assert client.post(
            "/api/mock/sessions", json={"definition_id": "ghost"}
        ).status_code == 404


def test_archived_result_survives_router_recreation_with_empty_registry(tmp_path):
    app1, db_path, _ = _build_app(tmp_path)
    with TestClient(app1) as client:
        active = _start(client)
        sid = active["session_id"]
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})
        archived = client.post(f"{_session_url(sid)}/finish").json()

    # A fresh router/controller over the same SQLite file has no definition
    # and no in-memory session, yet the archived result remains reachable.
    app2, _, stats2 = _build_app(
        tmp_path, definitions={}, db_path=db_path
    )
    with TestClient(app2) as client:
        assert client.get("/api/mock/sessions/active").status_code == 404

        result = client.get(f"{_session_url(sid)}/result")
        assert result.status_code == 200
        assert result.json() == archived

        late_edit = client.put(
            f"{_session_url(sid)}/answers/q1", json={"text": "4"}
        )
        assert late_edit.status_code == 409
        assert "score" not in late_edit.text

        # Repeated finish recovers the archived receipt by session id.
        replay = client.post(f"{_session_url(sid)}/finish")
        assert replay.status_code == 200
        assert replay.json() == archived

    assert stats2["opened"] == stats2["closed"]


def test_callable_definition_provider_is_consulted_per_start(tmp_path):
    definitions = {DEF_ID: _definition()}
    calls = []

    def provider(definition_id):
        calls.append(definition_id)
        return definitions.get(definition_id)

    app, _, _ = _build_app(tmp_path, definitions=provider)

    with TestClient(app) as client:
        active = _start(client)
        assert active["definition_id"] == DEF_ID
        client.post(f"{_session_url(active['session_id'])}/finish")
        assert client.post(
            "/api/mock/sessions", json={"definition_id": "ghost"}
        ).status_code == 404

    assert calls == [DEF_ID, "ghost"]


def test_plain_connection_factory_result_is_closed_per_request(tmp_path):
    path = tmp_path / "plain-connections.db"
    created = []

    class TrackingConnection(sqlite3.Connection):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.was_closed = False

        def close(self):
            self.was_closed = True
            super().close()

    def connect():
        conn = sqlite3.connect(str(path), factory=TrackingConnection)
        created.append(conn)
        return conn

    app = FastAPI()
    app.include_router(
        create_mock_router({DEF_ID: _definition()}, FakeClock(), connect),
        prefix="/api/mock",
    )

    with TestClient(app) as client:
        active = _start(client)
        sid = active["session_id"]
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})
        client.post(f"{_session_url(sid)}/finish")
        client.get(f"{_session_url(sid)}/result")

    assert created
    assert all(conn.was_closed for conn in created)


# --- error contract ---------------------------------------------------------


def test_unknown_definition_and_unknown_session_are_404(tmp_path):
    app, _, _ = _build_app(tmp_path)

    with TestClient(app) as client:
        assert client.post(
            "/api/mock/sessions", json={"definition_id": "ghost"}
        ).status_code == 404
        assert client.get("/api/mock/sessions/active").status_code == 404
        assert client.get(
            "/api/mock/sessions/ghost/result"
        ).status_code == 404
        assert client.post(
            "/api/mock/sessions/ghost/finish"
        ).status_code == 404
        assert client.put(
            "/api/mock/sessions/ghost/answers/q1", json={"text": "4"}
        ).status_code == 404
        assert client.delete(
            "/api/mock/sessions/ghost/answers/q1"
        ).status_code == 404

        # Oversized identifiers are bounded before lookup.
        assert client.post(
            "/api/mock/sessions", json={"definition_id": "x" * 513}
        ).status_code == 422
        assert client.put(
            "/api/mock/sessions/ghost/answers/" + "q" * 513,
            json={"text": "4"},
        ).status_code == 422


def test_forged_time_score_keys_and_non_text_drafts_are_rejected(tmp_path):
    app, _, _ = _build_app(tmp_path)

    with TestClient(app) as client:
        assert client.post(
            "/api/mock/sessions",
            json={"definition_id": DEF_ID, "duration_seconds": 1},
        ).status_code == 422
        assert client.post(
            "/api/mock/sessions",
            json={"definition_id": DEF_ID, "deadline": "2099-01-01T00:00:00Z"},
        ).status_code == 422

        active = _start(client)
        sid = active["session_id"]

        for body in (
            {"text": "4", "score": 100},
            {"text": "4", "status": "verified"},
            {"text": "4", "assisted": True},
            {"text": 4},
            {"text": True},
            {"text": None},
            {"text": "1" * 513},
        ):
            response = client.put(
                f"{_session_url(sid)}/answers/q1", json=body
            )
            assert response.status_code == 422, (body, response.text)
            assert "awarded_marks" not in response.text

        assert client.post(
            f"{_session_url(sid)}/finish", json={"score": 100}
        ).status_code == 422
        assert client.post(
            f"{_session_url(sid)}/finish", json={"finished_at": "2099-01-01"}
        ).status_code == 422

        active_after = client.get("/api/mock/sessions/active").json()
        assert active_after["drafts"] == {}
        assert client.get(f"{_session_url(sid)}/result").status_code == 409


def test_prefinish_responses_and_errors_do_not_leak_keys_or_score(tmp_path):
    app, _, _ = _build_app(tmp_path)

    with TestClient(app) as client:
        active = _start(client)
        sid = active["session_id"]
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})

        body = client.get("/api/mock/sessions/active")
        assert body.status_code == 200
        _assert_no_private_keys(body.json())
        rendered = body.text
        for sentinel in SENTINEL_KEYS:
            assert sentinel not in rendered

        unknown_item = client.put(
            f"{_session_url(sid)}/answers/ghost", json={"text": "4"}
        )
        assert unknown_item.status_code == 422
        assert "ghost" in unknown_item.text
        for sentinel in SENTINEL_KEYS:
            assert sentinel not in unknown_item.text

        # No hint route exists; hints stay off.
        assert client.post(
            f"{_session_url(sid)}/hint"
        ).status_code == 404
        assert client.get(
            f"{_session_url(sid)}/hint"
        ).status_code == 404


def test_second_start_while_active_conflicts_and_new_start_after_finish_is_fresh(
    tmp_path,
):
    app, _, _ = _build_app(tmp_path)

    with TestClient(app) as client:
        first = _start(client)
        second = client.post(
            "/api/mock/sessions", json={"definition_id": DEF_ID}
        )
        assert second.status_code == 409

        client.put(
            f"{_session_url(first['session_id'])}/answers/q1",
            json={"text": "4"},
        )
        client.post(f"{_session_url(first['session_id'])}/finish")

        third = _start(client)
        assert third["session_id"] != first["session_id"]
        assert SESSION_RE.fullmatch(third["session_id"])
        assert third["drafts"] == {}
        assert client.get(
            f"{_session_url(first['session_id'])}/result"
        ).status_code == 200


# --- archive failure / retry ------------------------------------------------


def test_archive_write_failure_keeps_frozen_receipt_retryable(tmp_path):
    clock = FakeClock()
    app, db_path, stats = _build_app(tmp_path, clock=clock)

    with TestClient(app) as client:
        # Create the namespaced archive schema with an unrelated finished
        # sitting first.
        seed = _start(client)
        clock.advance(1)
        assert client.post(
            f"{_session_url(seed['session_id'])}/finish"
        ).status_code == 200

        target = _start(client)
        sid = target["session_id"]
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})
        clock.advance(10)

        raw = sqlite3.connect(str(db_path))
        try:
            raw.execute(
                "CREATE TRIGGER exam05_block_finish "
                "BEFORE INSERT ON mathmentor_mock_archive_submissions "
                "BEGIN SELECT RAISE(ABORT, 'exam05 blocked insert'); END"
            )
            raw.commit()
        finally:
            raw.close()

        failed = client.post(f"{_session_url(sid)}/finish")
        assert failed.status_code == 503
        assert "exam05 blocked insert" not in failed.text
        assert "score" not in failed.text
        assert "awarded_marks" not in failed.text

        # The sitting is frozen but not archived; the result is not exposed
        # and the active read refuses without leaking a score.
        pending = client.get(f"{_session_url(sid)}/result")
        assert pending.status_code == 409
        assert "score" not in pending.text
        assert client.get(
            "/api/mock/sessions/active"
        ).status_code == 409

        raw = sqlite3.connect(str(db_path))
        try:
            raw.execute("DROP TRIGGER exam05_block_finish")
            raw.commit()
        finally:
            raw.close()

        retried = client.post(f"{_session_url(sid)}/finish")
        assert retried.status_code == 200, retried.text
        model = retried.json()
        assert model["submission_id"] == sid
        assert model["timing"]["reason"] == "submitted"
        assert model["score"]["verified_count"] == 1
        assert client.get(f"{_session_url(sid)}/result").json() == model
        assert client.get("/api/mock/sessions/active").status_code == 404

    assert stats["opened"] == stats["closed"]


# --- concurrency ------------------------------------------------------------


def test_concurrent_finish_and_edit_are_serialized(tmp_path, monkeypatch):
    clock = FakeClock()
    app, _, _ = _build_app(tmp_path, clock=clock)
    entered = threading.Event()
    release = threading.Event()
    real_save = mock_routes_module.save_finished_submission

    def delayed_save(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return real_save(*args, **kwargs)

    monkeypatch.setattr(
        mock_routes_module, "save_finished_submission", delayed_save
    )

    with TestClient(app) as finish_client, TestClient(app) as edit_client:
        active = _start(finish_client)
        sid = active["session_id"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            finish_future = pool.submit(
                finish_client.post, f"{_session_url(sid)}/finish"
            )
            assert entered.wait(10)

            edit_future = pool.submit(
                edit_client.put,
                f"{_session_url(sid)}/answers/q1",
                json={"text": "4"},
            )
            time.sleep(0.2)
            assert edit_future.done() is False

            release.set()
            finish_response = finish_future.result(10)
            edit_response = edit_future.result(10)

        assert finish_response.status_code == 200
        assert finish_response.json()["answers"] == {}
        assert finish_response.json()["score"]["unanswered_count"] == 3
        assert edit_response.status_code == 409


# --- factory / definition validation ---------------------------------------


def test_router_module_has_no_default_database_or_store_dependency():
    source = inspect.getsource(mock_routes_module)
    assert "sqlite3.connect" not in source
    assert "from .store" not in source
    assert "import store" not in source
    assert "pathlib" not in source


def test_definition_rejects_missing_prompts_keys_and_official_source():
    with pytest.raises(MockDefinitionError):
        MockDefinition(
            definition_id=DEF_ID,
            title="Unit I mock",
            profile_id=PROFILE,
            profile_version=PROFILE_VERSION,
            duration_seconds=600,
            exam=_exam(),
            answer_specs=_specs(),
            prompts={"q1": _prompts()["q1"], "q2": _prompts()["q2"]},
            partial_syllabus=True,
            syllabus_disclosure="Partial.",
        )

    with pytest.raises(MockDefinitionError):
        MockDefinition(
            definition_id=DEF_ID,
            title="Unit I mock",
            profile_id=PROFILE,
            profile_version=PROFILE_VERSION,
            duration_seconds=600,
            exam=_exam(),
            answer_specs={"q1": AnswerSpec("integer", SENTINEL_KEYS[0])},
            prompts=_prompts(),
            partial_syllabus=True,
            syllabus_disclosure="Partial.",
        )

    with pytest.raises(MockDefinitionError):
        MockDefinition(
            definition_id=DEF_ID,
            title="Unit I mock",
            profile_id=PROFILE,
            profile_version=2**63,
            duration_seconds=600,
            exam=_exam(),
            answer_specs=_specs(),
            prompts=_prompts(),
            partial_syllabus=True,
            syllabus_disclosure="Partial.",
        )

    with pytest.raises(MockDefinitionError):
        MockPrompt("Imported question", ORIGIN_OFFICIAL_IMPORT)

    with pytest.raises(MockDefinitionError):
        MockDefinition(
            definition_id=DEF_ID,
            title="Unit I mock",
            profile_id=PROFILE,
            profile_version=PROFILE_VERSION,
            duration_seconds=600,
            exam=_exam(),
            answer_specs=_specs(),
            prompts=_prompts(),
            partial_syllabus=True,
            syllabus_disclosure="",
        )


def test_definition_is_private_and_mapping_inputs_are_snapshotted():
    specs = _specs()
    prompts = _prompts()
    definition = MockDefinition(
        definition_id=DEF_ID,
        title="Unit I mock",
        profile_id=PROFILE,
        profile_version=PROFILE_VERSION,
        duration_seconds=600,
        exam=_exam(),
        answer_specs=specs,
        prompts=prompts,
        partial_syllabus=True,
        syllabus_disclosure="Partial.",
    )

    specs["q2"] = AnswerSpec("integer", "999")
    prompts["q1"] = MockPrompt("Changed prompt", ORIGIN_ORIGINAL_PRACTICE)

    assert definition.answer_specs["q2"].value == SENTINEL_KEYS[0]
    assert definition.prompts["q1"].text.startswith("Original practice")
    with pytest.raises(TypeError):
        definition.answer_specs["q2"] = (  # pyright: ignore[reportIndexIssue]
            AnswerSpec("integer", "1")
        )
    with pytest.raises(TypeError):
        definition.prompts["q1"] = (  # pyright: ignore[reportIndexIssue]
            MockPrompt("x")
        )


def test_factory_rejects_inconsistent_registry_and_invalid_injections():
    with pytest.raises(MockDefinitionError):
        create_mock_router(
            {"different-id": _definition()}, FakeClock(), lambda: None
        )
    with pytest.raises(MockDefinitionError):
        create_mock_router(
            {DEF_ID: _definition()},
            None,  # pyright: ignore[reportArgumentType]
            lambda: None,
        )
    with pytest.raises(MockDefinitionError):
        create_mock_router(
            {DEF_ID: _definition()},
            FakeClock(),
            None,  # pyright: ignore[reportArgumentType]
        )
    with pytest.raises(MockDefinitionError):
        create_mock_router(
            {}, FakeClock(), lambda: None, prefix="api/mock"
        )


# --- definitions listing (EXAM06) ───────────────────────────────────────────


_LISTING_METADATA_KEYS = {
    "definition_id",
    "title",
    "profile_id",
    "profile_version",
    "duration_seconds",
    "item_count",
    "partial_syllabus",
    "syllabus_disclosure",
}


def test_definitions_listing_is_deterministic_and_whitelist_only(tmp_path):
    definitions = {
        "zeta-mock": _definition(definition_id="zeta-mock"),
        "alpha-mock": _definition(definition_id="alpha-mock"),
    }
    app, _, _ = _build_app(tmp_path, definitions=definitions)

    with TestClient(app) as client:
        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        body = listing.json()
        assert body["enumerable"] is True
        # Deterministic ID order — not insertion order.
        assert [i["definition_id"] for i in body["items"]] == [
            "alpha-mock",
            "zeta-mock",
        ]
        assert all(set(item) == _LISTING_METADATA_KEYS for item in body["items"])
        assert body["items"][0]["item_count"] == 3
        assert body["items"][0]["title"] == "Unit I mock"
        assert body["items"][0]["duration_seconds"] == 600
        assert body["items"][0]["profile_id"] == PROFILE
        assert body["items"][0]["profile_version"] == PROFILE_VERSION
        assert body["items"][0]["partial_syllabus"] is True
        _assert_no_private_keys(body)
        for sentinel in SENTINEL_KEYS:
            assert sentinel not in listing.text
        # No prompts, item ids or rules leak into the listing.
        assert "q1" not in listing.text
        assert "Original practice" not in listing.text
        assert "rubric" not in listing.text

        # Pure read: no sitting started, nothing archived.
        assert client.get("/api/mock/sessions/active").status_code == 404


def test_definitions_listing_does_not_touch_the_archive(tmp_path):
    app, db_path, stats = _build_app(tmp_path)

    with TestClient(app) as client:
        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        assert stats["opened"] == 0 and stats["closed"] == 0


def test_definitions_listing_is_a_frozen_snapshot_of_the_registry(tmp_path):
    definitions = {
        "zeta-mock": _definition(definition_id="zeta-mock"),
        "alpha-mock": _definition(definition_id="alpha-mock"),
    }
    app, _, _ = _build_app(tmp_path, definitions=definitions)

    with TestClient(app) as client:
        listing_before = client.get("/api/mock/definitions")
        assert listing_before.status_code == 200, listing_before.text
        before = listing_before.json()
        assert [i["definition_id"] for i in before["items"]] == [
            "alpha-mock",
            "zeta-mock",
        ]

        # The caller keeps mutating its own dict; the router's snapshot is
        # frozen at build time and start/list stay consistent.
        definitions["added-mock"] = _definition(definition_id="added-mock")
        listing_after = client.get("/api/mock/definitions")
        assert listing_after.status_code == 200, listing_after.text
        after = listing_after.json()
        assert after == before

        # Listing and starting agree on the frozen registry.
        started = client.post(
            "/api/mock/sessions", json={"definition_id": "alpha-mock"}
        )
        assert started.status_code == 201, started.text
        assert started.json()["definition_id"] == "alpha-mock"


def test_definitions_listing_for_callable_provider_is_explicit_empty(tmp_path):
    definitions = {DEF_ID: _definition()}

    def provider(definition_id):
        return definitions.get(definition_id)

    app, _, _ = _build_app(tmp_path, definitions=provider)

    with TestClient(app) as client:
        listing = client.get("/api/mock/definitions")
        assert listing.status_code == 200, listing.text
        assert listing.json() == {"items": [], "enumerable": False}

        # Starting by a known id still works.
        started = _start(client)
        assert started["definition_id"] == DEF_ID

        # Unknown ids still 404.
        assert client.post(
            "/api/mock/sessions", json={"definition_id": "ghost"}
        ).status_code == 404


def test_definitions_listing_does_not_grant_mastery(tmp_path):
    app, _, _ = _build_app(tmp_path)

    with TestClient(app) as client:
        body = client.get("/api/mock/definitions")
        assert body.status_code == 200, body.text
        body = body.json()
        _assert_no_mastery_keys(body)


# --- EXAM08-R1: trusted server time + deadline-conditional finish -----------


def test_active_view_carries_trusted_server_time(tmp_path):
    clock = FakeClock()
    app, _, stats = _build_app(tmp_path, clock=clock)

    with TestClient(app) as client:
        active = _start(client)
        assert active["server_now"] == "2026-03-01T09:00:00+00:00"
        assert active["remaining_seconds"] == 600
        assert active["hints"] == "off"

        clock.advance(90)
        client.put(
            f"{_session_url(active['session_id'])}/answers/q1",
            json={"text": "4"},
        )
        active_now = client.get("/api/mock/sessions/active")
        assert active_now.status_code == 200
        assert active_now.json()["server_now"] == "2026-03-01T09:01:30+00:00"
        assert active_now.json()["remaining_seconds"] == 510


def test_bad_clock_degrades_active_view_to_nulls_without_retrying(tmp_path):
    class FlakyClock:
        def __init__(self):
            self.broken = False

        def __call__(self):
            if self.broken:
                raise ValueError("clock went away")
            return START

    flaky = FlakyClock()
    app, _, _ = _build_app(tmp_path, clock=flaky)

    with TestClient(app) as client:
        active = _start(client)
        assert active["server_now"] is not None
        assert active["remaining_seconds"] == 600

        flaky.broken = True
        degraded = client.get("/api/mock/sessions/active")
        assert degraded.status_code == 200
        body = degraded.json()
        assert body["server_now"] is None
        assert body["remaining_seconds"] is None
        assert "score" not in degraded.text
        for sentinel in SENTINEL_KEYS:
            assert sentinel not in degraded.text


def test_conditional_finish_409_while_still_open_and_writes_nothing(tmp_path):
    clock = FakeClock()
    app, _, _ = _build_app(tmp_path, clock=clock)

    with TestClient(app) as client:
        active = _start(client)
        sid = active["session_id"]
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})

        conditional = client.post(
            f"{_session_url(sid)}/finish", json={"only_if_expired": True}
        )
        assert conditional.status_code == 409, conditional.text
        assert "still open" in conditional.text
        assert client.get(f"{_session_url(sid)}/result").status_code == 409
        assert (
            client.get("/api/mock/sessions/active").json()["drafts"]
            == {"q1": "4"}
        )
        assert conditional.json().get("timing") is None

        clock.advance(600)
        finish = client.post(
            f"{_session_url(sid)}/finish", json={"only_if_expired": True}
        )
        assert finish.status_code == 200, finish.text
        model = finish.json()
        assert model["submission_id"] == sid
        assert model["timing"]["reason"] == "timed_out"
        assert model["answers"] == {"q1": "4"}

        repeated = client.post(
            f"{_session_url(sid)}/finish", json={"only_if_expired": True}
        )
        assert repeated.status_code == 200
        assert repeated.json() == model


def test_conditional_finish_rejects_forged_fields_like_normal(tmp_path):
    clock = FakeClock()
    app, _, _ = _build_app(tmp_path, clock=clock)

    with TestClient(app) as client:
        active = _start(client)
        sid = active["session_id"]

        assert client.post(
            f"{_session_url(sid)}/finish",
            json={"only_if_expired": True, "score": 100},
        ).status_code == 422
        assert client.post(
            f"{_session_url(sid)}/finish",
            json={"only_if_expired": 1},
        ).status_code == 422
        assert client.post(
            f"{_session_url(sid)}/finish",
            json={"only_if_expired": "yes"},
        ).status_code == 422

        assert client.get(
            f"{_session_url(sid)}/result"
        ).status_code == 409

        normal = client.post(f"{_session_url(sid)}/finish")
        assert normal.status_code == 200, normal.text
        assert normal.json()["timing"]["reason"] == "submitted"


def test_conditional_finish_is_a_safe_retry_after_archive_failure(tmp_path):
    clock = FakeClock()
    app, db_path, _ = _build_app(tmp_path, clock=clock)

    with TestClient(app) as client:
        # Seed the archive schema with a finished, archived sitting first
        # (same pattern as test_archive_write_failure_keeps_frozen_receipt_retryable).
        seed = _start(client)
        clock.advance(1)
        assert client.post(
            f"{_session_url(seed['session_id'])}/finish"
        ).status_code == 200

        target = _start(client)
        sid = target["session_id"]
        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})
        clock.advance(10)

        raw = sqlite3.connect(str(db_path))
        try:
            raw.execute(
                "CREATE TRIGGER exam05_block_finish "
                "BEFORE INSERT ON mathmentor_mock_archive_submissions "
                "BEGIN SELECT RAISE(ABORT, 'exam05 blocked insert'); END"
            )
            raw.commit()
        finally:
            raw.close()

        failed = client.post(f"{_session_url(sid)}/finish")
        assert failed.status_code == 503, failed.text

        conditional = client.post(
            f"{_session_url(sid)}/finish", json={"only_if_expired": True}
        )
        assert conditional.status_code == 503, conditional.text
        assert conditional.json().get("timing") is None

        raw = sqlite3.connect(str(db_path))
        try:
            raw.execute("DROP TRIGGER exam05_block_finish")
            raw.commit()
        finally:
            raw.close()

        retried = client.post(
            f"{_session_url(sid)}/finish", json={"only_if_expired": True}
        )
        assert retried.status_code == 200, retried.text
        assert retried.json()["timing"]["reason"] == "submitted"
        assert client.get(f"{_session_url(sid)}/result").json() == retried.json()


def test_full_flow_with_trusted_time_fields(tmp_path):
    clock = FakeClock()
    app, _, _ = _build_app(tmp_path, clock=clock)

    with TestClient(app) as client:
        active = _start(client)
        sid = active["session_id"]
        assert set(active.keys()) >= {
            "session_id",
            "status",
            "definition_id",
            "definition",
            "started_at",
            "deadline",
            "hints",
            "server_now",
            "remaining_seconds",
            "items",
            "drafts",
        }

        _assert_no_private_keys(active)

        client.put(f"{_session_url(sid)}/answers/q1", json={"text": "4"})
        saved = client.get("/api/mock/sessions/active")
        assert saved.json()["remaining_seconds"] == 600
        assert saved.json()["server_now"] == "2026-03-01T09:00:00+00:00"
