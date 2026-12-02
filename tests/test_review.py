"""TDD tests for the pure spaced-review policy + capacity-limited daily plan (F2d-1).

Deterministic by construction: every test passes an explicit UTC ``now`` and
injects no clock. The module is pure — it never touches the database.
"""
from datetime import datetime, timedelta, timezone

import pytest

from mathmentor.review import (
    CAPACITY_MINUTES,
    DEFAULT_CAPACITY_MINUTES,
    EVIDENCE_HINTED,
    EVIDENCE_INDEPENDENT_CORRECT,
    EVIDENCE_UNVERIFIED,
    EVIDENCE_WRONG,
    INTERVALS_DAYS,
    DailyPlan,
    PlanCandidate,
    ReviewSchedule,
    apply_evidence,
    format_utc,
    is_due,
    new_schedule,
    plan_daily,
    require_utc,
)

NOW = "2026-12-02T09:00:00Z"
NOW_DT = datetime(2026, 12, 2, 9, 0, 0, tzinfo=timezone.utc)


# --- constants / contract ────────────────────────────────────────────────────

def test_interval_ladder_is_five_increasing_days():
    assert INTERVALS_DAYS == (1, 3, 7, 14, 30)


def test_capacity_values_with_60_default():
    assert CAPACITY_MINUTES == (15, 30, 60, 90, 120)
    assert DEFAULT_CAPACITY_MINUTES == 60


# --- UTC-aware timestamp handling ────────────────────────────────────────────

def test_format_utc_canonical_z_suffix():
    assert format_utc(datetime(2026, 12, 2, 9, 0, 0, tzinfo=timezone.utc)) == "2026-12-02T09:00:00Z"


def test_require_utc_accepts_z_and_offset_and_normalizes():
    assert require_utc("2026-12-02T09:00:00Z") == NOW_DT
    assert require_utc("2026-12-02T11:00:00+02:00") == NOW_DT
    assert require_utc("2026-12-02T09:00:00+00:00") == NOW_DT


def test_require_utc_rejects_naive_string_and_datetime():
    with pytest.raises(ValueError, match="timezone-aware"):
        require_utc("2026-12-02T09:00:00")
    with pytest.raises(ValueError, match="timezone-aware"):
        require_utc(datetime(2026, 12, 2, 9, 0, 0))


def test_require_utc_rejects_garbage_and_wrong_type():
    with pytest.raises(ValueError):
        require_utc("not a date")
    with pytest.raises(ValueError):
        require_utc(123)


# --- new_schedule ────────────────────────────────────────────────────────────

def test_new_schedule_is_due_today_with_first_interval():
    s = new_schedule("sn.counting", NOW)
    assert s.skill_id == "sn.counting"
    assert s.interval_index == 0
    assert s.due_date == "2026-12-02"
    assert s.last_evidence_utc is None
    assert s.last_kind is None


def test_new_schedule_rejects_naive_now():
    with pytest.raises(ValueError):
        new_schedule("sn.counting", "2026-12-02T09:00:00")


def test_new_schedule_rejects_empty_skill_id():
    with pytest.raises(ValueError):
        new_schedule("   ", NOW)


# --- apply_evidence: intervals advance only on independent correct ──────────

def test_independent_correct_advances_one_interval_and_sets_due():
    s = new_schedule("sn.counting", NOW)
    s2 = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, NOW)
    assert s2.interval_index == 1
    assert s2.due_date == "2026-12-05"          # 3-day interval from 2026-12-02
    assert s2.last_kind == EVIDENCE_INDEPENDENT_CORRECT
    assert s2.last_evidence_utc == "2026-12-02T09:00:00Z"


def test_independent_correct_advances_through_the_ladder_and_saturates():
    s = new_schedule("sn.counting", NOW)
    for expected_index, days in enumerate((3, 7, 14, 30)):
        s = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, NOW)
        assert s.interval_index == expected_index + 1
        assert s.due_date == (NOW_DT.date() + timedelta(days=days)).isoformat()
    # Saturation: further independent evidence keeps index 4 and the 30-day due.
    s = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, NOW)
    assert s.interval_index == 4
    assert s.due_date == "2027-01-01"


