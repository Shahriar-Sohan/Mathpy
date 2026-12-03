"""Tests for the time-budgeted daily learning plan (pure builder + API).

Pure-builder tests pin the deterministic contract:
* the fresh 60-minute plan is exactly 10 theory / 35 practice / 10 corrections / 5 exit;
* every supported capacity (15/30/60/90/120) is allocated into integer minutes
  summing exactly to the budget (largest-remainder, stable tie-break);
* due reviews are budgeted inside the practice block — the exit stage is never
  pushed out past the hour; excess reviews are explicitly deferred;
* only playable, eligible, due skills are used — nothing is fabricated;
* locked/pending due reviews are surfaced as blocked (never offered an action);
* mastered skills are scheduled as reviews (mastery is never revoked);
* the plan is deterministic for identical inputs.

API tests pin the wired endpoint: /api/daily-plan, separate from the
backward-compatible /api/plan, on a disposable SQLite database with a fake
clock.
"""
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.daily_plan import (
    DAILY_PLAN_CAPACITY_MINUTES,
    DEFAULT_DAILY_PLAN_CAPACITY_MINUTES,
    DueReviewCandidate,
    REVIEW_SLOT_MINUTES,
    allocate_stages,
    build_daily_plan,
)

NOW = "2026-12-02T09:00:00Z"


# --- allocation: exact integer minutes summing to the budget ──────────────────

def test_allocate_stages_fresh_60_exact_split():
    stages = allocate_stages(60)
    assert stages == {"theory": 10, "practice": 35, "corrections": 10, "exit": 5}
    assert sum(stages.values()) == 60


def test_allocate_stages_floor_15_edge():
    stages = allocate_stages(15)
    assert stages == {"theory": 3, "practice": 9, "corrections": 2, "exit": 1}
    assert sum(stages.values()) == 15


def test_allocate_stages_other_capacities_sum_exactly():
    assert allocate_stages(30) == {"theory": 5, "practice": 18, "corrections": 5, "exit": 2}
    assert allocate_stages(90) == {"theory": 15, "practice": 53, "corrections": 15, "exit": 7}
    assert allocate_stages(120) == {"theory": 20, "practice": 70, "corrections": 20, "exit": 10}


def test_allocate_stages_sums_equal_budget_for_all_capacities():
    for capacity in DAILY_PLAN_CAPACITY_MINUTES:
        stages = allocate_stages(capacity)
        assert sum(stages.values()) == capacity
        assert set(stages) == {"theory", "practice", "corrections", "exit"}
        # exit stage is never pushed out — it always exists with >= 1 minute
        assert stages["exit"] >= 1


def test_allocate_stages_rejects_invalid_capacity():
    with pytest.raises(ValueError):
        allocate_stages(45)
    with pytest.raises(ValueError):
        allocate_stages(0)
    with pytest.raises(ValueError):
        allocate_stages("60")
    with pytest.raises(ValueError):
        allocate_stages(True)


def test_allocate_stages_is_deterministic():
    assert allocate_stages(60) == allocate_stages(60)
    assert allocate_stages(15) == allocate_stages(15)


# --- fresh learner ────────────────────────────────────────────────────────────

def test_fresh_learner_plan_exact_split_and_actions():
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"])
    assert plan.date == "2026-12-02"
    assert plan.capacity_minutes == 60
    assert plan.learning_skill_id == "sn.counting"
    assert plan.eligible_skills == ("sn.counting",)
    assert [s.stage for s in plan.stages] == ["theory", "practice", "corrections", "exit"]
    by_stage = {s.stage: s for s in plan.stages}
    assert by_stage["theory"].minutes == 10
    assert by_stage["practice"].minutes == 35
    assert by_stage["corrections"].minutes == 10
    assert by_stage["exit"].minutes == 5
    assert sum(s.minutes for s in plan.stages) == 60
    # buttons only where the backend supports the flow
    assert by_stage["theory"].action == "lesson"
    assert by_stage["practice"].action == "practice"
    assert by_stage["corrections"].action is None
    assert by_stage["exit"].action is None
    assert by_stage["theory"].skill_id == "sn.counting"
    assert by_stage["practice"].skill_id == "sn.counting"
    assert by_stage["exit"].skill_id is None
    # every stage names a skill, minutes and a real note
    for stage in plan.stages:
        assert stage.minutes >= 1
        assert stage.note
    assert plan.reviews == ()
    assert plan.review_cap == 3          # 35 practice minutes // 10-min slots
    assert plan.review_accepted == 0
    assert plan.review_deferred_over_budget == 0
    assert plan.review_blocked == 0
    assert plan.used_minutes == 60
    # free practice minutes after the accepted reviews (none) = the whole block
    assert plan.remaining_minutes == 35


