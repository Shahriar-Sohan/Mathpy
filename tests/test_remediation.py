"""TDD tests for real mistake review, worked examples and fresh practice retries (REMEDY-01).

Covers the bounded, deterministic selection of graded-incorrect practice mistakes
(excluding review attempts / unsubmitted / correct / unparseable / non-playable
skills), the honest worked-example recommendation chain (own eligible skill,
else the nearest eligible prerequisite — never a fabricated misconception), the
fresh-retry guard (locked/pending skills, missing/not-wrong/non-practice ids,
distinct-prompt guarantee with bounded attempts on a small generator space),
and the API views (no seed/answer/private-answer leaks, full display states).

Pure-policy tests pin the selection and recommendation rules; store/API tests
pin persistence, re-open recovery and the exact HTTP contract on a disposable
SQLite database with a fake clock.
"""
import dataclasses
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.manifest import load_default_graph
from mathmentor.remediation import (
    MISTAKE_LIMIT,
    order_attempts,
    recommend_worked_example,
    select_mistakes,
)
from mathmentor.store import Store


NOW = "2026-12-03T09:00:00Z"
LATER = "2026-12-03T09:30:00Z"


class FakeClock:
    def __init__(self, iso):
        self._iso = iso

    def __call__(self):
        return self._iso

    def set(self, iso):
        self._iso = iso


@pytest.fixture()
def clock():
    return FakeClock(NOW)


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "remediation.db"


@pytest.fixture()
def app(db_path, clock):
    return create_app(db_path=db_path, clock=clock)


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def store(app):
    return app.state.store


# --- helpers ────────────────────────────────────────────────────────────────

def _practice_and_submit(client, store, skill_id="sn.counting", answer="999"):
    """A fresh practice variant, submitted with an intentionally wrong answer."""
    resp = client.post(f"/api/practice/{skill_id}")
    assert resp.status_code == 200, resp.text
    attempt_id = resp.json()["attempt_id"]
    resp = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": answer})
    assert resp.status_code == 200, resp.text
    assert resp.json()["correct"] is False
    return attempt_id


def _correct_attempt(client, store, skill_id="sn.counting"):
    resp = client.post(f"/api/practice/{skill_id}")
    assert resp.status_code == 200, resp.text
    attempt_id = resp.json()["attempt_id"]
    attempt = store.get_attempt(attempt_id)
    resp = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": attempt["answer_value"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["correct"] is True
    return attempt_id


def _insert_attempt(db_path, skill_id, attempt_kind="practice", prompt="Inserted prompt",
                    parsed: str | None = "999", message="Not quite — check your working.",
                    created_at=NOW, submitted_at=LATER, seed=1, answer_value="7",
                    status="submitted", graded=1, correct=0, verified=0):
    """Directly insert an attempt row (bypasses the eligibility gate)."""
    import secrets
    attempt_id = f"att_{secrets.token_hex(12)}"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO attempts (id, skill_id, kind, prompt, answer_kind, answer_value, seed,"
        " status, hint_level, assistance, parsed, correct, verified, graded, message,"
        " created_at, updated_at, submitted_at, attempt_kind)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 'none', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            attempt_id, skill_id, "count_items", prompt, "integer", answer_value, seed,
            status, parsed, correct, verified, graded, message,
            created_at, created_at, submitted_at, attempt_kind,
        ),
    )
    conn.commit()
    conn.close()
    return attempt_id


def _row(attempt_id, **overrides):
    row = {
        "id": attempt_id,
        "skill_id": "sn.counting",
        "kind": "count_items",
        "prompt": f"Count the counters: ● ● ● {attempt_id}",
        "status": "submitted",
        "hint_level": 0,
        "assistance": "none",
        "parsed": "999",
        "correct": 0,
        "verified": 0,
        "graded": 1,
        "message": "Not quite — check your working.",
        "created_at": LATER,
        "updated_at": LATER,
        "submitted_at": LATER,
        "attempt_kind": "practice",
    }
    row.update(overrides)
    return row


# --- pure policy: deterministic ordering and bounded selection ---------------

def test_order_attempts_is_deterministic():
    rows = [
        _row("att_b", submitted_at=LATER),
        _row("att_a", submitted_at=LATER),
        _row("att_c", submitted_at=NOW),
    ]
    # most recent first; ties (identical submitted_at) break by id descending
    ordered = order_attempts(rows)
    assert [r["id"] for r in ordered] == ["att_b", "att_a", "att_c"]


