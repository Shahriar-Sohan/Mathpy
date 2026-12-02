"""Pure, deterministic spaced-review policy and capacity-limited daily plan.

Scope (F2d-1): the *policy* only. Nothing here touches the database, the
clock, the filesystem or the network — every ``now`` is passed in explicitly
and the caller stores whatever schedule it wants. This is the contract the
FastAPI/SQLite follow-up (F2d) maps onto persistence.

Concepts
--------
A skill's schedule is a :class:`ReviewSchedule`:

* ``interval_index`` selects the applicable interval from ``INTERVALS_DAYS``
  (1, 3, 7, 14, 30 days). ``0`` is the first interval.
* ``due_date`` is the UTC ``YYYY-MM-DD`` date on which the skill is next due.
* ``last_evidence_utc`` / ``last_kind`` record the most recent evidence.

Evidence kinds (carried by the caller from persisted attempts):

* ``independent_correct`` — verified-correct *unaided*: grading parsed the
  answer AND it was correct AND no hint was revealed during the attempt.
  Advances the interval by one (saturating at the last interval).
* ``hinted`` — verified-correct but the learner received a hint during the
  attempt. Cannot advance; the due date is preserved for retry.
* ``wrong`` — parsed but incorrect. Resets to the first interval.
* ``unverified`` — unparseable/ungraded answer. Cannot advance; the due date
  is preserved for retry.

Interval semantics:

* ``independent_correct``: ``interval_index = min(i + 1, 4)``;
  ``due_date = today + INTERVALS_DAYS[new index]``.
* ``wrong``: ``interval_index = 0``; ``due_date = today + 1``.
* ``hinted`` / ``unverified``: ``interval_index`` and ``due_date`` are
  preserved unchanged (the skill stays due for retry exactly as it was).

The daily plan is **due-only**: it includes only eligible skills whose
``due_date <= today`` (UTC), in stable ``(due_date, skill_id)`` order,
filled greedily in that order until the capacity budget is exhausted. Due
skills that do not fit are reported as ``deferred`` (stable order kept). The
plan never allocates unlocked-learning slots — there is no learning tier in
this increment. Learning slots, if added later, must be allocated only when
an eligible skill exists and must never fabricate a slot for a skill with no
eligible review.

Capacity values are exactly 15/30/60/90/120 minutes; 60 is the default.

Mastered skills: by default ``plan_daily`` excludes mastered candidates (the
"first learning" reading of the daily plan). The review-workflow caller opts
into ``include_mastered=True``: mastered skills stay scheduled and are
included in the budgeted plan as due reviews (mastery is never revoked by a
review — it remains derived from persisted checkpoint evidence).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence, Union

INTERVALS_DAYS = (1, 3, 7, 14, 30)

CAPACITY_MINUTES = (15, 30, 60, 90, 120)
DEFAULT_CAPACITY_MINUTES = 60

MAX_INTERVAL_INDEX = len(INTERVALS_DAYS) - 1

EVIDENCE_INDEPENDENT_CORRECT = "independent_correct"
EVIDENCE_HINTED = "hinted"
EVIDENCE_WRONG = "wrong"
EVIDENCE_UNVERIFIED = "unverified"
EVIDENCE_KINDS = (
    EVIDENCE_INDEPENDENT_CORRECT,
    EVIDENCE_HINTED,
    EVIDENCE_WRONG,
    EVIDENCE_UNVERIFIED,
)

_STRICT_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --- UTC-aware parsing/formatting helpers -----------------------------------

def require_utc(value: Union[str, datetime], *, what: str = "now") -> datetime:
    """Parse a UTC-aware timestamp. Naive values are rejected (ValueError)."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{what} must be a non-empty ISO-8601 timestamp")
        if text[-1] in ("Z", "z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"{what} is not a valid ISO-8601 timestamp: {value!r}") from exc
    else:
        raise ValueError(f"{what} must be a string or datetime, got {type(value).__name__}")
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(f"{what} must be timezone-aware (UTC); naive timestamps are not accepted")
    return dt.astimezone(timezone.utc)


def format_utc(dt: datetime) -> str:
    """Canonical UTC timestamp: 'YYYY-MM-DDTHH:MM:SSZ'."""
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _today_date(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).date().isoformat()


def _parse_date(text: str, *, what: str) -> str:
    if not isinstance(text, str) or not _STRICT_DATE.match(text):
        raise ValueError(f"{what} must be a strict YYYY-MM-DD UTC date, got {text!r}")
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"{what} is not a real calendar date: {text!r}") from exc
    return text


