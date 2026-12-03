"""Durable, timed study sessions (DAILY-02A).

Pure policy: nothing here touches the database, the filesystem or the
network — every ``now`` is passed in explicitly and every clock is the
caller's. The Store layer owns persistence; the API layer owns the public
payload shapes.

Shape of a session:

* one immutable plan snapshot — the date, the budget, the four stages
  (theory / practice / corrections / exit) with their integer minutes and the
  learning skill the session serves;
* one mutable state machine — current stage, monotonic revision, pause state,
  last activity timestamp, accrued active seconds;
* at most one open (``in_progress``) session. ``start`` is idempotent: an
  existing open session is returned unchanged — a second session is never
  created.

Stage machine: ``theory -> practice -> corrections -> exit`` (fixed, from the
daily plan). Advancing from ``exit`` is refused. The exit stage is the only
stage that requires a fresh, server-issued, one-time graded exit question —
it is issued when the session enters the exit stage and is never re-issued
(or re-used) by another session.

Idle accounting policy (bounded): each elapsed window between session events
accrues at most :data:`IDLE_CAP_SECONDS` toward the session's actual active
time. Windows in which the clock moved backwards accrue nothing, and the
clock is never moved backwards — accrued time is monotonic non-decreasing.
Accrued time is strictly separate from the plan budget; it is never merged
into minutes, never used to derive mastery or XP, and never re-orders stages.

Eligibility: the exit stage is gated on the session's learning skill being
live — playable, unlocked, and carrying an exercise spec. Advancing into
exit re-checks eligibility at the server clock; mere navigation never unlocks
or grants anything.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from .daily_plan import STAGE_ORDER
from .review import format_utc, require_utc

#: Bounded idle policy: at most this many seconds of one elapsed window
#: accrues toward actual active time. The learner's real activity is not
#: tracked sub-second; an idle window beyond the cap is treated as idle, not
#: as active work.
IDLE_CAP_SECONDS = 300

SESSION_STATUS_IN_PROGRESS = "in_progress"
SESSION_STATUS_COMPLETED = "completed"
SESSION_STATUSES = (SESSION_STATUS_IN_PROGRESS, SESSION_STATUS_COMPLETED)

EXIT_STATUS_PENDING = "pending"
EXIT_STATUS_SUBMITTED = "submitted"

#: Terminal stage — advancing past it is refused.
FINAL_STAGE = STAGE_ORDER[-1]  # "exit"


class SessionError(Exception):
    """Base for session-level failures."""


class SessionNotFoundError(SessionError):
    """No session matches the request."""


class StaleRevisionError(SessionError):
    """The caller's expected revision does not match the persisted state."""


class SessionStageError(SessionError):
    """A stage transition is refused (terminal stage, unknown stage, ...)."""


class SessionPausedError(SessionError):
    """The session is paused; the operation is refused (pause must be resumed first)."""


class NoEligibleSkillError(SessionError):
    """The session's learning skill is no longer eligible — cannot reach exit."""


class SessionCompletedError(SessionError):
    """The session is already completed — mutations are refused."""


def stage_index(stage: str) -> int:
    """The index of a known stage name (raises ValueError otherwise)."""
    try:
        return STAGE_ORDER.index(stage)
    except ValueError as exc:
        raise ValueError(f"unknown session stage {stage!r}") from exc


def next_stage(current_stage: str) -> Optional[str]:
    """The next stage after ``current_stage``, or None at the terminal stage."""
    idx = stage_index(current_stage)
    if idx >= len(STAGE_ORDER) - 1:
        return None
    return STAGE_ORDER[idx + 1]


def accrual(
    last_event_at: str,
    now: Any,
    *,
    idle_cap: int = IDLE_CAP_SECONDS,
) -> tuple[int, str]:
    """Accrued seconds and the (never-decreasing) last event timestamp.

    Returns ``(seconds, new_last_event_at)``. When the clock moves backwards
    the timestamp is left unchanged — accrued time is monotonic non-decreasing
    and the clock is never moved backwards.
    """
    if not isinstance(idle_cap, int) or isinstance(idle_cap, bool) or idle_cap < 0:
        raise ValueError(f"idle_cap must be a non-negative integer, got {idle_cap!r}")
    last = require_utc(last_event_at, what="last_event_at")
    current = require_utc(now, what="now")
    if current < last:
        return 0, format_utc(last)
    elapsed = (current - last).total_seconds()
    accrued = int(min(elapsed, idle_cap))
    return accrued, format_utc(current)


