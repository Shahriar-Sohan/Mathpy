"""FastAPI application: persisted beginner practice API (F2a).

Single-process, local-only. The curriculum graph (F1) is the source of truth
for *what is playable*; SQLite (F2a store) persists attempts, seeds, hints,
grades and progress.

Public response shapes deliberately exclude private data: never an answer
literal, a generation seed, or an internal parse outcome beyond what grading
already reveals.
"""
from __future__ import annotations

import contextlib
import sqlite3
from typing import Any, Dict, List, Optional

from html import escape as _html_escape

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from pathlib import Path

from .place_value_lesson import (
    PLACE_VALUE_HINTS,
    PLACE_VALUE_LESSON,
    PLACE_VALUE_WORKED_EXAMPLE,
)
from .signed_number_order_lesson import (
    SIGNED_NUMBER_ORDER_HINTS,
    SIGNED_NUMBER_ORDER_LESSON,
    SIGNED_NUMBER_ORDER_WORKED_EXAMPLE,
)
from .decimal_place_value_lesson import (
    DECIMAL_PLACE_VALUE_HINTS,
    DECIMAL_PLACE_VALUE_LESSON,
    DECIMAL_PLACE_VALUE_WORKED_EXAMPLE,
)
from .matrix_entry_lesson import (
    MATRIX_ENTRY_HINTS,
    MATRIX_ENTRY_LESSON,
    MATRIX_ENTRY_WORKED_EXAMPLE,
)
from .matrix_transpose_lesson import (
    MATRIX_TRANSPOSE_HINTS,
    MATRIX_TRANSPOSE_LESSON,
    MATRIX_TRANSPOSE_WORKED_EXAMPLE,
)
from .python_lab import LABS, get_lab, trace_program

from .diagnostic import (
    DIAGNOSTIC_KINDS,
    DiagnosticError,
    current_position,
    evaluate_run,
)
from .daily_plan import DEFAULT_DAILY_PLAN_CAPACITY_MINUTES, REVIEW_SLOT_MINUTES
from .remediation import (
    MISTAKE_LIMIT,
    NotWrongPracticeAttemptError,
    RetryGenerationError,
    recommend_worked_example,
)
from .session import (
    FINAL_STAGE,
    NoEligibleSkillError,
    SessionCompletedError,
    SessionNotFoundError,
    SessionPausedError,
    SessionStageError,
    StaleRevisionError,
    exit_question_contract,
    exit_result_contract,
    parse_snapshot,
    session_row_to_view,
)
from .manifest import load_default_graph
from .mock_catalog import build_mock_catalog
from .mock_routes import create_mock_router
from .note_routes import create_note_router
from .scholarship_routes import create_scholarship_router
from .review import DEFAULT_CAPACITY_MINUTES, require_utc
from .store import (
    MAX_HINT_LEVEL,
    AttemptNotFoundError,
    DiagnosticAnsweredError,
    DiagnosticClosedError,
    DiagnosticNotFoundError,
    AttemptSubmittedError,
    CheckpointNotFoundError,
    CheckpointSubmittedError,
    CheckpointGenerationError,
    CheckpointUnavailableError,
    ReviewNotDueError,
    SkillNotFoundError,
    SkillUnavailableError,
    Store,
    WrongAttemptKindError,
)

SERVICE_VERSION = "0.1.0"

# ---------------------------------------------------------------------------
# Original (engine-authored) beginner lesson and worked examples.
# Fixed content — intentionally NOT derived from any generated variant, so the
# worked example can never leak a variant's answer.
# ---------------------------------------------------------------------------

LESSONS: Dict[str, Dict[str, Any]] = {
    "sn.counting": {
        "title": "Counting objects",
        "visual": "● ● ● ● ●",
        "steps": [
            "Look at the set of counters.",
            "Point at each counter, one at a time.",
            "Say or tally 1, 2, 3, ... as you point.",
            "Keep your count to the last counter — that number is the total.",
        ],
        "why": "Counting is the foundation of arithmetic; it builds the feel for exact quantities before any operations are applied.",
    },
    "sn.equal_groups": {
        "title": "Equal groups",
        "visual": "● ● ● ● | ● ● ● ● | ● ● ● ●",
        "steps": [
            "Start with the total number of items.",
            "Split the items into the number of equal groups.",
            "Count the items in one group — the same number appears in every group.",
            "Check: per-group count x number of groups equals the total.",
        ],
        "why": "Equal groups are the first step toward division: total = per-group x number of groups.",
    },
    "sn.unit-ii.symbolic-equivalence": {
        "title": "Equivalent algebraic expressions",
        "visual": "(x + 2)(x + 3) = x^2 + 5x + 6",
        "steps": [
            "Read the target expression as a product of factors.",
            "Multiply the two (or three) factors one term at a time, distributing each.",
            "Collect like terms: x^2 terms together, x terms together, constants together.",
            "Write the final answer fully expanded — a sum of constant × x-powers, with like terms collected. Only the expanded form is accepted in this skill.",
        ],
        "why": "Two expressions are equivalent when they always give the same number for the same x — that is the foundation of algebraic manipulation, rearrangement, and simplification. This skill asks for the expanded form, so only the fully expanded sum is accepted.",
    },
    "sn.unit-ii.determinant-2x2": {
        "title": "2x2 determinants",
        "visual": "det [[a, b], [c, d]] = a*d - b*c",
        "steps": [
            "Read the four entries: a (top-left), b (top-right), c (bottom-left), d (bottom-right).",
            "Multiply the diagonal entries: a * d.",
            "Multiply the off-diagonal entries: b * c.",
            "Subtract: a*d - b*c is the determinant. Report the exact integer — it can be negative.",
        ],
        "why": "The determinant is the signed area of the unit parallelogram the two column vectors span — for a 2x2 matrix it is the building block for invertibility, adjoint/inverse, and linear systems.",
    },
    "sn.fraction_parts": {
        "title": "Fractions as equal parts",
        "visual": "One strip: 4 equal parts, 2 shaded.",
        "fraction_strip": {"numerator": 2, "denominator": 4},
        "steps": [
            "Identify the whole and check how it is split: every section must be exactly the same size — unequal pieces cannot be counted this way.",
            "Count all the equal sections of this whole. That total is the denominator — how many equal parts make up this whole.",
            "Count the shaded (selected) sections. That is the numerator — how many of the equal parts you selected.",
            "Write the fraction with the numerator on top and the denominator on the bottom: 2 of 4 equal parts is 2/4.",
        ],
        "why": "A fraction is a portion of one whole: a row of equal-sized pixels, the selected ones shaded, shows exactly how much of that whole is chosen. It is a picture of a portion of a whole — not a score, a grade, or exam provenance.",
    },
    "sn.place_value": PLACE_VALUE_LESSON,
    "sn.signed_number_order": SIGNED_NUMBER_ORDER_LESSON,
    "sn.decimal_place_value": DECIMAL_PLACE_VALUE_LESSON,
    "sn.unit-ii.matrix-entry": MATRIX_ENTRY_LESSON,
    "sn.unit-ii.matrix-transpose": MATRIX_TRANSPOSE_LESSON,
}