def test_saturation_30_days_after_five_correct_reviews():
    s = new_schedule("sn.counting", NOW)
    for _ in range(5):
        s = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, NOW)
    assert s.interval_index == 4
    assert s.due_date == "2027-01-01"


def test_wrong_resets_to_first_interval_and_retries_tomorrow():
    s = new_schedule("sn.counting", NOW)
    s = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, NOW)   # -> index 1
    s = apply_evidence(s, EVIDENCE_WRONG, NOW)
    assert s.interval_index == 0
    assert s.due_date == "2026-12-03"


def test_wrong_from_fresh_schedule_retries_tomorrow():
    s = new_schedule("sn.counting", NOW)
    s = apply_evidence(s, EVIDENCE_WRONG, NOW)
    assert s.interval_index == 0
    assert s.due_date == "2026-12-03"


def test_hinted_preserves_interval_and_due_for_retry():
    s = new_schedule("sn.counting", NOW)
    s = apply_evidence(s, EVIDENCE_HINTED, NOW)
    assert s.interval_index == 0
    assert s.due_date == "2026-12-02"           # preserved: still due today
    assert s.last_kind == EVIDENCE_HINTED


def test_hinted_after_independent_correct_preserves_existing_due():
    s = new_schedule("sn.counting", NOW)
    s = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, NOW)
    s = apply_evidence(s, EVIDENCE_HINTED, NOW)
    assert s.interval_index == 1
    assert s.due_date == "2026-12-05"


def test_unverified_preserves_interval_and_due_for_retry():
    s = new_schedule("sn.counting", NOW)
    s = apply_evidence(s, EVIDENCE_UNVERIFIED, NOW)
    assert s.interval_index == 0
    assert s.due_date == "2026-12-02"
    assert s.last_kind == EVIDENCE_UNVERIFIED


def test_unverified_after_independent_correct_preserves_existing_due():
    s = new_schedule("sn.counting", NOW)
    s = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, NOW)
    s = apply_evidence(s, EVIDENCE_UNVERIFIED, NOW)
    assert s.interval_index == 1
    assert s.due_date == "2026-12-05"


def test_apply_evidence_rejects_unknown_kind():
    s = new_schedule("sn.counting", NOW)
    with pytest.raises(ValueError, match="unknown evidence kind"):
        apply_evidence(s, "bogus", NOW)


def test_apply_evidence_rejects_naive_now():
    s = new_schedule("sn.counting", NOW)
    with pytest.raises(ValueError):
        apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, "2026-12-02T09:00:00")


def test_apply_evidence_rejects_non_schedule():
    with pytest.raises(ValueError):
        apply_evidence("not a schedule", EVIDENCE_WRONG, NOW)


def test_independent_correct_uses_today_not_last_evidence_as_base():
    # Clock injection is only via `now`; due dates are computed from it.
    s = new_schedule("sn.counting", NOW)
    s = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, "2026-12-06T12:00:00Z")
    assert s.due_date == "2026-12-09"   # index 1 -> 3 days from the new now


# --- ReviewSchedule invariants ───────────────────────────────────────────────

def test_schedule_rejects_out_of_range_index():
    with pytest.raises(ValueError):
        ReviewSchedule(skill_id="sn.counting", interval_index=5, due_date="2026-12-03")


def test_schedule_rejects_bad_due_date():
    with pytest.raises(ValueError):
        ReviewSchedule(skill_id="sn.counting", interval_index=0, due_date="2026-13-40")
    with pytest.raises(ValueError):
        ReviewSchedule(skill_id="sn.counting", interval_index=0, due_date="12/02/2026")


def test_schedule_last_kind_validated():
    with pytest.raises(ValueError):
        ReviewSchedule(
            skill_id="sn.counting",
            interval_index=0,
            due_date="2026-12-02",
            last_evidence_utc="2026-12-02T09:00:00Z",
            last_kind="nonsense",
        )