def test_fresh_plan_default_capacity_is_60():
    plan = build_daily_plan(NOW, eligible_skills=["sn.counting"])
    assert plan.capacity_minutes == DEFAULT_DAILY_PLAN_CAPACITY_MINUTES
    assert sum(s.minutes for s in plan.stages) == 60


def test_fresh_plan_stages_omit_actions_when_nothing_is_eligible():
    plan = build_daily_plan(NOW, 60, eligible_skills=[])
    assert plan.learning_skill_id is None
    assert plan.eligible_skills == ()
    for stage in plan.stages:
        assert stage.action is None
        assert stage.skill_id is None
        assert "Nothing is eligible" in stage.note or "nothing" in stage.note.lower()
    # exit always present; stages still sum to the budget
    assert plan.stages[-1].stage == "exit"
    assert sum(s.minutes for s in plan.stages) == 60


def test_fresh_state_is_explicit_not_fake_due_data():
    # No proposed reviews, no eligible skills -> the plan is empty, not fabricated.
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=[])
    assert plan.reviews == ()
    assert plan.review_cap == 3
    assert plan.reviews == ()


def test_selected_durations_sum_to_budget_when_eligible():
    for capacity in DAILY_PLAN_CAPACITY_MINUTES:
        plan = build_daily_plan(NOW, capacity, eligible_skills=["sn.counting"])
        assert sum(s.minutes for s in plan.stages) == capacity
        assert plan.used_minutes == capacity


def test_no_fake_due_data_when_nothing_due():
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=[])
    assert plan.reviews == ()
    assert plan.review_accepted == 0


def test_exit_stage_never_pushed_out_by_reviews():
    # 4 due eligible skills (one slot each) — the exit stage stays; extras defer.
    candidates = [
        DueReviewCandidate(skill_id=skill_id, due_date="2026-12-02")
        for skill_id in ("sn.a", "sn.b", "sn.c", "sn.d")
    ]
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)
    assert plan.stages[-1].stage == "exit"
    assert plan.stages[-1].minutes == 5
    assert sum(s.minutes for s in plan.stages) == 60
    assert plan.review_accepted == 3
    assert plan.review_deferred_over_budget == 1


# --- due reviews ─────────────────────────────────────────────────────────────

def test_due_reviews_accepted_in_stable_order():
    candidates = [
        DueReviewCandidate(skill_id="sn.b", due_date="2026-12-01"),
        DueReviewCandidate(skill_id="sn.a", due_date="2026-12-01"),
        DueReviewCandidate(skill_id="sn.c", due_date="2026-11-30"),
    ]
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)
    assert [r.skill_id for r in plan.reviews] == ["sn.c", "sn.a", "sn.b"]
    assert plan.review_accepted == 3
    assert plan.review_deferred_over_budget == 0
    # the practice block absorbed 3 review slots; 5 minutes of practice remain
    assert plan.remaining_minutes == 35 - 3 * REVIEW_SLOT_MINUTES


def test_due_review_over_cap_is_explicitly_deferred():
    candidates = [
        DueReviewCandidate(skill_id=f"sn.{letter}", due_date="2026-12-02")
        for letter in ("a", "b", "c", "d")
    ]
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)
    assert plan.review_accepted == 3
    assert plan.review_deferred_over_budget == 1
    deferred = [r for r in plan.reviews if r.deferred]
    assert [r.skill_id for r in deferred] == ["sn.d"]
    assert deferred[0].reason == "over_budget"
    assert deferred[0].minutes == REVIEW_SLOT_MINUTES
    # accepted reviews are not marked deferred
    accepted = [r for r in plan.reviews if not r.deferred]
    assert [r.skill_id for r in accepted] == ["sn.a", "sn.b", "sn.c"]