def test_select_mistakes_keeps_only_graded_incorrect_practice_rows():
    rows = [
        _row("att_wrong"),                                                       # keep
        _row("att_review_wrong", attempt_kind="review"),                         # exclude
        _row("att_in_progress", status="in_progress", submitted_at=None),        # exclude
        _row("att_correct", correct=1, verified=1),                             # exclude
        _row("att_unparseable", graded=0, parsed=None),                          # exclude
        _row("att_hinted_wrong", assistance="hint", hint_level=1),              # keep
        _row("att_missing_submitted_at", submitted_at=None),                     # exclude
    ]
    mistakes = select_mistakes(rows)
    assert {m["id"] for m in mistakes} == {"att_wrong", "att_hinted_wrong"}


def test_select_mistakes_is_bounded_and_returns_most_recent_first():
    rows = [
        _row(f"att_{i}", submitted_at=f"2026-12-03T09:0{i}:00Z", created_at=f"2026-12-03T09:0{i}:00Z")
        for i in range(7)
    ]
    mistakes = select_mistakes(rows, limit=5)
    assert len(mistakes) == 5
    assert [m["id"] for m in mistakes] == [f"att_{i}" for i in (6, 5, 4, 3, 2)]


def test_select_mistakes_empty_is_empty():
    assert select_mistakes([]) == []
    assert select_mistakes([_row("att_ok", correct=1, verified=1)]) == []


# --- pure policy: honest worked-example recommendation chain ------------------

def _example(source_id):
    return {
        "title": f"Example: {source_id}",
        "prompt": f"Prompt for {source_id}",
        "steps": ["s1", "s2"],
        "answer": "42",
    }


def test_recommend_own_skill_when_eligible_and_has_example():
    rec = recommend_worked_example(
        skill_id="sn.counting",
        skill=_skill("sn.counting"),
        eligible_reason_of=lambda sid: None if sid == "sn.counting" else "locked",
        example_of=lambda sid: _example(sid) if sid == "sn.counting" else None,
        title_of=lambda sid: sid,
    )
    assert rec["source"] == "skill"
    assert rec["skill_id"] == "sn.counting"
    assert rec["title"] == "Example: sn.counting"
    assert rec["answer"] == "42"


def test_recommend_falls_back_to_nearest_eligible_prerequisite():
    rec = recommend_worked_example(
        skill_id="sn.equal_groups",
        skill=_skill("sn.equal_groups", prerequisites=("sn.counting",)),
        eligible_reason_of=lambda sid: None if sid == "sn.counting" else "locked",
        example_of=lambda sid: _example("sn.counting") if sid == "sn.counting" else None,
        title_of=lambda sid: {"sn.counting": "Counting objects"}.get(sid, sid),
    )
    assert rec["source"] == "prerequisite"
    assert rec["skill_id"] == "sn.counting"
    assert "Counting objects" in rec["label"]


def test_recommend_skips_ineligible_prerequisites():
    rec = recommend_worked_example(
        skill_id="sn.equal_groups",
        skill=_skill("sn.equal_groups", prerequisites=("sn.counting", "sn.unit-i.sets")),
        eligible_reason_of=lambda sid: None if sid == "sn.unit-i.sets" else "locked",
        example_of=lambda sid: _example(sid),
        title_of=lambda sid: sid,
    )
    # the skipped prerequisite comes first in order but is ineligible
    assert rec["skill_id"] == "sn.unit-i.sets"


def test_recommend_none_when_no_own_or_prerequisite_chain_has_example():
    rec = recommend_worked_example(
        skill_id="sn.equal_groups",
        skill=_skill("sn.equal_groups", prerequisites=("sn.counting",)),
        eligible_reason_of=lambda sid: None,
        example_of=lambda sid: None,   # the graph has no content for it
        title_of=lambda sid: sid,
    )
    assert rec is None


def test_recommend_falls_through_when_own_skill_lacks_example():
    rec = recommend_worked_example(
        skill_id="sn.equal_groups",
        skill=_skill("sn.equal_groups", prerequisites=("sn.counting",)),
        eligible_reason_of=lambda sid: None,
        example_of=lambda sid: _example("sn.counting") if sid == "sn.counting" else None,
        title_of=lambda sid: sid,
    )
    assert rec["source"] == "prerequisite"
    assert rec["skill_id"] == "sn.counting"


def _skill(skill_id, prerequisites=()):
    from mathmentor.contracts import ExerciseSpec, SkillNode
    return SkillNode(
        id=skill_id,
        title=skill_id,
        strand="number-foundations",
        prerequisites=tuple(prerequisites),
        status="playable",
        exercise_spec=ExerciseSpec(family="count_items", context="counters", min_value=2, max_value=20),
        source=None,
    )


# --- API: mistakes list shape and privacy ────────────────────────────────────

def test_mistakes_empty_state_is_honest(client):
    resp = client.get("/api/remediation/mistakes")
    assert resp.status_code == 200
    body = resp.json()
    assert body["mistakes"] == []
    assert body["total"] == 0