def _require_skill_id(skill_id: str, *, what: str = "skill_id") -> str:
    if not isinstance(skill_id, str) or not skill_id.strip():
        raise ValueError(f"{what} must be a non-empty string")
    return skill_id


# --- review schedule ----------------------------------------------------------

@dataclass(frozen=True)
class ReviewSchedule:
    """A skill's spaced-review state (pure value object)."""

    skill_id: str
    interval_index: int
    due_date: str                    # UTC 'YYYY-MM-DD'
    last_evidence_utc: Optional[str] = None
    last_kind: Optional[str] = None

    def __post_init__(self):
        _require_skill_id(self.skill_id)
        if not isinstance(self.interval_index, int) or isinstance(self.interval_index, bool):
            raise ValueError("interval_index must be an integer")
        if not 0 <= self.interval_index <= MAX_INTERVAL_INDEX:
            raise ValueError(
                f"interval_index out of range: {self.interval_index!r} "
                f"(expected 0..{MAX_INTERVAL_INDEX})"
            )
        _parse_date(self.due_date, what="due_date")
        if self.last_evidence_utc is not None:
            require_utc(self.last_evidence_utc, what="last_evidence_utc")
        if self.last_kind is not None and self.last_kind not in EVIDENCE_KINDS:
            raise ValueError(f"unknown last_kind: {self.last_kind!r}")


def new_schedule(skill_id: str, now: Union[str, datetime]) -> ReviewSchedule:
    """A fresh schedule for ``skill_id``: due today (UTC), first interval."""
    _require_skill_id(skill_id)
    dt = require_utc(now, what="now")
    return ReviewSchedule(
        skill_id=skill_id,
        interval_index=0,
        due_date=_today_date(dt),
        last_evidence_utc=None,
        last_kind=None,
    )


def apply_evidence(
    schedule: ReviewSchedule,
    kind: str,
    now: Union[str, datetime],
) -> ReviewSchedule:
    """Fold one evidence event into ``schedule``. Pure; never persists.

    Never advances on ``hinted``/``unverified`` and never resets the due date on
    those outcomes — the existing due date is preserved so the skill stays
    due for retry.
    """
    if not isinstance(schedule, ReviewSchedule):
        raise ValueError("schedule must be a ReviewSchedule")
    dt = require_utc(now, what="now")
    today = _today_date(dt)

    if kind == EVIDENCE_INDEPENDENT_CORRECT:
        new_index = min(schedule.interval_index + 1, MAX_INTERVAL_INDEX)
        new_due = (dt.date() + timedelta(days=INTERVALS_DAYS[new_index])).isoformat()
    elif kind == EVIDENCE_WRONG:
        new_index = 0
        new_due = (dt.date() + timedelta(days=INTERVALS_DAYS[0])).isoformat()
    elif kind in (EVIDENCE_HINTED, EVIDENCE_UNVERIFIED):
        new_index = schedule.interval_index
        new_due = schedule.due_date  # preserve due for retry
    else:
        raise ValueError(f"unknown evidence kind {kind!r}; expected one of {EVIDENCE_KINDS}")

    return replace(
        schedule,
        interval_index=new_index,
        due_date=new_due,
        last_evidence_utc=format_utc(dt),
        last_kind=kind,
    )


def is_due(schedule: ReviewSchedule, today: Union[str, datetime]) -> bool:
    """True iff ``schedule.due_date <= today`` (UTC date comparison)."""
    dt = require_utc(today, what="today")
    return schedule.due_date <= _today_date(dt)


# --- capacity-limited daily plan ----------------------------------------------

def _validate_capacity(capacity: int) -> int:
    if not isinstance(capacity, int) or isinstance(capacity, bool):
        raise ValueError(f"capacity_minutes must be an integer, got {capacity!r}")
    if capacity not in CAPACITY_MINUTES:
        raise ValueError(
            f"capacity_minutes must be one of {CAPACITY_MINUTES}, got {capacity!r}"
        )
    return capacity


@dataclass(frozen=True)
class PlanCandidate:
    """One skill a caller may propose for the daily plan."""

    skill_id: str
    due_date: str                   # UTC 'YYYY-MM-DD'
    minutes: int
    eligible: bool = True           # unlocked + playable + not mastered
    mastered: bool = False

    def __post_init__(self):
        _require_skill_id(self.skill_id)
        _parse_date(self.due_date, what="due_date")
        if not isinstance(self.minutes, int) or isinstance(self.minutes, bool):
            raise ValueError(f"minutes must be an integer, got {self.minutes!r}")
        if self.minutes <= 0:
            raise ValueError(f"minutes must be positive, got {self.minutes!r}")
        if not isinstance(self.eligible, bool):
            raise ValueError("eligible must be a bool")
        if not isinstance(self.mastered, bool):
            raise ValueError("mastered must be a bool")