def test_locked_due_reviews_are_blocked_never_offered():
    candidates = [
        DueReviewCandidate(skill_id="sn.a", due_date="2026-12-02"),
        DueReviewCandidate(
            skill_id="sn.locked",
            due_date="2026-12-02",
            eligible=False,
            lock_reason="locked",
        ),
    ]
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)
    accepted = [r for r in plan.reviews if not r.deferred]
    blocked = [r for r in plan.reviews if r.deferred and r.reason == "not_eligible"]
    assert [r.skill_id for r in accepted] == ["sn.a"]
    assert [r.skill_id for r in blocked] == ["sn.locked"]
    assert blocked[0].eligible is False
    assert blocked[0].lock_reason == "locked"
    assert plan.review_blocked == 1
    assert plan.review_accepted == 1
    assert plan.review_deferred_over_budget == 0


def test_due_review_with_future_date_is_excluded():
    candidates = [
        DueReviewCandidate(skill_id="sn.future", due_date="2026-12-03"),
        DueReviewCandidate(skill_id="sn.today", due_date="2026-12-02"),
    ]
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)
    assert [r.skill_id for r in plan.reviews] == ["sn.today"]


def test_mastered_due_reviews_included_by_default():
    candidates = [
        DueReviewCandidate(skill_id="sn.a", due_date="2026-12-02", mastered=True),
    ]
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)
    assert [r.skill_id for r in plan.reviews] == ["sn.a"]
    assert plan.reviews[0].mastered is True
    assert plan.review_accepted == 1


def test_mastered_due_reviews_excluded_when_disabled():
    candidates = [
        DueReviewCandidate(skill_id="sn.a", due_date="2026-12-02", mastered=True),
    ]
    plan = build_daily_plan(
        NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates,
        include_mastered=False,
    )
    assert plan.reviews == ()
    assert plan.review_accepted == 0


def test_due_reviews_only_from_proposed_skills():
    # A pending/locked skill that the caller never proposed is never invented.
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=[])
    assert plan.reviews == ()


# --- floor edge: 15-minute budget ─────────────────────────────────────────────

def test_floor_edge_15_minute_budget_no_review_fits():
    # 15 -> practice block 9 min < 10-min review slot: zero reviews fit.
    plan = build_daily_plan(
        NOW, 15,
        eligible_skills=["sn.counting"],
        due_reviews=[DueReviewCandidate(skill_id="sn.a", due_date="2026-12-02")],
    )
    assert sum(s.minutes for s in plan.stages) == 15
    assert plan.review_cap == 0
    assert plan.review_accepted == 0
    assert plan.review_deferred_over_budget == 1
    assert plan.reviews[0].reason == "over_budget"
    assert plan.stages[-1].stage == "exit"
    assert plan.stages[-1].minutes == 1
    assert plan.remaining_minutes == 9


def test_larger_budget_fits_more_reviews():
    candidates = [
        DueReviewCandidate(skill_id=f"sn.{letter}", due_date="2026-12-02")
        for letter in ("a", "b", "c", "d", "e", "f", "g", "h")
    ]
    plan = build_daily_plan(NOW, 120, eligible_skills=["sn.counting"], due_reviews=candidates)
    assert plan.review_cap == 7          # 70 practice minutes // 10
    assert plan.review_accepted == 7
    assert plan.review_deferred_over_budget == 1


# --- determinism and validation ──────────────────────────────────────────────

def test_plan_is_deterministic_for_identical_inputs():
    candidates = [
        DueReviewCandidate(skill_id="sn.b", due_date="2026-12-01"),
        DueReviewCandidate(skill_id="sn.a", due_date="2026-12-01"),
    ]
    p1 = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)
    p2 = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)
    assert p1 == p2


def test_duplicate_due_review_skill_rejected():
    candidates = [
        DueReviewCandidate(skill_id="sn.a", due_date="2026-12-02"),
        DueReviewCandidate(skill_id="sn.a", due_date="2026-12-01"),
    ]
    with pytest.raises(ValueError, match="duplicate"):
        build_daily_plan(NOW, 60, eligible_skills=["sn.counting"], due_reviews=candidates)


def test_duplicate_eligible_skill_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        build_daily_plan(NOW, 60, eligible_skills=["sn.counting", "sn.counting"])


def test_invalid_capacity_and_now_rejected():
    with pytest.raises(ValueError):
        build_daily_plan(NOW, 45, eligible_skills=["sn.counting"])
    with pytest.raises(ValueError):
        build_daily_plan("not-a-date", 60, eligible_skills=["sn.counting"])
    with pytest.raises(ValueError):
        build_daily_plan("2026-12-02T09:00:00", 60, eligible_skills=["sn.counting"])  # naive