def test_mistakes_list_records_wrong_practice_with_parsed_answer(client, store):
    attempt_id = _practice_and_submit(client, store, answer="999")
    resp = client.get("/api/remediation/mistakes")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    mistake = body["mistakes"][0]
    assert mistake["attempt_id"] == attempt_id
    assert mistake["skill_id"] == "sn.counting"
    assert mistake["skill_title"] == "Counting objects"
    assert mistake["parsed"] == "999"
    assert mistake["prompt"]
    assert mistake["submitted_at"]
    # the actual authored lesson why travels with the mistake
    assert "Counting is the foundation" in mistake["why"]
    assert mistake["worked_example"]["source"] == "skill"
    assert mistake["worked_example"]["skill_id"] == "sn.counting"


def test_mistakes_response_never_leaks_private_fields(client, store):
    attempt_id = _practice_and_submit(client, store, answer="999")
    body = client.get("/api/remediation/mistakes").json()
    raw = json.dumps(body)
    # no private key fields, no generation seeds
    assert "answer_value" not in raw
    assert "seed" not in raw.lower()
    attempt = store.require_attempt(attempt_id)
    assert str(attempt["seed"]) not in raw


def test_mistakes_excludes_review_and_correct_attempts_and_is_bounded(client, store):
    # 6 wrong counting attempts
    ids = [_practice_and_submit(client, store, answer="999") for _ in range(6)]
    # one wrong review-flavored row (direct insert, attempt_kind=review)
    _insert_attempt(client.app.state.store.db_path, "sn.counting", attempt_kind="review")
    # one unparseable attempt (graded=0)
    _insert_attempt(client.app.state.store.db_path, "sn.counting", parsed=None, graded=0, correct=0)
    # one correct practice attempt (exclude)
    _correct_attempt(client, store)
    body = client.get("/api/remediation/mistakes").json()
    shown = {m["attempt_id"] for m in body["mistakes"]}
    assert body["total"] == 6
    assert len(body["mistakes"]) == MISTAKE_LIMIT  # bounded for display
    assert shown <= set(ids)
    # with a larger bound, all six wrong attempts appear — nothing else does
    body_full = client.get("/api/remediation/mistakes?limit=50").json()
    assert {m["attempt_id"] for m in body_full["mistakes"]} == set(ids)
    assert body_full["total"] == 6


def test_mistakes_survives_reopen_of_the_database(db_path, clock):
    app1 = create_app(db_path=db_path, clock=clock)
    with TestClient(app1) as c1:
        attempt_id = _practice_and_submit(c1, app1.state.store, answer="999")
    app2 = create_app(db_path=db_path, clock=clock)
    with TestClient(app2) as c2:
        body = c2.get("/api/remediation/mistakes").json()
        assert any(m["attempt_id"] == attempt_id for m in body["mistakes"])


# --- API/store: fresh retry guard --------------------------------------------

def test_retry_unknown_attempt_is_404(client):
    resp = client.post("/api/remediation/att_missing/retry")
    assert resp.status_code == 404


def test_retry_refuses_correct_attempt(client, store):
    correct_id = _correct_attempt(client, store)
    resp = client.post(f"/api/remediation/{correct_id}/retry")
    assert resp.status_code == 422


def test_retry_refuses_unparseable_and_in_progress_attempts(client, store, db_path):
    bad = _insert_attempt(db_path, "sn.counting", parsed=None, graded=0, correct=0)
    assert client.post(f"/api/remediation/{bad}/retry").status_code == 422
    resp = client.post("/api/practice/sn.counting")
    in_progress = resp.json()["attempt_id"]
    assert client.post(f"/api/remediation/{in_progress}/retry").status_code == 422


def test_retry_refuses_review_attempts(client, store, db_path):
    review_id = _insert_attempt(db_path, "sn.counting", attempt_kind="review")
    resp = client.post(f"/api/remediation/{review_id}/retry")
    assert resp.status_code == 422


def test_retry_refuses_locked_skill(client, db_path):
    locked_id = _insert_attempt(db_path, "sn.equal_groups")
    resp = client.post(f"/api/remediation/{locked_id}/retry")
    assert resp.status_code == 403


def test_retry_refuses_unknown_skill(client, db_path):
    unknown_id = _insert_attempt(db_path, "sn.does-not-exist")
    resp = client.post(f"/api/remediation/{unknown_id}/retry")
    assert resp.status_code == 404


def test_retry_generates_distinct_fresh_practice_attempt(client, store):
    failed_id = _practice_and_submit(client, store, answer="999")
    resp = client.post(f"/api/remediation/{failed_id}/retry")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["attempt_id"] != failed_id
    assert body["skill_id"] == "sn.counting"
    assert body["attempt_kind"] == "practice"
    assert body["status"] == "in_progress"
    failed = store.get_attempt(failed_id)
    fresh = store.get_attempt(body["attempt_id"])
    assert fresh["prompt"] != failed["prompt"]
    assert fresh["answer_value"] != failed["answer_value"]
    # the fresh attempt is a second variant — never the same prompt; the
    # old answer and seed are not reused to build it
    assert fresh["prompt"] != failed["prompt"]
    # the retry view routes through the same public attempt shape — no leaks
    assert "answer_value" not in json.dumps(body)
    assert "seed" not in json.dumps(body).lower()