WORKED_EXAMPLES: Dict[str, Dict[str, Any]] = {
    "sn.counting": {
        "title": "Example: counting counters",
        "prompt": "Count the counters: ● ● ● ● ●",
        "steps": [
            "Point at each counter: 1, 2, 3, 4, 5.",
            "The last number you said is the total.",
        ],
        "answer": "5",
    },
    "sn.equal_groups": {
        "title": "Example: splitting evenly",
        "prompt": "You have 12 counters. Divide them into 3 equal groups. How many are in each group?",
        "steps": [
            "Start with the total: 12 counters.",
            "Split into 3 equal groups: 12 / 3 = 4.",
            "Check: 4 counters x 3 groups = 12 counters.",
        ],
        "answer": "4",
    },
    "sn.unit-ii.symbolic-equivalence": {
        "title": "Example: expanding a factored expression",
        "prompt": "Expand the following algebraic expression: (x + 2)*(x + 3)",
        "steps": [
            "Distribute the first factor across the second: (x + 2)*(x + 3).",
            "First term: x*(x + 3) = x^2 + 3x.",
            "Second term: 2*(x + 3) = 2x + 6.",
            "Add: x^2 + 3x + 2x + 6 = x^2 + 5x + 6.",
        ],
        "answer": "x^2 + 5*x + 6",
    },
    "sn.unit-ii.determinant-2x2": {
        "title": "Example: a 2x2 determinant",
        "prompt": "Compute the determinant of the following 2x2 matrix: [[3, 4], [2, 5]]",
        "steps": [
            "Identify the entries: a = 3, b = 4, c = 2, d = 5.",
            "Multiply the diagonal entries: a*d = 3*5 = 15.",
            "Multiply the off-diagonal entries: b*c = 4*2 = 8.",
            "Subtract: 15 - 8 = 7.",
        ],
        "answer": "7",
    },
    "sn.fraction_parts": {
        "title": "Example: grouping equal pairs",
        "prompt": "One whole strip is split into 4 equal sections, and 2 of those sections are shaded. What fraction of the whole strip is shaded?",
        "steps": [
            "Start with the whole strip: 4 equal sections, with 2 of them shaded.",
            "Group the 4 equal parts into 2 equal pairs of 2.",
            "The 2 shaded parts make up exactly one of those two equal pairs.",
            "So the shaded amount is one of two equal halves: 2/4 = 1/2.",
        ],
        "answer": "2/4",
    },
    "sn.place_value": PLACE_VALUE_WORKED_EXAMPLE,
    "sn.signed_number_order": SIGNED_NUMBER_ORDER_WORKED_EXAMPLE,
    "sn.decimal_place_value": DECIMAL_PLACE_VALUE_WORKED_EXAMPLE,
    "sn.unit-ii.matrix-entry": MATRIX_ENTRY_WORKED_EXAMPLE,
    "sn.unit-ii.matrix-transpose": MATRIX_TRANSPOSE_WORKED_EXAMPLE,
}