def test_is_due():
    s = new_schedule("sn.counting", NOW)
    assert is_due(s, NOW) is True
    future = apply_evidence(s, EVIDENCE_INDEPENDENT_CORRECT, NOW)
    assert is_due(future, NOW) is False
    assert is_due(future, "2026-12-06T00:00:00Z") is True   # 3 days later


# --- daily plan ──────────────────────────────────────────────────────────────

def _candidate(skill_id, due, minutes=10, eligible=True, mastered=False):
    return PlanCandidate(
        skill_id=skill_id, due_date=due, minutes=minutes,
        eligible=eligible, mastered=mastered,
    )


def test_capacity_default_is_60_and_capacity_values_accepted():
    for cap in CAPACITY_MINUTES:
        plan = plan_daily([], NOW, cap)
        assert plan.capacity_minutes == cap
        assert plan.remaining_minutes == cap
        assert plan.used_minutes == 0
        assert plan.slots == ()
        assert plan.deferred == ()
        assert plan.learning_slots == ()
    assert plan_daily([], NOW).capacity_minutes == DEFAULT_CAPACITY_MINUTES


def test_invalid_capacity_rejected():
    with pytest.raises(ValueError):
        plan_daily([], NOW, 45)
    with pytest.raises(ValueError):
        plan_daily([], NOW, "60")


def test_due_only_stable_ordering_by_due_date_then_skill_id():
    candidates = [
        _candidate("sn.z", "2026-12-02", minutes=10),
        _candidate("sn.a", "2026-12-02", minutes=10),
        _candidate("sn.b", "2026-12-03", minutes=10),
        _candidate("sn.c", "2026-12-01", minutes=10),
    ]
    plan = plan_daily(candidates, NOW)
    # sn.b (due 2026-12-03) is not due today and is excluded.
    assert [s.skill_id for s in plan.slots] == ["sn.c", "sn.a", "sn.z"]


def test_stable_order_preserved_in_stable_sort():
    # Caller supplies in arbitrary order; plan sorts deterministically.
    candidates = [
        _candidate("sn.z", "2026-12-02", minutes=5),
        _candidate("sn.a", "2026-12-02", minutes=5),
        _candidate("sn.m", "2026-12-01", minutes=5),
    ]
    plan = plan_daily(candidates, NOW)
    assert [s.skill_id for s in plan.slots] == ["sn.m", "sn.a", "sn.z"]


def test_not_due_and_not_eligible_and_mastered_excluded():
    candidates = [
        _candidate("sn.due", "2026-12-01", minutes=10),
        _candidate("sn.future", "2026-12-03", minutes=10),
        _candidate("sn.ineligible", "2026-12-01", minutes=10, eligible=False),
        _candidate("sn.mastered", "2026-12-01", minutes=10, mastered=True),
    ]
    plan = plan_daily(candidates, NOW)
    assert [s.skill_id for s in plan.slots] == ["sn.due"]


def test_capacity_fills_in_stable_order_and_defers_overflow():
    candidates = [
        _candidate("sn.a", "2026-12-01", minutes=25),
        _candidate("sn.b", "2026-12-02", minutes=25),
        _candidate("sn.c", "2026-12-03", minutes=25),   # not due today
    ]
    plan = plan_daily(candidates, NOW, 30)
    assert [s.skill_id for s in plan.slots] == ["sn.a"]
    assert [s.skill_id for s in plan.deferred] == ["sn.b"]
    assert plan.used_minutes == 25
    assert plan.remaining_minutes == 5


def test_deferred_overflow_keeps_stable_order():
    candidates = [
        _candidate("sn.a", "2026-12-02", minutes=15),
        _candidate("sn.b", "2026-12-02", minutes=10),
        _candidate("sn.c", "2026-12-02", minutes=10),
    ]
    plan = plan_daily(candidates, NOW, 15)
    assert [s.skill_id for s in plan.slots] == ["sn.a"]
    assert [s.skill_id for s in plan.deferred] == ["sn.b", "sn.c"]
    assert plan.used_minutes == 15
    assert plan.remaining_minutes == 0