def test_non_candidate_due_review_rejected():
    with pytest.raises(ValueError, match="DueReviewCandidate"):
        build_daily_plan(NOW, 60, eligible_skills=["sn.counting"],
                         due_reviews=[{"skill_id": "sn.a"}])


def test_due_review_candidate_validates_inputs():
    with pytest.raises(ValueError):
        DueReviewCandidate(skill_id="  ", due_date="2026-12-02")
    with pytest.raises(ValueError):
        DueReviewCandidate(skill_id="sn.a", due_date="2026-13-99")
    with pytest.raises(ValueError):
        DueReviewCandidate(skill_id="sn.a", due_date="2026-12-02", eligible="yes")


def test_stage_notes_name_the_skill_and_stage():
    plan = build_daily_plan(NOW, 60, eligible_skills=["sn.counting"])
    by_stage = {s.stage: s for s in plan.stages}
    # the theory and practice stages name the skill; the exit stage does not
    assert by_stage["theory"].skill_id == "sn.counting"
    assert by_stage["practice"].skill_id == "sn.counting"
    assert by_stage["corrections"].skill_id == "sn.counting"
    assert by_stage["exit"].skill_id is None
    assert "visual" in by_stage["theory"].label.lower()
    assert "practice" in by_stage["practice"].label.lower()


# --- clock / API wiring ──────────────────────────────────────────────────────

class FakeClock:
    def __init__(self, iso):
        self._iso = iso

    def __call__(self):
        return self._iso

    def set(self, iso):
        self._iso = iso


@pytest.fixture()
def clock():
    return FakeClock("2026-12-02T09:00:00Z")


@pytest.fixture()
def client(tmp_path, clock):
    db_path = tmp_path / "mathmentor.db"
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def store(client):
    return client.app.state.store


def _checkpoint_start(client, skill_id="sn.counting", kind="checkpoint"):
    url = f"/api/skills/{skill_id}/checkpoint"
    if kind == "confirmation":
        url += "/confirmation"
    resp = client.post(url)
    assert resp.status_code == 200, resp.text
    return resp.json()["checkpoint_id"]


def _checkpoint_answers(store, checkpoint_id):
    keys = store.checkpoint_private(checkpoint_id)
    assert keys, "checkpoint must have private keys"
    return [q["answer_value"] for q in keys]