@dataclass(frozen=True)
class PlanSlot:
    skill_id: str
    due_date: str
    minutes: int


@dataclass(frozen=True)
class DailyPlan:
    """A pure, capacity-limited, due-only daily plan.

    Attributes:
      ``date`` — the UTC date the plan is for.
      ``capacity_minutes`` — the budget used (one of ``CAPACITY_MINUTES``).
      ``slots`` — due, eligible, stable-ordered (``due_date, skill_id``) slots
        that fit within the budget. Never includes learning slots.
      ``deferred`` — due eligible slots that did not fit within the budget,
        in the same stable order (not dropped, not silently re-ordered).
      ``learning_slots`` — always ``()`` in this increment. Learning slots
        are never allocated here (see module docstring).
      ``used_minutes`` / ``remaining_minutes`` — derived from ``slots``.
    """

    date: str
    capacity_minutes: int
    slots: tuple[PlanSlot, ...]
    deferred: tuple[PlanSlot, ...]
    learning_slots: tuple[str, ...]
    used_minutes: int
    remaining_minutes: int


def _slot(candidate: PlanCandidate) -> PlanSlot:
    return PlanSlot(skill_id=candidate.skill_id, due_date=candidate.due_date, minutes=candidate.minutes)


def plan_daily(
    candidates: Sequence[PlanCandidate],
    now: Union[str, datetime],
    capacity_minutes: int = DEFAULT_CAPACITY_MINUTES,
    *,
    include_mastered: bool = False,
) -> DailyPlan:
    """Build a capacity-limited, due-only daily plan. Pure; never persists.

    Eligibility is the caller's claim (``PlanCandidate.eligible`` — unlocked,
    playable). Candidates with ``eligible=False`` are excluded. Candidates
    with ``mastered=True`` are excluded unless ``include_mastered=True`` (the
    review-workflow option: mastered skills stay due for scheduled review
    without revoking mastery). ``due_date > today`` are excluded.
    Ordering is stable: by ``(due_date, skill_id)``. Slots are filled in that
    order until the budget is exhausted; the remainder goes to ``deferred``.
    """
    dt = require_utc(now, what="now")
    capacity = _validate_capacity(capacity_minutes)
    today = _today_date(dt)

    if not isinstance(candidates, (list, tuple)):
        raise ValueError("candidates must be a list/tuple of PlanCandidate")

    seen = set()
    due = []
    for c in candidates:
        if not isinstance(c, PlanCandidate):
            raise ValueError(f"candidates must be PlanCandidate instances, got {type(c).__name__}")
        if c.skill_id in seen:
            raise ValueError(f"duplicate skill_id in candidates: {c.skill_id!r}")
        seen.add(c.skill_id)
        if not c.eligible:
            continue
        if c.mastered and not include_mastered:
            continue
        if c.due_date > today:
            continue
        due.append(c)

    due.sort(key=lambda c: (c.due_date, c.skill_id))

    slots: list[PlanSlot] = []
    deferred: list[PlanSlot] = []
    remaining = capacity
    for c in due:
        if c.minutes <= remaining:
            slots.append(_slot(c))
            remaining -= c.minutes
        else:
            deferred.append(_slot(c))

    return DailyPlan(
        date=today,
        capacity_minutes=capacity,
        slots=tuple(slots),
        deferred=tuple(deferred),
        learning_slots=(),
        used_minutes=sum(s.minutes for s in slots),
        remaining_minutes=remaining,
    )


__all__ = [
    "INTERVALS_DAYS",
    "CAPACITY_MINUTES",
    "DEFAULT_CAPACITY_MINUTES",
    "MAX_INTERVAL_INDEX",
    "EVIDENCE_INDEPENDENT_CORRECT",
    "EVIDENCE_HINTED",
    "EVIDENCE_WRONG",
    "EVIDENCE_UNVERIFIED",
    "EVIDENCE_KINDS",
    "ReviewSchedule",
    "PlanCandidate",
    "PlanSlot",
    "DailyPlan",
    "new_schedule",
    "apply_evidence",
    "is_due",
    "plan_daily",
    "require_utc",
    "format_utc",
]
