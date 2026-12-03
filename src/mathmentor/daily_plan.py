"""Time-budgeted beginner daily learning plan (pure, deterministic).

Scope: the *policy* only. Nothing here touches the database, the clock, the
filesystem or the network — ``now`` is passed in explicitly and the caller
stores whatever it wants. The plan is computed from the caller's claim about
what is playable and due.

Shape of the plan (fresh 60-minute learner):

* Visual / theory ...... 10 min — read the lesson and the worked example.
* Worked / guided / independent practice  35 min — the practice block.
* Corrections .......... 10 min — revisit mistakes and misses.
* Wrap up ............. 5 min — close the session.

The four stages share the budget by the fixed ``10:35:10:5`` weight split
prorated to the selected capacity (15/30/60/90/120), allocated as integers with
the sum exactly equal to the budget (largest-remainder; ties break in stage
order). The budget is always consumed exactly: ``used_minutes ==
capacity_minutes`` and ``remaining_minutes`` reports the unallocated practice
minutes (the practice block minus accepted review slots).

Due reviews are budgeted inside the practice block, not on top of the hour:
the practice block is the only stage that absorbs due reviews, so the exit
stage (wrap up) is never pushed out past the hour. Review slots are 10 minutes
each; the practice block fits ``practice_minutes // 10`` reviews. Accepted
reviews are stable-ordered by ``(due_date, skill_id)``; excess due reviews are
kept in the plan as deferred (never silently dropped) with reason
``over_budget``. Only playable, eligible, due skills are considered — nothing
is fabricated. Locked/pending due reviews are surfaced as blocked (never
offered an action); mastery is never revoked by a review.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence, Union

from .review import require_utc

#: Fixed weights of the fresh 60-minute plan (the anchor allocation).
FRESH_STAGE_MINUTES = {"theory": 10, "practice": 35, "corrections": 10, "exit": 5}

#: Stage order — stable, fixed, never re-ordered by the planner.
STAGE_ORDER = ("theory", "practice", "corrections", "exit")

STAGE_LABELS = {
    "theory": "Visual / theory",
    "practice": "Worked / guided / independent practice",
    "corrections": "Corrections",
    "exit": "Wrap up",
}

#: Allowed budgets (minutes). 60 is the default.
DAILY_PLAN_CAPACITY_MINUTES = (15, 30, 60, 90, 120)
DEFAULT_DAILY_PLAN_CAPACITY_MINUTES = 60

#: Fixed per-review slot (minutes). The practice block absorbs these.
REVIEW_SLOT_MINUTES = 10

_STRICT_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date(text: str, *, what: str) -> str:
    if not isinstance(text, str) or not _STRICT_DATE.match(text):
        raise ValueError(f"{what} must be a strict YYYY-MM-DD UTC date, got {text!r}")
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"{what} is not a real calendar date: {text!r}") from exc
    return text


def _today_date(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).date().isoformat()


def _validate_capacity(capacity: int) -> int:
    if not isinstance(capacity, int) or isinstance(capacity, bool):
        raise ValueError(f"capacity_minutes must be an integer, got {capacity!r}")
    if capacity not in DAILY_PLAN_CAPACITY_MINUTES:
        raise ValueError(
            f"capacity_minutes must be one of {DAILY_PLAN_CAPACITY_MINUTES}, got {capacity!r}"
        )
    return capacity


def _validate_skill_ids(skills, *, what: str) -> list[str]:
    if not isinstance(skills, (list, tuple)):
        raise ValueError(f"{what} must be a list/tuple of skill ids")
    out = []
    seen = set()
    for sid in skills:
        if not isinstance(sid, str) or not sid.strip():
            raise ValueError(f"{what} must contain non-empty skill ids, got {sid!r}")
        if sid in seen:
            raise ValueError(f"duplicate skill_id in {what}: {sid!r}")
        seen.add(sid)
        out.append(sid)
    return out


def allocate_stages(capacity_minutes: int) -> dict:
    """Split a budget across the four stages into exact integer minutes.

    Fixed weights are the fresh 60-minute plan (10:35:10:5). Every capacity is
    allocated with the largest-remainder method (ties break in stage order),
    so the sum always equals the budget exactly. 60 -> (10, 35, 10, 5);
    15 -> (3, 9, 2, 1); 30 -> (5, 18, 5, 2); 90 -> (15, 53, 15, 7);
    120 -> (20, 70, 20, 10).
    """
    capacity = _validate_capacity(capacity_minutes)
    total_weight = sum(FRESH_STAGE_MINUTES.values())
    exact = {s: capacity * w / total_weight for s, w in FRESH_STAGE_MINUTES.items()}
    floors = {s: int(exact[s]) for s in STAGE_ORDER}
    deficit = capacity - sum(floors.values())
    if deficit > 0:
        order = sorted(
            STAGE_ORDER,
            key=lambda s: (-(exact[s] - floors[s]), STAGE_ORDER.index(s)),
        )
        for s in order[:deficit]:
            floors[s] += 1
    return floors


@dataclass(frozen=True)
class StageItem:
    """One of the four time-budgeted stages of the daily plan."""

    stage: str                     # 'theory' | 'practice' | 'corrections' | 'exit'
    label: str                     # human label
    skill_id: Optional[str]        # skill this stage serves (None when nothing is eligible)
    minutes: int
    action: Optional[str]          # 'lesson' | 'practice' | None
    note: str


@dataclass(frozen=True)
class ReviewItem:
    """One due review considered for the plan (accepted, deferred or blocked)."""

    skill_id: str
    due_date: str                  # UTC 'YYYY-MM-DD'
    minutes: int                   # the fixed review slot (10), whether or not accepted
    mastered: bool
    eligible: bool                 # playable + unlocked
    lock_reason: Optional[str]
    deferred: bool                 # True when excluded (over budget or not eligible)
    reason: Optional[str]          # 'over_budget' | 'not_eligible' | None


@dataclass(frozen=True)
class DueReviewCandidate:
    """One due review proposed by the caller."""

    skill_id: str
    due_date: str                  # UTC 'YYYY-MM-DD'
    eligible: bool = True
    mastered: bool = False
    lock_reason: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.skill_id, str) or not self.skill_id.strip():
            raise ValueError("skill_id must be a non-empty string")
        _parse_date(self.due_date, what="due_date")
        if not isinstance(self.eligible, bool):
            raise ValueError("eligible must be a bool")
        if not isinstance(self.mastered, bool):
            raise ValueError("mastered must be a bool")
        if self.lock_reason is not None and not isinstance(self.lock_reason, str):
            raise ValueError("lock_reason must be a string or None")


@dataclass(frozen=True)
class DailyPlan:
    """A time-budgeted, deterministic beginner daily plan.

    ``stages`` always lists the four stages (theory, practice, corrections,
    exit) in fixed order with integer minutes summing exactly to
    ``capacity_minutes``. ``reviews`` carries every due review the caller
    proposed, stably ordered by ``(due_date, skill_id)``: accepted reviews
    (``deferred=False``) are shown with an action; over-budget reviews carry
    ``deferred=True`` and reason ``over_budget``; locked/pending reviews carry
    ``deferred=True`` and reason ``not_eligible`` and are never offered an action.
    """

    date: str
    capacity_minutes: int
    stages: tuple[StageItem, ...]
    reviews: tuple[ReviewItem, ...]
    eligible_skills: tuple[str, ...]
    learning_skill_id: Optional[str]
    review_cap: int
    review_accepted: int
    review_deferred_over_budget: int
    review_blocked: int
    used_minutes: int
    remaining_minutes: int


def _build_stages(
    stage_minutes: dict,
    learning_skill_id: Optional[str],
    no_skill: bool,
) -> tuple[StageItem, ...]:
    if no_skill:
        theory_note = "Nothing is eligible — no skill to learn."
        practice_note = "Nothing is eligible — no skill to practice."
        corrections_note = "Nothing is eligible — nothing to correct yet."
        exit_note = "No eligible skill — nothing to close out."
    else:
        theory_note = "Read the lesson and the worked example — visual first."
        practice_note = "Worked, then guided, then independent practice."
        corrections_note = "Revisit mistakes and misses from practice."
        exit_note = "Close the session — reflect on what changed."
    theory_action = "lesson" if learning_skill_id else None
    practice_action = "practice" if learning_skill_id else None
    return (
        StageItem(
            stage="theory",
            label=STAGE_LABELS["theory"],
            skill_id=learning_skill_id,
            minutes=stage_minutes["theory"],
            action=theory_action,
            note=theory_note,
        ),
        StageItem(
            stage="practice",
            label=STAGE_LABELS["practice"],
            skill_id=learning_skill_id,
            minutes=stage_minutes["practice"],
            action=practice_action,
            note=practice_note,
        ),
        StageItem(
            stage="corrections",
            label=STAGE_LABELS["corrections"],
            skill_id=learning_skill_id,
            minutes=stage_minutes["corrections"],
            action=None,
            note=corrections_note,
        ),
        StageItem(
            stage="exit",
            label=STAGE_LABELS["exit"],
            skill_id=None,
            minutes=stage_minutes["exit"],
            action=None,
            note=exit_note,
        ),
    )


def build_daily_plan(
    now: Union[str, datetime],
    capacity_minutes: int = DEFAULT_DAILY_PLAN_CAPACITY_MINUTES,
    *,
    eligible_skills: Sequence[str] = (),
    due_reviews: Sequence[DueReviewCandidate] = (),
    include_mastered: bool = True,
) -> DailyPlan:
    """Build a deterministic time-budgeted daily plan. Pure; never persists.

    ``eligible_skills`` lists playable, unlocked skills in stable display
    order (e.g. graph order). ``due_reviews`` lists the caller's proposed due
    reviews; only due and eligible entries are kept (mastered entries included
    unless ``include_mastered=False``). The plan never includes anything the
    caller did not propose — no fake due data, no invented skills.

    The four stages always sum exactly to ``capacity_minutes``. Due reviews
    are budgeted inside the practice block (the only stage that absorbs them),
    so the exit stage is never pushed out past the hour. Accepted reviews are
    stable-ordered; the rest are kept in the plan as deferred/blocked.
    """
    dt = require_utc(now, what="now")
    capacity = _validate_capacity(capacity_minutes)
    today = _today_date(dt)

    skills = _validate_skill_ids(eligible_skills, what="eligible_skills")

    if not isinstance(due_reviews, (list, tuple)):
        raise ValueError("due_reviews must be a list/tuple of DueReviewCandidate")
    candidates = []
    seen = set()
    for r in due_reviews:
        if not isinstance(r, DueReviewCandidate):
            raise ValueError(
                f"due_reviews must be DueReviewCandidate instances, got {type(r).__name__}"
            )
        if r.skill_id in seen:
            raise ValueError(f"duplicate skill_id in due_reviews: {r.skill_id!r}")
        seen.add(r.skill_id)
        candidates.append(r)

    stage_minutes = allocate_stages(capacity)
    practice_minutes = stage_minutes["practice"]

    # Only due, eligible, proposed skills (stable order by due_date, skill_id).
    due = []
    for r in candidates:
        if not r.eligible:
            continue
        if r.mastered and not include_mastered:
            continue
        if r.due_date > today:
            continue
        due.append(r)
    due.sort(key=lambda r: (r.due_date, r.skill_id))

    # Blocked reviews: proposed, due, but not eligible — surfaced, never offered.
    blocked = []
    for r in candidates:
        if r.eligible:
            continue
        if r.mastered and not include_mastered:
            continue
        if r.due_date > today:
            continue
        blocked.append(r)
    # Blocked stay in stable order, unchanged.

    review_cap = practice_minutes // REVIEW_SLOT_MINUTES
    reviews = []
    for i, r in enumerate(due):
        accepted = i < review_cap
        reviews.append(ReviewItem(
            skill_id=r.skill_id,
            due_date=r.due_date,
            minutes=REVIEW_SLOT_MINUTES,
            mastered=r.mastered,
            eligible=True,
            lock_reason=r.lock_reason,
            deferred=not accepted,
            reason=None if accepted else "over_budget",
        ))
    for r in blocked:
        reviews.append(ReviewItem(
            skill_id=r.skill_id,
            due_date=r.due_date,
            minutes=REVIEW_SLOT_MINUTES,
            mastered=r.mastered,
            eligible=False,
            lock_reason=r.lock_reason,
            deferred=True,
            reason="not_eligible",
        ))
    reviews.sort(key=lambda r: (r.due_date, r.skill_id))

    learning_skill = skills[0] if skills else None
    stages = _build_stages(stage_minutes, learning_skill, no_skill=learning_skill is None)

    accepted = sum(1 for r in reviews if not r.deferred)
    over_budget = sum(1 for r in reviews if r.deferred and r.reason == "over_budget")
    blocked_n = sum(1 for r in reviews if r.deferred and r.reason == "not_eligible")
    free_practice = practice_minutes - accepted * REVIEW_SLOT_MINUTES

    return DailyPlan(
        date=today,
        capacity_minutes=capacity,
        stages=stages,
        reviews=tuple(reviews),
        eligible_skills=tuple(skills),
        learning_skill_id=learning_skill,
        review_cap=review_cap,
        review_accepted=accepted,
        review_deferred_over_budget=over_budget,
        review_blocked=blocked_n,
        used_minutes=sum(s.minutes for s in stages),
        remaining_minutes=free_practice,
    )


__all__ = [
    "FRESH_STAGE_MINUTES",
    "STAGE_ORDER",
    "STAGE_LABELS",
    "DAILY_PLAN_CAPACITY_MINUTES",
    "DEFAULT_DAILY_PLAN_CAPACITY_MINUTES",
    "REVIEW_SLOT_MINUTES",
    "StageItem",
    "ReviewItem",
    "DueReviewCandidate",
    "DailyPlan",
    "allocate_stages",
    "build_daily_plan",
]