def _pass_checkpoint(client, store, skill_id="sn.counting", kind="checkpoint"):
    cid = _checkpoint_start(client, skill_id, kind)
    resp = client.post(
        f"/api/checkpoints/{cid}/submit",
        json={"answers": _checkpoint_answers(store, cid)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["passed"] is True, body
    return cid, body


def _insert_due_schedule_for(store, skill_id, due_date):
    """Inject a schedule row for a skill with no passing evidence (test fixture)."""
    conn = store._connect()
    try:
        conn.execute(
            "INSERT INTO review_schedules (skill_id, interval_index, due_date, last_evidence_utc, last_kind, seeded_at)"
            " VALUES (?, 0, ?, NULL, NULL, ?)",
            (skill_id, due_date, "2026-12-02T00:00:00Z"),
        )
        conn.commit()
    finally:
        conn.close()


def test_api_fresh_daily_plan(client):
    body = client.get("/api/daily-plan?minutes=60").json()
    assert body["capacity_minutes"] == 60
    assert body["date"] == "2026-12-02"
    assert body["learning_skill_id"] == "sn.counting"
    assert body["eligible_skills"] == ["sn.counting"]
    by_stage = {s["stage"]: s for s in body["stages"]}
    assert [s["stage"] for s in body["stages"]] == ["theory", "practice", "corrections", "exit"]
    assert by_stage["theory"]["minutes"] == 10
    assert by_stage["practice"]["minutes"] == 35
    assert by_stage["corrections"]["minutes"] == 10
    assert by_stage["exit"]["minutes"] == 5
    assert sum(s["minutes"] for s in body["stages"]) == 60
    assert body["used_minutes"] == 60
    # no reviews yet: the full practice block is available
    assert body["remaining_minutes"] == 35
    assert body["review_cap"] == 3
    assert body["reviews"] == []
    assert body["review_accepted"] == 0
    # buttons only where the backend supports them
    assert by_stage["theory"]["action"] == "lesson"
    assert by_stage["practice"]["action"] == "practice"
    assert by_stage["corrections"]["action"] is None
    assert by_stage["exit"]["action"] is None


def test_api_fresh_daily_plan_floor_edge(client):
    body = client.get("/api/daily-plan?minutes=15").json()
    assert body["capacity_minutes"] == 15
    assert sum(s["minutes"] for s in body["stages"]) == 15
    assert body["review_cap"] == 0
    assert body["reviews"] == []


def test_api_daily_plan_rejects_invalid_capacity(client):
    resp = client.get("/api/daily-plan?minutes=42")
    assert resp.status_code == 422
    resp = client.get("/api/daily-plan?minutes=0")
    assert resp.status_code == 422


def _make_schedule_due_today(store, skill_id, today):
    """Force a schedule due today (test fixture; mirrors the e2e helper)."""
    conn = store._connect()
    try:
        conn.execute(
            "UPDATE review_schedules SET due_date = ? WHERE skill_id = ?",
            (today, skill_id),
        )
        conn.commit()
    finally:
        conn.close()


def test_api_daily_plan_due_reviews_accepted(client, store, clock):
    # Master sn.counting: checkpoint + later confirmation -> mastered.
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    _pass_checkpoint(client, store, kind="confirmation")
    assert store.mastered("sn.counting") is True
    _make_schedule_due_today(store, "sn.counting", "2026-12-03")

    body = client.get("/api/daily-plan?minutes=60").json()
    review_ids = [r["skill_id"] for r in body["reviews"]]
    assert review_ids == ["sn.counting"]
    counting = body["reviews"][0]
    assert counting["deferred"] is False
    assert counting["mastered"] is True
    assert counting["reason"] is None
    assert counting["eligible"] is True
    assert counting["minutes"] == 10
    assert body["review_accepted"] == 1
    assert body["review_cap"] == 3
    assert body["remaining_minutes"] == 35 - 10
    assert body["used_minutes"] == 60
    assert sum(s["minutes"] for s in body["stages"]) == 60


def test_api_daily_plan_mastered_review_accepted_with_skill_still_eligible(client, store, clock):
    # Master sn.counting: equal_groups becomes eligible (prerequisite mastered)
    # but has no passing evidence -> no schedule. The plan must still budget
    # the mastered review inside the practice block.
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    _pass_checkpoint(client, store, kind="confirmation")
    _make_schedule_due_today(store, "sn.counting", "2026-12-03")
    body = client.get("/api/daily-plan?minutes=60").json()
    assert body["learning_skill_id"] == "sn.counting"
    assert body["eligible_skills"] == ["sn.counting", "sn.equal_groups"]
    review_ids = [r["skill_id"] for r in body["reviews"]]
    assert review_ids == ["sn.counting"]


def test_api_daily_plan_accepted_review_is_startable(client, store, clock):
    # The accepted review is actually startable through the existing review route.
    _pass_checkpoint(client, store)
    _make_schedule_due_today(store, "sn.counting", "2026-12-02")
    resp = client.post("/api/reviews/sn.counting")
    assert resp.status_code == 200, resp.text
    assert resp.json()["attempt_kind"] == "review"


def test_api_daily_plan_blocked_locked_review_not_offered(client, store):
    # Inject a due schedule for a skill that is locked (its prerequisite is not mastered).
    _insert_due_schedule_for(store, "sn.equal_groups", "2026-12-02")
    body = client.get("/api/daily-plan?minutes=60").json()
    locked = [r for r in body["reviews"] if r["skill_id"] == "sn.equal_groups"]
    assert len(locked) == 1
    assert locked[0]["deferred"] is True
    assert locked[0]["reason"] == "not_eligible"
    assert locked[0]["eligible"] is False
    assert locked[0]["lock_reason"] == "locked"
    # only the eligible skills are offered actions
    assert body["eligible_skills"] == ["sn.counting"]
    by_stage = {s["stage"]: s for s in body["stages"]}
    assert by_stage["theory"]["action"] == "lesson"


def test_api_daily_plan_does_not_leak_private_data(client, store, clock):
    _pass_checkpoint(client, store)
    body = client.get("/api/daily-plan?minutes=60").json()
    text = str(body)
    for leak in ("answer_value", "seed", "private", "parse"):
        assert leak not in text


def test_api_plan_endpoint_contract_unchanged(client):
    # Backward compatibility: /api/plan still returns its documented shape.
    body = client.get("/api/plan?minutes=60").json()
    assert "slots" in body and "deferred" in body and "learning_slots" in body
    assert body["capacity_minutes"] == 60
    assert body["learning_slots"] == []