def test_exact_fit_leaves_no_deferred():
    candidates = [_candidate("sn.a", "2026-12-02", minutes=15)]
    plan = plan_daily(candidates, NOW, 15)
    assert [s.skill_id for s in plan.slots] == ["sn.a"]
    assert plan.deferred == ()
    assert plan.used_minutes == 15
    assert plan.remaining_minutes == 0


def test_smallest_capacity_15():
    candidates = [_candidate("sn.a", "2026-12-02", minutes=15)]
    plan = plan_daily(candidates, NOW, 15)
    assert [s.skill_id for s in plan.slots] == ["sn.a"]
    assert plan.remaining_minutes == 0


def test_largest_capacity_120():
    candidates = [_candidate("sn.a", "2026-12-02", minutes=120)]
    plan = plan_daily(candidates, NOW, 120)
    assert [s.skill_id for s in plan.slots] == ["sn.a"]


def test_over_capacity_slot_is_deferred_not_dropped():
    candidates = [_candidate("sn.a", "2026-12-02", minutes=120)]
    plan = plan_daily(candidates, NOW, 60)
    assert plan.slots == ()
    assert [s.skill_id for s in plan.deferred] == ["sn.a"]
    assert plan.used_minutes == 0
    assert plan.remaining_minutes == 60


def test_learning_slots_always_empty_even_with_leftover_capacity():
    candidates = [_candidate("sn.a", "2026-12-02", minutes=10)]
    plan = plan_daily(candidates, NOW, 120)
    assert plan.slots and plan.remaining_minutes == 110
    assert plan.learning_slots == ()   # due-only; never new-learning slots


def test_empty_candidates_empty_plan_with_full_budget_remaining():
    plan = plan_daily([], NOW)
    assert isinstance(plan, DailyPlan)
    assert plan.date == "2026-12-02"
    assert plan.slots == ()
    assert plan.deferred == ()
    assert plan.learning_slots == ()
    assert plan.used_minutes == 0
    assert plan.remaining_minutes == 60


def test_no_eligible_skill_means_no_learning_slots():
    # Eligible skills that are NOT due must not be promoted into the plan.
    candidates = [_candidate("sn.notdue", "2026-12-10", minutes=5)]
    plan = plan_daily(candidates, NOW)
    assert plan.slots == ()
    assert plan.deferred == ()
    assert plan.learning_slots == ()


def test_duplicate_skill_id_raises():
    candidates = [_candidate("sn.a", "2026-12-02", minutes=5),
                  _candidate("sn.a", "2026-12-03", minutes=5)]
    with pytest.raises(ValueError, match="duplicate"):
        plan_daily(candidates, NOW)


def test_non_plan_candidate_raises():
    with pytest.raises(ValueError):
        plan_daily([{"skill_id": "sn.a", "due_date": "2026-12-02", "minutes": 5}], NOW)


def test_candidates_must_be_list_or_tuple():
    with pytest.raises(ValueError):
        plan_daily("nope", NOW)


def test_plan_candidate_validation():
    with pytest.raises(ValueError):
        _candidate("sn.a", "2026-13-01", minutes=5)   # bad calendar date
    with pytest.raises(ValueError):
        PlanCandidate(skill_id="sn.a", due_date="2026-12-02", minutes=0)
    with pytest.raises(ValueError):
        PlanCandidate(skill_id="sn.a", due_date="2026-12-02", minutes=10, eligible="yes")
    with pytest.raises(ValueError):
        PlanCandidate(skill_id="  ", due_date="2026-12-02", minutes=10)


def test_plan_date_is_today_utc():
    plan = plan_daily([], NOW)
    assert plan.date == "2026-12-02"


def test_plan_is_deterministic_across_calls():
    candidates = [
        _candidate("sn.b", "2026-12-02", minutes=10),
        _candidate("sn.a", "2026-12-01", minutes=10),
    ]
    p1 = plan_daily(candidates, NOW)
    p2 = plan_daily(candidates, NOW)
    assert p1 == p2