def build_snapshot(plan: Any) -> dict:
    """Immutable plan snapshot from a built daily plan (pure value).

    The snapshot is stored as JSON and never re-derived from live state —
    the budget, stages, date and learning skill are frozen at start.
    """
    if plan is None:
        raise ValueError("plan is required")
    stages = []
    for stage in plan.stages:
        stages.append({
            "stage": stage.stage,
            "label": stage.label,
            "skill_id": stage.skill_id,
            "minutes": int(stage.minutes),
            "action": stage.action,
            "note": stage.note,
        })
    if len(stages) != len(STAGE_ORDER):
        raise ValueError(f"plan must carry {len(STAGE_ORDER)} stages")
    if [s["stage"] for s in stages] != list(STAGE_ORDER):
        raise ValueError("plan stages must be in fixed order")
    return {
        "date": plan.date,
        "capacity_minutes": int(plan.capacity_minutes),
        "learning_skill_id": plan.learning_skill_id,
        "eligible_skills": list(plan.eligible_skills),
        "stages": stages,
    }


def snapshot_json(snapshot: dict) -> str:
    """Serialize the immutable snapshot (stable formatting)."""
    return json.dumps(snapshot, sort_keys=False, separators=(",", ":"))


def parse_snapshot(text: str) -> dict:
    """Load a persisted snapshot; raises ValueError on malformed data."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("plan snapshot must be a non-empty string")
    try:
        snap = json.loads(text)
    except ValueError as exc:
        raise ValueError("plan snapshot is not valid JSON") from exc
    if not isinstance(snap, dict):
        raise ValueError("plan snapshot must be a JSON object")
    stages = snap.get("stages")
    if not isinstance(stages, list) or [s.get("stage") for s in stages] != list(STAGE_ORDER):
        raise ValueError("plan snapshot stages must be in fixed order")
    for stage in stages:
        if not isinstance(stage.get("minutes"), int) or stage.get("minutes") < 0:
            raise ValueError("plan snapshot stage minutes must be a non-negative integer")
    if not isinstance(snap.get("capacity_minutes"), int):
        raise ValueError("plan snapshot capacity_minutes must be an integer")
    return snap


def stages_view(snapshot: dict) -> list:
    """The immutable stage list as plain dicts (never re-derived)."""
    return [dict(s) for s in snapshot["stages"]]


def current_stage_view(snapshot: dict, current_stage: str) -> dict:
    """The stage the session is currently in (presentation-ready fields)."""
    for stage in snapshot["stages"]:
        if stage["stage"] == current_stage:
            return dict(stage)
    raise ValueError(f"unknown session stage {current_stage!r}")


def exit_contract(snapshot: dict) -> dict:
    """Presentation contract for the exit stage."""
    exit_stage = next(s for s in snapshot["stages"] if s["stage"] == FINAL_STAGE)
    return {
        "stage": exit_stage["stage"],
        "label": exit_stage["label"],
        "minutes": exit_stage["minutes"],
        "note": exit_stage["note"],
        "requires": "graded_exit_question",
    }


def session_row_to_view(row: dict, snapshot: dict) -> dict:
    """Private-safe presentation view of a persisted session (no keys)."""
    current = row["current_stage"]
    stage_view = current_stage_view(snapshot, current)
    return {
        "session_id": row["id"],
        "status": row["status"],
        "date": row["date"],
        "capacity_minutes": int(row["capacity_minutes"]),
        "learning_skill_id": row["learning_skill_id"],
        "current_stage": current,
        "current_stage_label": stage_view["label"],
        "current_stage_minutes": stage_view["minutes"],
        "current_stage_action": stage_view["action"],
        "current_stage_note": stage_view["note"],
        "revision": int(row["revision"]),
        "active_seconds": int(row["active_seconds"]),
        "paused_at": row["paused_at"],
        "created_at": row["created_at"],
        "last_event_at": row["last_event_at"],
        "completed_at": row["completed_at"],
        "stages": stages_view(snapshot),
        "exit": exit_contract(snapshot) if current == FINAL_STAGE else None,
    }


def exit_question_contract(row: dict) -> dict:
    """Presentation contract for the exit question (no keys, no seed)."""
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "skill_id": row["skill_id"],
        "prompt": row["prompt"],
        "status": row["status"],
        "created_at": row["created_at"],
        "submitted_at": row["submitted_at"],
    }


def exit_result_contract(row: dict) -> dict:
    """The graded exit result (no keys, no seed, never correct-at-start)."""
    return {
        "session_id": row["session_id"],
        "skill_id": row["skill_id"],
        "status": row["status"],
        "verified": bool(row["verified"]),
        "graded": bool(row["graded"]),
        "correct": bool(row["correct"]) if row["correct"] is not None else None,
        "parsed": row["parsed"],
        "message": row["message"],
        "submitted_at": row["submitted_at"],
    }