HINTS: Dict[str, List[str]] = {
    "sn.counting": [
        "Focus on the picture: the counters are all in one row. Point at each one starting from the left.",
        "Keep a running total as you go — say or tally 1, 2, 3, ... to the last counter.",
        "Once you have reached the last counter, the last number you said is the answer. Check by pointing again.",
    ],
    "sn.equal_groups": [
        "Start with the total: the problem tells you how many counters and how many groups.",
        "Use division: total counters divided by the number of groups gives the per-group count.",
        "Check your answer by multiplying per-group x groups and confirming it matches the total. Then state your answer.",
    ],
    "sn.unit-ii.symbolic-equivalence": [
        "Read the factored form. Distribute each factor across the other factors, one at a time.",
        "Collect like terms: x^2 terms together, x terms together, constants together.",
        "Check your answer by picking a small value of x and comparing the expanded form to the factored form. Make sure it is fully expanded — no unexpanded products and no powers of sums.",
    ],
    "sn.unit-ii.determinant-2x2": [
        "Identify the four entries of the matrix: a (top-left), b (top-right), c (bottom-left), d (bottom-right).",
        "Multiply the diagonal entries (a*d) and the off-diagonal entries (b*c) separately.",
        "Subtract the off-diagonal product from the diagonal product: a*d - b*c. Report the exact integer — it can be negative.",
    ],
    "sn.fraction_parts": [
        "Identify the whole and the equal splits: what is the whole, and is it divided into equal sections of the same size?",
        "Count all the equal parts first, then count the shaded ones.",
        "Place the shaded count above the total count as a fraction, then verify it makes sense — the shaded part cannot be larger than the whole.",
    ],
    "sn.place_value": PLACE_VALUE_HINTS,
    "sn.signed_number_order": SIGNED_NUMBER_ORDER_HINTS,
    "sn.decimal_place_value": DECIMAL_PLACE_VALUE_HINTS,
    "sn.unit-ii.matrix-entry": MATRIX_ENTRY_HINTS,
    "sn.unit-ii.matrix-transpose": MATRIX_TRANSPOSE_HINTS,
}


class SubmitRequest(BaseModel):
    answer: str = Field(min_length=1)


class CheckpointSubmitRequest(BaseModel):
    answers: List[str] = Field(min_length=1)


class DiagnosticStartRequest(BaseModel):
    kind: str = Field(default="start")


class DiagnosticAnswerRequest(BaseModel):
    answer: str = Field(min_length=1)


class SessionStartRequest(BaseModel):
    capacity_minutes: int = Field(default=DEFAULT_DAILY_PLAN_CAPACITY_MINUTES)


class SessionRevisionRequest(BaseModel):
    """Identity + revision required on every mutate after start.

    The session_id pins the target: a stale tab holding session A and
    revision 1 must not be applied to the fresh session B that shares that
    revision — the guard is in the store, and the 409 body carries the
    authoritative current session.
    """

    session_id: str = Field(min_length=1)
    revision: int = Field(...)


class SessionExitSubmitRequest(BaseModel):
    session_id: str = Field(min_length=1)
    revision: int = Field(...)
    answer: str = Field(min_length=1)


class LabRunRequest(BaseModel):
    """Body for the beginner Python lab run endpoint."""

    source: str


def _public_attempt(attempt: Dict[str, Any]) -> Dict[str, Any]:
    """Public attempt view — never leaks answer_value, seed, or parse internals."""
    return {
        "attempt_id": attempt["id"],
        "skill_id": attempt["skill_id"],
        "kind": attempt["kind"],
        "attempt_kind": attempt.get("attempt_kind", "practice"),
        "prompt": attempt["prompt"],
        "status": attempt["status"],
        "hint_level": attempt["hint_level"],
        "assistance": attempt["assistance"],
        "created_at": attempt["created_at"],
        "submitted_at": attempt["submitted_at"],
    }


def _review_schedule_view(store: Store, skill_id: str) -> Optional[Dict[str, Any]]:
    schedule = store.review_schedule(skill_id)
    if schedule is None:
        return None
    return {
        "skill_id": schedule.skill_id,
        "interval_index": schedule.interval_index,
        "due_date": schedule.due_date,
        "last_evidence_utc": schedule.last_evidence_utc,
        "last_kind": schedule.last_kind,
    }


def _checkpoint_view(store: Store, skill_id: str) -> Optional[Dict[str, Any]]:
    ckpt = store.checkpoint_for(skill_id)
    if ckpt is None:
        return None
    return {"id": ckpt.id, "min_correct": ckpt.min_correct, "total": ckpt.total}


def _skill_state_view(store: Store, skill_id: str) -> Dict[str, Any]:
    skill = store.skill(skill_id)
    if skill is None:
        raise ValueError(f"unknown skill {skill_id!r}")
    stats = store.stats(skill_id)
    ckpt = store.checkpoint_for(skill_id)
    lock_reason = store.lock_reason(skill_id)
    return {
        "id": skill.id,
        "title": skill.title,
        "strand": skill.strand,
        "status": skill.status,
        "prerequisites": list(skill.prerequisites),
        "eligible": lock_reason is None,
        "lock_reason": lock_reason,
        "mastered": store.mastered(skill_id) if skill.status == "playable" else False,
        "verified": stats["verified"],
        "attempts": stats,
        "checkpoint": (
            {"id": ckpt.id, "min_correct": ckpt.min_correct, "total": ckpt.total}
            if ckpt else None
        ),
        "exercise_family": skill.exercise_spec.family if skill.exercise_spec else None,
    }


def _public_checkpoint(store: Store, checkpoint: Dict[str, Any]) -> Dict[str, Any]:
    """Public checkpoint view — private keys/seeds never leave the server."""
    questions = store.checkpoint_questions(checkpoint["id"])
    return {
        "checkpoint_id": checkpoint["id"],
        "kind": checkpoint["kind"],
        "skill_id": checkpoint["skill_id"],
        "status": checkpoint["status"],
        "min_correct": checkpoint["min_correct"],
        "total": checkpoint["total"],
        "created_at": checkpoint["created_at"],
        "questions": [
            {
                "position": q["position"],
                "kind": q["kind"],
                "prompt": q["prompt"],
                "application": bool(q["application"]),
            }
            for q in questions
        ],
    }