def test_retry_generation_exhaustion_is_honest_and_creates_nothing(db_path, clock):
    # a spec whose space collapses to a single distinct prompt can never
    # produce a fresh one — the refusal must be explicit and leave no row
    graph = load_default_graph()
    base_spec = graph.skills["sn.counting"].exercise_spec
    assert base_spec is not None
    one_value_spec = dataclasses.replace(base_spec, min_value=5, max_value=5)
    skills = dict(graph.skills)
    skills["sn.counting"] = dataclasses.replace(graph.skills["sn.counting"], exercise_spec=one_value_spec)
    new_graph = dataclasses.replace(graph, skills=skills)
    app = create_app(db_path=db_path, graph=new_graph, clock=clock)
    with TestClient(app) as c:
        failed_id = _insert_attempt(db_path, "sn.counting", prompt="Count the counters: ● ● ● ● ●")
        before = c.app.state.store.stats("sn.counting")["started"]
        resp = c.post(f"/api/remediation/{failed_id}/retry")
        assert resp.status_code == 500, resp.text
        assert "distinct" in resp.json()["detail"].lower()
        assert c.app.state.store.stats("sn.counting")["started"] == before  # no row created


def test_retry_routes_through_existing_grading_and_assistance_rules_without_mastery(client, store):
    failed_id = _practice_and_submit(client, store, answer="999")
    resp = client.post(f"/api/remediation/{failed_id}/retry")
    assert resp.status_code == 200
    fresh_id = resp.json()["attempt_id"]
    # hint through the shared route works on the fresh attempt
    hint_resp = client.post(f"/api/attempts/{fresh_id}/hint")
    assert hint_resp.status_code == 200
    # submit through the shared route: the learner's own answer is graded
    fresh = store.get_attempt(fresh_id)
    ok = client.post(f"/api/attempts/{fresh_id}/submit", json={"answer": fresh["answer_value"]})
    assert ok.status_code == 200
    assert ok.json()["correct"] is True
    assert ok.json()["mastered"] is False
    # wrong retry answer also routes through the same grader
    resp2 = client.post(f"/api/remediation/{failed_id}/retry")
    assert resp2.status_code == 200
    fresh2 = resp2.json()["attempt_id"]
    bad = client.post(f"/api/attempts/{fresh2}/submit", json={"answer": "999"})
    assert bad.status_code == 200
    assert bad.json()["correct"] is False
    assert bad.json()["mastered"] is False


def test_retry_fresh_attempt_is_not_a_review_schedule_mover(client, store, db_path):
    # a practice retry never advances or creates a review schedule
    failed_id = _practice_and_submit(client, store, answer="999")
    resp = client.post(f"/api/remediation/{failed_id}/retry")
    assert resp.status_code == 200
    assert store.review_schedule("sn.counting") is None


def test_worked_example_falls_back_to_eligible_prerequisite_for_locked_skill_mistake(client, db_path):
    # a graded-incorrect attempt on a locked skill (direct insert bypass) must
    # still surface the worked example of its nearest eligible prerequisite
    locked_id = _insert_attempt(db_path, "sn.equal_groups", parsed="999")
    body = client.get("/api/remediation/mistakes").json()
    assert body["total"] == 1
    mistake = body["mistakes"][0]
    assert mistake["skill_id"] == "sn.equal_groups"
    worked = mistake["worked_example"]
    assert worked["source"] == "prerequisite"
    assert worked["skill_id"] == "sn.counting"
    assert worked["title"] == "Example: counting counters"
    assert "Counting objects" in worked["label"]


def test_mistakes_total_counts_unsupported_skills_out(client, db_path):
    # an unsupported skill (pending) mistake is never reported, even if a row exists
    _insert_attempt(db_path, "sn.unit-i.sets", parsed="999")
    body = client.get("/api/remediation/mistakes").json()
    assert body["total"] == 0
    assert body["mistakes"] == []


def test_mistakes_order_is_most_recent_first(client, store):
    ids = []
    for answer in ("101", "102"):
        ids.append(_practice_and_submit(client, store, answer=answer))
    clock = client.app.state.store.clock
    clock.set(LATER)
    ids.append(_practice_and_submit(client, store, answer="103"))
    body = client.get("/api/remediation/mistakes").json()
    shown = [m["attempt_id"] for m in body["mistakes"]]
    assert shown[0] == ids[2]  # the LATER attempt is most recent
    assert set(shown[1:]) == {ids[0], ids[1]}  # tie rows appear, deterministic order