def _checkpoint_result_view(result: Dict[str, Any]) -> Dict[str, Any]:
    """Public result after checkpoint scoring. Keys stay private."""
    return {
        "checkpoint_id": result["id"],
        "kind": result["kind"],
        "skill_id": result["skill_id"],
        "status": result["status"],
        "min_correct": result["min_correct"],
        "total": result["total"],
        "score": result["score"],
        "passed": bool(result["passed"]),
        "application_correct": bool(result["application_correct"]),
        "submitted_at": result["submitted_at"],
        "submitted_date": result["submitted_date"],
        "per_question": [
            {"position": p["position"], "correct": bool(p["correct"])}
            for p in result["per_question"]
        ],
        "mastered": bool(result["mastered"]),
    }


def _diagnostic_view(store: Store, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Public placement-diagnostic view — never leaks answer_value, seed, or
    the parse outcome beyond a correct/graded/verified triple the learner
    already sees as feedback. Pending questions are withheld entirely."""
    run = raw["run"]
    questions = raw["questions"]
    pos = current_position(questions, store.graph)
    current_q = None
    if pos is not None:
        q = next(q for q in questions if int(q["position"]) == pos)
        skill = store.skill(q["skill_id"])
        current_q = {
            "position": int(q["position"]),
            "skill_id": q["skill_id"],
            "title": skill.title if skill is not None else q["skill_id"],
            "tier": int(q["tier"]),
            "tier_name": q["tier_name"],
            "family": q["family"],
            "prompt": q["prompt"],
        }
    submitted = []
    for q in questions:
        if q.get("correct") is None:
            continue
        submitted.append({
            "position": int(q["position"]),
            "skill_id": q["skill_id"],
            "tier": int(q["tier"]),
            "tier_name": q["tier_name"],
            "prompt": q["prompt"],
            "correct": bool(q["correct"]),
            "graded": bool(q["graded"]),
            "verified": bool(q["verified"]),
            "submitted_at": q.get("submitted_at"),
        })
    results = evaluate_run(store.graph, questions)
    return {
        "run": {
            "id": run["id"],
            "kind": run["kind"],
            "status": run["status"],
            "created_at": run["created_at"],
            "started_at": run["started_at"],
            "completed_at": run.get("completed_at"),
        },
        "current": current_q,
        "submitted": submitted,
        "results": results,
    }


def create_app(db_path=None, graph=None, clock=None, *, mock_definitions=None) -> FastAPI:
    """Build the app.

    ``mock_definitions`` selects the trusted timed-mock registry mounted at
    ``/api/mock``:

    * ``None`` (default) wires the trusted original counting-starter catalog
      via :func:`~mathmentor.mock_catalog.build_mock_catalog`;
    * an explicit mapping or callable provider is used exactly as supplied —
      including an explicit ``{}`` (empty registry), and
    * in every case the caller-supplied registry replaces the default; the
      defaults are never mixed in.
    """
    app = FastAPI(title="MathMentor API", version=SERVICE_VERSION)
    store = Store(db_path=db_path, graph=graph, clock=clock)
    app.state.store = store
    app.state.graph = store.graph

    # --- isolated timed-mock router (EXAM06) ────────────────------------------

    # Mounted with the trusted in-process registry the caller supplies.
    # The default (``mock_definitions=None``) wires the trusted original
    # counting-starter catalog (``build_mock_catalog()``); an explicit ``{}``
    # remains an empty registry and a caller-supplied mapping/provider
    # replaces the default — the defaults are never mixed in. The router
    # runs against the SAME explicit database the app store resolved: one
    # fresh short-lived connection per operation, closed by the router,
    # never a new default path, never a cached connection or module-global
    # store. Sitting state is in-process only; finalised results are
    # archived through the existing mock_archive path inside the store's
    # database. The clock is the store's injected clock, normalised to an
    # aware UTC datetime the mock router requires.

    def _mock_clock():
        return require_utc(store.clock(), what="clock")

    def _mock_connection():
        conn = sqlite3.connect(str(store.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    if mock_definitions is None:
        mock_definitions = build_mock_catalog()

    app.include_router(
        create_mock_router(
            mock_definitions,
            _mock_clock,
            _mock_connection,
        ),
        prefix="/api/mock",
    )

    # --- isolated scholarship deadline router (AWARD05-M5) ──────────────────────
    #
    # Mounted with the trusted in-process scope the app store owns: one fresh
    # short-lived connection per operation, opened and closed in the handler
    # thread. It reuses the SAME resolved store database (``store.db_path``)
    # — never a new default path, never a second store, and it changes no
    # commit semantics: the router enters and leaves the scope itself.

    def _scholarship_connection_scope():
        return contextlib.closing(_mock_connection())

    app.include_router(
        create_scholarship_router(_scholarship_connection_scope),
        prefix="/api/scholarships",
    )

    # --- isolated notebook note router (NOTES-04C) ----------------------------
    #
    # Mounted with the same trusted in-process scope pattern as scholarships:
    # one fresh short-lived connection per operation, opened and closed in the
    # handler thread. It reuses the SAME resolved store database
    # (``store.db_path``) — never a new default path, never a cached
    # connection, and it changes no commit semantics: the router owns no
    # schema and enters and leaves the scope itself.

    def _note_connection_scope():
        return contextlib.closing(_mock_connection())

    app.include_router(
        create_note_router(_note_connection_scope),
        prefix="/api/notes",
    )

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "service": "mathmentor",
            "version": SERVICE_VERSION,
            "graph_version": store.graph.version,
            "db": "ok",
        }

    @app.get("/api/state")
    def state():
        skill_views = [_skill_state_view(store, sid) for sid in store.graph.skills]
        playable = [s for s in store.graph.skills.values() if s.status == "playable"]
        pending = [s for s in store.graph.skills.values() if s.status == "pending"]
        return {
            "service": "mathmentor",
            "version": SERVICE_VERSION,
            "graph": {
                "version": store.graph.version,
                "profile_id": store.graph.profile.id,
            },
            "skills": skill_views,
            "eligible": [v["id"] for v in skill_views if v["eligible"]],
            "due_reviews": store.due_reviews(),
            "summary": {
                "total_skills": len(store.graph.skills),
                "playable_skills": len(playable),
                "pending_skills": len(pending),
                "mastered_skills": sum(1 for v in skill_views if v["mastered"]),
                "eligible_skills": sum(1 for v in skill_views if v["eligible"]),
            },
        }

    @app.get("/api/skills/{skill_id}")
    def get_skill(skill_id: str):
        skill = store.skill(skill_id)
        if skill is None:
            raise HTTPException(status_code=404, detail=f"unknown skill {skill_id!r}")
        lock_reason = store.lock_reason(skill_id)
        if lock_reason == "pending":
            raise HTTPException(
                status_code=403,
                detail=f"skill {skill_id!r} is pending and not playable yet",
            )
        if lock_reason == "locked":
            unmet = store.unmet_prerequisites(skill_id)
            raise HTTPException(
                status_code=403,
                detail=f"skill {skill_id!r} is locked until prerequisite(s) mastered: {', '.join(unmet)}",
            )
        view = _skill_state_view(store, skill_id)
        view["lesson"] = LESSONS.get(skill_id)
        view["worked_example"] = WORKED_EXAMPLES.get(skill_id)
        return view

    @app.post("/api/practice/{skill_id}")
    def issue_practice(skill_id: str):
        try:
            attempt = store.create_attempt(skill_id)
        except SkillNotFoundError:
            raise HTTPException(status_code=404, detail=f"unknown skill {skill_id!r}")
        except SkillUnavailableError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        public = _public_attempt(attempt)
        ckpt = _checkpoint_view(store, skill_id)
        return {
            **public,
            "checkpoint": ckpt,
            "eligible": store.is_eligible(skill_id),
        }

    @app.post("/api/attempts/{attempt_id}/hint")
    def get_hint(attempt_id: str):
        try:
            attempt = store.record_hint(attempt_id)
        except AttemptSubmittedError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except AttemptNotFoundError as exc:
            # either unknown attempt or no hints left; distinguish via store lookup
            raw = store.get_attempt(attempt_id)
            if raw is None:
                raise HTTPException(status_code=404, detail=f"unknown attempt {attempt_id!r}")
            raise HTTPException(
                status_code=409,
                detail=f"attempt {attempt_id!r} has used all hint levels",
            )
        hints = HINTS.get(attempt["skill_id"], [])
        level = attempt["hint_level"]
        hint_text = hints[level - 1] if 1 <= level <= len(hints) else "Try small steps and check your working."
        public = _public_attempt(attempt)
        return {
            **public,
            "level": level,
            "max_level": MAX_HINT_LEVEL,
            "hint": hint_text,
            "assistance": "hint",
        }

    @app.post("/api/attempts/{attempt_id}/submit")
    def submit_attempt(attempt_id: str, body: SubmitRequest):
        try:
            attempt = store.submit_attempt(attempt_id, body.answer)
        except AttemptNotFoundError:
            raise HTTPException(status_code=404, detail=f"unknown attempt {attempt_id!r}")
        except AttemptSubmittedError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except WrongAttemptKindError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        ckpt = store.checkpoint_for(attempt["skill_id"])
        return {
            "attempt_id": attempt["id"],
            "skill_id": attempt["skill_id"],
            "status": attempt["status"],
            "correct": bool(attempt["correct"]),
            "parsed": attempt["parsed"],
            "verified": bool(attempt["verified"]),
            "graded": bool(attempt["graded"]),
            "message": attempt["message"],
            "assistance": attempt["assistance"],
            "hint_level": attempt["hint_level"],
            "submitted_at": attempt["submitted_at"],
            "mastered": store.mastered(attempt["skill_id"]),
            "checkpoint": (
                {"id": ckpt.id, "min_correct": ckpt.min_correct, "total": ckpt.total}
                if ckpt else None
            ),
        }

    @app.post("/api/skills/{skill_id}/checkpoint")
    def start_checkpoint(skill_id: str):
        try:
            checkpoint = store.start_checkpoint(skill_id, kind="checkpoint")
        except SkillNotFoundError:
            raise HTTPException(status_code=404, detail=f"unknown skill {skill_id!r}")
        except SkillUnavailableError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except CheckpointUnavailableError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except CheckpointGenerationError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
        return _public_checkpoint(store, checkpoint)

    @app.post("/api/skills/{skill_id}/checkpoint/confirmation")
    def start_confirmation(skill_id: str):
        try:
            checkpoint = store.start_checkpoint(skill_id, kind="confirmation")
        except SkillNotFoundError:
            raise HTTPException(status_code=404, detail=f"unknown skill {skill_id!r}")
        except SkillUnavailableError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except CheckpointUnavailableError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except CheckpointGenerationError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
        return _public_checkpoint(store, checkpoint)

    @app.post("/api/checkpoints/{checkpoint_id}/submit")
    def submit_checkpoint(checkpoint_id: str, body: CheckpointSubmitRequest):
        try:
            result = store.submit_checkpoint(checkpoint_id, body.answers)
        except CheckpointNotFoundError:
            raise HTTPException(status_code=404, detail=f"unknown checkpoint {checkpoint_id!r}")
        except CheckpointSubmittedError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return _checkpoint_result_view(result)

    # --- review routes (F2d-2) ───────────────────────────────────────────

    @app.post("/api/reviews/{skill_id}")
    def start_review(skill_id: str):
        try:
            attempt = store.start_review(skill_id)
        except SkillNotFoundError:
            raise HTTPException(status_code=404, detail=f"unknown skill {skill_id!r}")
        except SkillUnavailableError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except ReviewNotDueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        public = _public_attempt(attempt)
        return {
            **public,
            "attempt_kind": "review",
            "mastered": store.mastered(skill_id),
            "schedule": _review_schedule_view(store, skill_id),
            "eligible": store.is_eligible(skill_id),
        }

    @app.post("/api/reviews/{attempt_id}/submit")
    def submit_review(attempt_id: str, body: SubmitRequest):
        try:
            attempt = store.submit_review(attempt_id, body.answer)
        except AttemptNotFoundError:
            raise HTTPException(status_code=404, detail=f"unknown attempt {attempt_id!r}")
        except WrongAttemptKindError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except AttemptSubmittedError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except ReviewNotDueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {
            "attempt_id": attempt["id"],
            "skill_id": attempt["skill_id"],
            "attempt_kind": "review",
            "status": attempt["status"],
            "correct": bool(attempt["correct"]),
            "verified": bool(attempt["verified"]),
            "graded": bool(attempt["graded"]),
            "message": attempt["message"],
            "assistance": attempt["assistance"],
            "hint_level": attempt["hint_level"],
            "submitted_at": attempt["submitted_at"],
            "mastered": store.mastered(attempt["skill_id"]),
            "schedule": _review_schedule_view(store, attempt["skill_id"]),
            "checkpoint": _checkpoint_view(store, attempt["skill_id"]),
        }

    @app.get("/api/daily-plan")
    def get_daily_plan(minutes: int = Query(default=DEFAULT_DAILY_PLAN_CAPACITY_MINUTES)):
        """Time-budgeted daily plan for the injected clock.

        Separate, backward-compatible route: /api/plan (due-only review budget)
        is left untouched. Stages name the activity, the skill and the minutes;
        buttons appear only where the backend supports the flow. Due reviews
        are budgeted inside the practice block (exit never pushed out) and
        excess reviews are explicitly deferred. Locked/pending due skills are
        surfaced as blocked, never offered an action.
        """
        try:
            plan = store.daily_plan(capacity_minutes=minutes)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        def skill_title(skill_id):
            skill = store.skill(skill_id)
            return skill.title if skill is not None else skill_id

        stages = [
            {
                "stage": stage.stage,
                "label": stage.label,
                "skill_id": stage.skill_id,
                "skill_title": skill_title(stage.skill_id) if stage.skill_id else None,
                "minutes": stage.minutes,
                "action": stage.action,
                "note": stage.note,
            }
            for stage in plan.stages
        ]
        reviews = [
            {
                "skill_id": r.skill_id,
                "skill_title": skill_title(r.skill_id),
                "due_date": r.due_date,
                "minutes": r.minutes,
                "mastered": r.mastered,
                "eligible": r.eligible,
                "lock_reason": r.lock_reason,
                "deferred": r.deferred,
                "reason": r.reason,
            }
            for r in plan.reviews
        ]
        return {
            "date": plan.date,
            "capacity_minutes": plan.capacity_minutes,
            "learning_skill_id": plan.learning_skill_id,
            "learning_skill_title": skill_title(plan.learning_skill_id) if plan.learning_skill_id else None,
            "eligible_skills": list(plan.eligible_skills),
            "stages": stages,
            "reviews": reviews,
            "review_cap": plan.review_cap,
            "review_slot_minutes": REVIEW_SLOT_MINUTES,
            "review_accepted": plan.review_accepted,
            "review_deferred_over_budget": plan.review_deferred_over_budget,
            "review_blocked": plan.review_blocked,
            "used_minutes": plan.used_minutes,
            "remaining_minutes": plan.remaining_minutes,
        }

    @app.get("/api/plan")
    def get_plan(minutes: int = Query(default=DEFAULT_CAPACITY_MINUTES)):
        try:
            plan = store.plan_daily(capacity_minutes=minutes)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        mastered_by = {s.skill_id: bool(store.mastered(s.skill_id)) for s in plan.slots}
        deferred_by = {s.skill_id: bool(store.mastered(s.skill_id)) for s in plan.deferred}
        return {
            "date": plan.date,
            "capacity_minutes": plan.capacity_minutes,
            "slots": [
                {
                    "skill_id": s.skill_id,
                    "due_date": s.due_date,
                    "minutes": s.minutes,
                    "mastered": mastered_by[s.skill_id],
                }
                for s in plan.slots
            ],
            "deferred": [
                {
                    "skill_id": s.skill_id,
                    "due_date": s.due_date,
                    "minutes": s.minutes,
                    "mastered": deferred_by[s.skill_id],
                }
                for s in plan.deferred
            ],
            "learning_slots": list(plan.learning_slots),
            "used_minutes": plan.used_minutes,
            "remaining_minutes": plan.remaining_minutes,
        }


    # --- beginner placement diagnostic (F2g) ─────────────────────────────

    @app.post("/api/diagnostic/start")
    def start_diagnostic(body: DiagnosticStartRequest):
        kind = body.kind.strip().lower() if isinstance(body.kind, str) else "start"
        if kind not in DIAGNOSTIC_KINDS:
            raise HTTPException(
                status_code=422,
                detail=f"kind must be one of {sorted(DIAGNOSTIC_KINDS)}, got {body.kind!r}",
            )
        try:
            raw = store.start_diagnostic(kind)
        except DiagnosticError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
        return _diagnostic_view(store, raw)

    @app.get("/api/diagnostic")
    def latest_diagnostic():
        raw = store.latest_diagnostic()
        if raw is None:
            return {"run": None, "current": None, "submitted": [], "results": None}
        return _diagnostic_view(store, raw)

    @app.get("/api/diagnostic/{run_id}")
    def get_diagnostic(run_id: str):
        raw = store.diagnostic(run_id)
        if raw is None:
            raise HTTPException(status_code=404, detail=f"unknown diagnostic {run_id!r}")
        return _diagnostic_view(store, raw)

    @app.post("/api/diagnostic/{run_id}/answer")
    def answer_diagnostic(run_id: str, body: DiagnosticAnswerRequest):
        try:
            raw = store.answer_diagnostic_question(run_id, body.answer)
        except DiagnosticNotFoundError:
            raise HTTPException(status_code=404, detail=f"unknown diagnostic {run_id!r}")
        except DiagnosticClosedError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except DiagnosticAnsweredError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return _diagnostic_view(store, raw)

    # --- timed study sessions (DAILY-02A) ──────────────────────────────────

    def _session_view(store) -> Optional[Dict[str, Any]]:
        """Private-safe presentation view of the latest session, or None.

        The snapshot is immutable (frozen at start); the live fields (stage,
        revision, pause state, accrued time) come from the persisted row.
        """
        row = store.latest_session_row()
        if row is None:
            return None
        try:
            snapshot = parse_snapshot(row["plan_json"])
            return session_row_to_view(row, snapshot)
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=f"unreadable session snapshot: {exc}")

    def _exit_view(store, row=None) -> Optional[Dict[str, Any]]:
        """Private-safe exit view for the latest session (pending question or
        graded result). Never leaks the refreshed keys."""
        row = row or store.latest_session_row()
        if row is None:
            return None
        question = None
        if row["current_stage"] == FINAL_STAGE:
            if row["status"] == "in_progress":
                question = store.exit_question_row()
            else:
                question = store.exit_question_for(row["id"])
        if question is None:
            return None
        view = exit_question_contract(question)
        if question["status"] == "submitted":
            result = exit_result_contract(question)
            view.update({
                "verified": result["verified"],
                "graded": result["graded"],
                "correct": result["correct"],
                "parsed": result["parsed"],
                "message": result["message"],
            })
        return view

    def _session_conflict_body(exc, store):
        """The authoritative current view travels with every refusal."""
        return JSONResponse(
            status_code=409,
            content={"detail": str(exc), "session": _session_view(store), "exit": _exit_view(store)},
        )

    @app.get("/api/session")
    def get_session():
        return {"session": _session_view(store)}

    @app.post("/api/session/start")
    def start_session(body: Optional[SessionStartRequest] = None):
        capacity = body.capacity_minutes if body is not None else DEFAULT_DAILY_PLAN_CAPACITY_MINUTES
        try:
            session_row = store.start_session(capacity_minutes=capacity)
        except NoEligibleSkillError as exc:
            # No usable target (empty plan, or a no-skill legacy row preserved as
            # evidence): refusing to create/serve an unfinishable row.
            raise HTTPException(status_code=422, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"session": _session_view(store), "started": session_row["revision"] == 1}

    @app.post("/api/session/pause")
    def pause_session(body: SessionRevisionRequest):
        try:
            store.pause_session(body.session_id, body.revision)
        except SessionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except SessionCompletedError as exc:
            return _session_conflict_body(exc, store)
        except StaleRevisionError as exc:
            return _session_conflict_body(exc, store)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"session": _session_view(store)}

    @app.post("/api/session/resume")
    def resume_session(body: SessionRevisionRequest):
        try:
            store.resume_session(body.session_id, body.revision)
        except SessionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except SessionCompletedError as exc:
            return _session_conflict_body(exc, store)
        except StaleRevisionError as exc:
            return _session_conflict_body(exc, store)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"session": _session_view(store)}

    @app.post("/api/session/advance")
    def advance_session(body: SessionRevisionRequest):
        try:
            store.advance_session(body.session_id, body.revision)
        except SessionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except SessionCompletedError as exc:
            return _session_conflict_body(exc, store)
        except StaleRevisionError as exc:
            return _session_conflict_body(exc, store)
        except NoEligibleSkillError as exc:
            return _session_conflict_body(exc, store)
        except SessionStageError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"session": _session_view(store)}

    @app.get("/api/session/exit")
    def get_session_exit():
        return {"session": _session_view(store), "exit": _exit_view(store)}

    @app.post("/api/session/exit/submit")
    def submit_session_exit(body: SessionExitSubmitRequest):
        try:
            store.submit_exit_question(body.session_id, body.revision, body.answer)
        except SessionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except SessionCompletedError as exc:
            return _session_conflict_body(exc, store)
        except StaleRevisionError as exc:
            return _session_conflict_body(exc, store)
        except SessionPausedError as exc:
            return _session_conflict_body(exc, store)
        except NoEligibleSkillError as exc:
            return _session_conflict_body(exc, store)
        except SessionStageError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"session": _session_view(store), "exit": _exit_view(store)}

    # --- mistake repair: bounded mistakes + fresh retries ─────────────────

    def _mistake_view(mistake):
        skill = store.skill(mistake["skill_id"])
        if skill is None:
            return None
        lesson = LESSONS.get(mistake["skill_id"])
        def _title(sid):
            sk = store.skill(sid)
            return sk.title if sk is not None else sid

        worked = recommend_worked_example(
            mistake["skill_id"],
            skill,
            eligible_reason_of=lambda sid: store.lock_reason(sid),
            example_of=lambda sid: WORKED_EXAMPLES.get(sid),
            title_of=_title,
        )
        return {
            "attempt_id": mistake["id"],
            "skill_id": mistake["skill_id"],
            "skill_title": skill.title,
            "prompt": mistake["prompt"],
            "parsed": mistake["parsed"],
            "assistance": mistake.get("assistance", "none"),
            "hint_level": mistake.get("hint_level", 0),
            "message": mistake.get("message"),
            "created_at": mistake.get("created_at"),
            "submitted_at": mistake.get("submitted_at"),
            "why": lesson.get("why") if isinstance(lesson, dict) else None,
            "worked_example": worked,
        }

    @app.get("/api/remediation/mistakes")
    def list_mistakes(limit: int = Query(default=MISTAKE_LIMIT, ge=1, le=50)):
        rows = store.recent_practice_mistakes()
        total = len(rows)
        rows = rows[:limit]
        mistakes = []
        for row in rows:
            view = _mistake_view(row)
            if view is not None:
                mistakes.append(view)
        return {"mistakes": mistakes, "total": total}

    @app.post("/api/remediation/{attempt_id}/retry")
    def start_retry(attempt_id: str):
        try:
            attempt = store.start_retry_attempt(attempt_id)
        except AttemptNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"unknown attempt {attempt_id!r}")
        except SkillNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"unknown skill {attempt_id!r}")
        except SkillUnavailableError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except WrongAttemptKindError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except NotWrongPracticeAttemptError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except RetryGenerationError as exc:
            raise HTTPException(status_code=500, detail=f"retry generation failed: {exc}")
        public = _public_attempt(attempt)
        return {
            **public,
            "eligible": store.is_eligible(attempt["skill_id"]),
        }

    # --- beginner Python labs (PYLAB-01) ──────────────────────────────────
    #
    # Server-side gate: both the direct page link and the run endpoint are
    # prerequisite-gated by the same rule the lessons use. The interpreter
    # never touches the store, so the labs never grow mastery — there is no
    # write path in these routes at all.

    ASSETS_DIR = Path(__file__).with_name("lab_assets")
    ALLOWED_ASSETS = {"lab.css", "lab.js", "rover.js", "cargo.js"}

    def _lab_skill_or_404(skill_id):
        skill = store.skill(skill_id)
        if skill is None:
            raise HTTPException(status_code=404, detail=f"unknown skill {skill_id!r}")
        lock_reason = store.lock_reason(skill_id)
        if lock_reason == "pending":
            raise HTTPException(status_code=403, detail=f"skill {skill_id!r} is pending and not playable yet")
        if lock_reason == "locked":
            unmet = store.unmet_prerequisites(skill_id)
            raise HTTPException(
                status_code=403,
                detail=f"skill {skill_id!r} is locked until prerequisite(s) mastered: {', '.join(unmet)}",
            )
        if lock_reason == "unknown":
            raise HTTPException(status_code=404, detail=f"unknown skill {skill_id!r}")
        return skill

    def _lab_or_404(skill_id):
        lab = get_lab(skill_id)
        if lab is None:
            raise HTTPException(status_code=404, detail=f"no lab is registered for skill {skill_id!r}")
        return lab

    def _lab_asset_or_404(filename: str):
        if filename not in ALLOWED_ASSETS:
            raise HTTPException(status_code=404, detail="unknown asset")
        path = ASSETS_DIR / filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail="unknown asset")
        return path

    def _serve_lab_page(lab):
        template = (ASSETS_DIR / f"{lab.slug}.html").read_text(encoding="utf-8")
        body = (
            template
            .replace("{{SKILL_ID}}", _html_escape(lab.skill_id))
            .replace("{{SLUG}}", _html_escape(lab.slug))
            .replace("{{STARTER}}", _html_escape(lab.starter))
        )
        return HTMLResponse(content=body, media_type="text/html")

    @app.get("/api/labs/python/{skill_id}", response_class=HTMLResponse)
    def get_python_lab(skill_id: str):
        _lab_skill_or_404(skill_id)
        lab = _lab_or_404(skill_id)
        return _serve_lab_page(lab)

    @app.get("/api/labs/python/{skill_id}/assets/{filename}")
    def get_python_lab_asset(skill_id: str, filename: str):
        _lab_skill_or_404(skill_id)
        _lab_or_404(skill_id)
        path = _lab_asset_or_404(filename)
        media_type = "text/css" if filename.endswith(".css") else "text/javascript"
        return PlainTextResponse(content=path.read_text(encoding="utf-8"), media_type=media_type)

    @app.post("/api/labs/python/{skill_id}/run")
    def run_python_lab(skill_id: str, body: LabRunRequest):
        _lab_skill_or_404(skill_id)
        lab = _lab_or_404(skill_id)
        result = trace_program(body.source)
        return {
            "slug": lab.slug,
            "ok": result["ok"],
            "error": result["error"],
            "steps": result["steps"],
            "final": result["final"],
            "limits": result["limits"],
        }

    return app

