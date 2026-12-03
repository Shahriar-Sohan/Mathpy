"""SQLite-backed persistence for the MathMentor practice API.

Single-process, local-only. The curriculum graph remains the source of truth
for *what is playable*; attempts, seeds, hints, grades and progress live here.

Private data (variant answers, generation seeds) is stored in the ``attempts``
table and never leaves this module through the API — route handlers must pick
public fields explicitly.

Grading semantics:
* ``verified = 1`` only when the answer was parsed AND correct (verified correct).
* ``graded = 1`` when the grader saw the answer (parsed), regardless of correct
  or wrong — this is what distinguishes a parseable-but-wrong answer from an
  unparseable one.
* The unparseable-answer case is *unverified*: stored with ``graded = 0`` and
  ``verified = 0``, and never counts toward mastery.

Practice NEVER grants mastery. Mastery is derived only from persisted
checkpoint evidence (see checkpoints.py): a passing kind='checkpoint' plus a
passing kind='confirmation' on a later UTC date.

Due reviews (F2d-2): one ``review_schedules`` row per playable skill that has
passing checkpoint/confirmation evidence. The first review is seeded due
tomorrow and persisted; dedicated review attempts advance it. Ordinary
practice attempts never alter it. Reviewing a mastered skill does not
revoke mastery — mastery stays derived from checkpoint evidence.
"""
from __future__ import annotations

import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from . import checkpoints as cp
from . import remediation
from .contracts import AnswerSpec, CurriculumGraph, SkillNode
from .content import ANSWER_INTENT_FOR_FAMILY, attach_skill, generate_question
from .grading import grade_answer_spec
from .manifest import load_default_graph
from .diagnostic import (
    DIAGNOSTIC_KINDS,
    DiagnosticError,
    current_position,
    generate_questions,
)
from .daily_plan import (
    DEFAULT_DAILY_PLAN_CAPACITY_MINUTES,
    DueReviewCandidate,
    build_daily_plan,
)
from .session import (
    EXIT_STATUS_PENDING,
    EXIT_STATUS_SUBMITTED,
    FINAL_STAGE,
    SESSION_STATUS_COMPLETED,
    SESSION_STATUS_IN_PROGRESS,
    NoEligibleSkillError,
    SessionCompletedError,
    SessionNotFoundError,
    SessionPausedError,
    SessionStageError,
    StaleRevisionError,
    accrual,
    build_snapshot,
    next_stage,
    snapshot_json,
)
from .review import (
    DEFAULT_CAPACITY_MINUTES,
    EVIDENCE_INDEPENDENT_CORRECT,
    EVIDENCE_HINTED,
    EVIDENCE_UNVERIFIED,
    EVIDENCE_WRONG,
    PlanCandidate,
    ReviewSchedule,
    apply_evidence,
    format_utc,
    plan_daily,
    require_utc,
)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / ".scratch" / "mathmentor.db"
MAX_SEED = 1_000_000

STATUS_IN_PROGRESS = "in_progress"
STATUS_SUBMITTED = "submitted"

ATTEMPT_KIND_PRACTICE = "practice"
ATTEMPT_KIND_REVIEW = "review"

# Fixed per-review budget slot (minutes). The plan budget is one of
# CAPACITY_MINUTES; each review occupies this many minutes.
REVIEW_SLOT_MINUTES = 10

MAX_HINT_LEVEL = 3


class StoreError(Exception):
    """Base for store-level failures."""


class SkillNotFoundError(StoreError):
    """Unknown skill id."""


class SkillUnavailableError(StoreError):
    """Skill exists but is not practiceable (pending or locked)."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason  # "pending" | "locked"


class AttemptNotFoundError(StoreError):
    """Unknown attempt id, or attempt has no further hint levels."""


class AttemptSubmittedError(StoreError):
    """Attempt was already graded; grading is one-shot."""


class CheckpointNotFoundError(StoreError):
    """Unknown checkpoint id."""


class CheckpointSubmittedError(StoreError):
    """Checkpoint was already graded; checkpoint grading is one-shot."""


class CheckpointUnavailableError(StoreError):
    """Checkpoint cannot be started (e.g. confirmation without a prior pass)."""


class CheckpointGenerationError(StoreError):
    """Distinct-prompt guarantee could not be met."""


class ReviewNotDueError(StoreError):
    """Skill has no due review: it is not scheduled or not yet due."""


class WrongAttemptKindError(StoreError):
    """Attempt kind does not match the submission route."""


class DiagnosticNotFoundError(StoreError):
    """Unknown diagnostic run id."""


class DiagnosticClosedError(StoreError):
    """Diagnostic run is already completed."""


class DiagnosticAnsweredError(StoreError):
    """Diagnostic question was already submitted (one-shot)."""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _canonical_now(now) -> str:
    """Normalize an injected clock value to the canonical UTC string."""
    return format_utc(require_utc(now, what="now"))


class Store:
    """Owns the SQLite connection lifecycle and the attempt lifecycle."""

    def __init__(self, db_path=None, graph=None, clock=None):
        env = os.environ.get("MATHMENTOR_DB_PATH")
        self.db_path = Path(db_path if db_path is not None else (env or DEFAULT_DB_PATH))
        self.graph: CurriculumGraph = graph if graph is not None else load_default_graph()
        self.clock = clock if clock is not None else utc_now
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.migrate()
        self.ensure_review_schedules()

    def _utc_now(self) -> str:
        """Current UTC timestamp from the injected clock (default: real time)."""
        return str(self.clock())

    # --- lifecycle ------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def migrate(self) -> list:
        """Apply pending migrations in filename order; record each in schema_migrations."""
        conn = self._connect()
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "  version INTEGER PRIMARY KEY,"
                "  name TEXT NOT NULL,"
                "  applied_at TEXT NOT NULL)"
            )
            applied = {
                row["version"] for row in conn.execute("SELECT version FROM schema_migrations")
            }
            new_versions = []
            for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
                version = int(sql_file.name.split("_")[0])
                if version in applied:
                    continue
                conn.executescript(sql_file.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                    (version, sql_file.stem, self._utc_now()),
                )
                conn.commit()
                new_versions.append(version)
            return new_versions
        finally:
            conn.close()

    # --- graph-derived state ---------------------------------------------

    def skill(self, skill_id) -> Optional[SkillNode]:
        return self.graph.skills.get(skill_id)

    def checkpoint_for(self, skill_id):
        return next(
            (c for c in self.graph.checkpoints.values() if c.skill_id == skill_id), None
        )

    def verified_count(self, skill_id) -> int:
        """Diagnostic: count of verified-correct attempts. NEVER a mastery gate."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM attempts WHERE skill_id = ? AND verified = 1",
                (skill_id,),
            ).fetchone()
            return int(row["n"])
        finally:
            conn.close()

    def mastered(self, skill_id) -> bool:
        """Mastery from persisted checkpoint evidence.

        Fail closed: a single checkpoint pass NEVER grants mastery. Mastery
        requires a passing kind='checkpoint' AND a passing kind='confirmation'
        on a strictly later UTC date (separate checkpoint identities).
        Practice (correct, hinted or unaided) is diagnostics only.
        """
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT kind, passed, score, submitted_date FROM checkpoints"
                " WHERE skill_id = ? AND status = 'submitted' AND passed = 1",
                (skill_id,),
            ).fetchall()
        finally:
            conn.close()
        return cp.mastered_from_evidence([dict(r) for r in rows])

    def unmet_prerequisites(self, skill_id) -> list:
        skill = self.skill(skill_id)
        if skill is None or not skill.prerequisites:
            return []
        return [p for p in skill.prerequisites if not self.mastered(p)]

    def lock_reason(self, skill_id) -> Optional[str]:
        """None when eligible; else 'pending' | 'locked' | 'unknown'."""
        skill = self.skill(skill_id)
        if skill is None:
            return "unknown"
        if skill.status != "playable":
            return "pending"
        if self.unmet_prerequisites(skill_id):
            return "locked"
        return None

    def is_eligible(self, skill_id) -> bool:
        return self.lock_reason(skill_id) is None

    def eligible_skill_ids(self) -> list:
        return [sid for sid, skill in self.graph.skills.items()
                if skill.status == "playable" and self.is_eligible(sid)]

    # --- attempts ---------------------------------------------------------

    def create_attempt(self, skill_id, *, attempt_kind=ATTEMPT_KIND_PRACTICE) -> dict:
        """Issue a fresh private-answer variant. Seed is server-generated.

        ``attempt_kind`` is ``'practice'`` (default) or ``'review'``. Practice
        attempts are the ordinary path; review attempts are dedicated due
        review attempts and are the only kind that may move a review schedule.
        """
        if attempt_kind not in (ATTEMPT_KIND_PRACTICE, ATTEMPT_KIND_REVIEW):
            raise ValueError(f"unknown attempt kind {attempt_kind!r}")
        skill = self.skill(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)
        if skill.status != "playable":
            raise SkillUnavailableError(
                "pending", f"skill {skill_id!r} is not playable yet"
            )
        unmet = self.unmet_prerequisites(skill_id)
        if unmet:
            raise SkillUnavailableError(
                "locked",
                f"skill {skill_id!r} is locked until prerequisite(s) mastered: {', '.join(unmet)}",
            )
        spec = skill.exercise_spec
        if spec is None:
            # Graph validation guarantees playable skills carry a spec.
            raise StoreError(f"playable skill {skill_id!r} has no exercise spec")
        seed = secrets.randbelow(MAX_SEED)
        question = attach_skill(generate_question(spec, seed), skill_id)
        attempt_id = f"att_{secrets.token_hex(12)}"
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO attempts (id, skill_id, kind, prompt, answer_kind,"
                    " answer_value, seed, status, hint_level, assistance, parsed,"
                    " correct, verified, graded, message, created_at, updated_at, submitted_at,"
                    " attempt_kind)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (attempt_id, skill_id, question.kind, question.prompt,
                     question.answer.kind, question.answer.value, seed,
                     STATUS_IN_PROGRESS, 0, "none", None, None, 0, 0, None,
                     now, now, None, attempt_kind),
                )
        finally:
            conn.close()
        created = self.get_attempt(attempt_id)
        if created is None:
            raise StoreError(f"attempt {attempt_id!r} missing after insert")
        return created

    def get_attempt(self, attempt_id) -> Optional[dict]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def require_attempt(self, attempt_id) -> dict:
        attempt = self.get_attempt(attempt_id)
        if attempt is None:
            raise AttemptNotFoundError(attempt_id)
        return attempt

    def stats(self, skill_id) -> dict:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS started,"
                " SUM(CASE WHEN status = 'submitted' THEN 1 ELSE 0 END) AS submitted,"
                " SUM(CASE WHEN graded = 1 THEN 1 ELSE 0 END) AS graded,"
                " SUM(CASE WHEN verified = 1 THEN 1 ELSE 0 END) AS verified,"
                " SUM(CASE WHEN status = 'in_progress' THEN 1 ELSE 0 END) AS in_progress"
                " FROM attempts WHERE skill_id = ?",
                (skill_id,),
            ).fetchone()
            return {
                "started": int(row["started"]),
                "submitted": int(row["submitted"] or 0),
                "graded": int(row["graded"] or 0),
                "verified": int(row["verified"] or 0),
                "in_progress": int(row["in_progress"] or 0),
            }
        finally:
            conn.close()

    # --- review schedules (F2d-2) ─────────────────────────────────────

    @staticmethod
    def _schedule_from_row(row) -> ReviewSchedule:
        return ReviewSchedule(
            skill_id=row["skill_id"],
            interval_index=int(row["interval_index"]),
            due_date=row["due_date"],
            last_evidence_utc=row["last_evidence_utc"],
            last_kind=row["last_kind"],
        )

    def _seed_schedule_in_conn(self, conn, skill_id, now) -> bool:
        """Seed a first review for a playable skill with passing evidence.

        Idempotent: returns False (without writing) when the skill is not
        playable, has no passing checkpoint/confirmation evidence, or already
        has a schedule. Seeded reviews are due tomorrow (UTC).
        """
        skill = self.skill(skill_id)
        if skill is None or skill.status != "playable":
            return False
        pass_row = conn.execute(
            "SELECT 1 FROM checkpoints WHERE skill_id = ? AND status = 'submitted' AND passed = 1",
            (skill_id,),
        ).fetchone()
        if pass_row is None:
            return False
        existing = conn.execute(
            "SELECT 1 FROM review_schedules WHERE skill_id = ?",
            (skill_id,),
        ).fetchone()
        if existing is not None:
            return False
        dt = require_utc(now, what="now")
        due = (dt.date() + timedelta(days=1)).isoformat()
        conn.execute(
            "INSERT INTO review_schedules (skill_id, interval_index, due_date,"
            " last_evidence_utc, last_kind, seeded_at)"
            " VALUES (?, 0, ?, NULL, NULL, ?)",
            (skill_id, due, format_utc(dt)),
        )
        return True

    def ensure_review_schedules(self) -> list:
        """Seed schedules for every playable skill with passing evidence.

        Deterministic, idempotent backfill: seeds are due tomorrow (UTC) and
        are only created when no schedule already exists.
        """
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                rows = conn.execute(
                    "SELECT DISTINCT skill_id FROM checkpoints"
                    " WHERE status = 'submitted' AND passed = 1"
                ).fetchall()
                created = []
                for row in rows:
                    if self._seed_schedule_in_conn(conn, row["skill_id"], now):
                        created.append(row["skill_id"])
                return created
        finally:
            conn.close()

    def review_schedule(self, skill_id) -> Optional[ReviewSchedule]:
        """The persisted schedule for a skill, if any (None = never seeded)."""
        self.ensure_review_schedules()
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT skill_id, interval_index, due_date, last_evidence_utc, last_kind"
                " FROM review_schedules WHERE skill_id = ?",
                (skill_id,),
            ).fetchone()
            return self._schedule_from_row(row) if row is not None else None
        finally:
            conn.close()

    def due_reviews(self) -> list:
        """Due reviews for the injected clock (due_date <= today).

        Mastered skills are included — reviewing a mastered skill does not
        revoke mastery. Eligibility is reported per entry; ordering is stable
        by (due_date, skill_id).
        """
        self.ensure_review_schedules()
        now = self._utc_now()
        today = require_utc(now, what="now").date().isoformat()
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT skill_id, interval_index, due_date, last_evidence_utc, last_kind"
                " FROM review_schedules WHERE due_date <= ?"
                " ORDER BY due_date, skill_id",
                (today,),
            ).fetchall()
        finally:
            conn.close()
        out = []
        for r in rows:
            skill_id = r["skill_id"]
            lock_reason = self.lock_reason(skill_id)
            out.append({
                "skill_id": skill_id,
                "due_date": r["due_date"],
                "interval_index": int(r["interval_index"]),
                "mastered": bool(self.mastered(skill_id)),
                "eligible": lock_reason is None,
                "lock_reason": lock_reason,
                "last_kind": r["last_kind"],
                "reason": "due_for_review",
            })
        return out

    def plan_daily(self, capacity_minutes=DEFAULT_CAPACITY_MINUTES):
        """Budgeted due-review selection for the injected clock.

        Mastered skills are included as due reviews (mastery is never revoked
        by a review). Locked/pending skills are excluded.
        """
        self.ensure_review_schedules()
        now = self._utc_now()
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT skill_id, due_date FROM review_schedules"
            ).fetchall()
        finally:
            conn.close()
        candidates = []
        for row in rows:
            skill_id = row["skill_id"]
            skill = self.skill(skill_id)
            if skill is None or skill.status != "playable":
                continue
            lock_reason = self.lock_reason(skill_id)
            candidates.append(PlanCandidate(
                skill_id=skill_id,
                due_date=row["due_date"],
                minutes=REVIEW_SLOT_MINUTES,
                eligible=lock_reason is None,
                mastered=bool(self.mastered(skill_id)),
            ))
        return plan_daily(
            candidates, now, capacity_minutes, include_mastered=True,
        )

    def daily_plan(self, capacity_minutes=DEFAULT_DAILY_PLAN_CAPACITY_MINUTES):
        """Time-budgeted daily plan for the injected clock.

        Pure policy over persisted state: the four stages (theory / practice /
        corrections / exit) are allocated the budget exactly; due reviews are
        budgeted inside the practice block (exit is never pushed out) and
        excess reviews are explicitly deferred. Only playable, eligible
        skills are used. Mastered skills stay due (mastery is never revoked);
        locked/pending due skills are surfaced as blocked, never offered an
        action.
        """
        self.ensure_review_schedules()
        now = self._utc_now()
        eligible = [
            sid
            for sid, skill in self.graph.skills.items()
            if skill.status == "playable" and self.is_eligible(sid)
        ]
        candidates = []
        for entry in self.due_reviews():
            candidates.append(DueReviewCandidate(
                skill_id=entry["skill_id"],
                due_date=entry["due_date"],
                eligible=entry["eligible"],
                mastered=entry["mastered"],
                lock_reason=entry["lock_reason"],
            ))
        return build_daily_plan(
            now,
            capacity_minutes,
            eligible_skills=eligible,
            due_reviews=candidates,
            include_mastered=True,
        )

    def record_hint(self, attempt_id) -> dict:
        """Persist the next progressive hint level when help is revealed.

        ``assistance`` changes only here — i.e. only when the learner actually
        receives a hint; a plain GET or a failed reveal never changes it.
        Returns the updated attempt row.
        """
        attempt = self.require_attempt(attempt_id)
        if attempt["status"] == STATUS_SUBMITTED:
            raise AttemptSubmittedError(f"attempt {attempt_id!r} is already submitted")
        if attempt["hint_level"] >= MAX_HINT_LEVEL:
            raise AttemptNotFoundError(
                f"attempt {attempt_id!r} has used all hint levels"
            )
        new_level = attempt["hint_level"] + 1
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE attempts SET hint_level = ?, assistance = 'hint', updated_at = ?"
                    " WHERE id = ? AND status = 'in_progress'",
                    (new_level, now, attempt_id),
                )
                if cursor.rowcount != 1:
                    # cannot update in_progress anymore (e.g. race) — do NOT
                    # claim the help was revealed
                    raise AttemptSubmittedError(f"attempt {attempt_id!r} is not in progress")
        finally:
            conn.close()
        return self.require_attempt(attempt_id)

    def submit_attempt(self, attempt_id, raw_answer) -> dict:
        """Grade once, atomically. Returns the persisted attempt dict.

        Raises AttemptSubmittedError if already submitted (grading is one-shot).
        Raises ValueError for a non-string / empty answer.
        """
        attempt = self.require_attempt(attempt_id)
        if attempt.get("attempt_kind", ATTEMPT_KIND_PRACTICE) != ATTEMPT_KIND_PRACTICE:
            raise WrongAttemptKindError(
                f"attempt {attempt_id!r} is a review attempt; submit it via the review route"
            )
        if not isinstance(raw_answer, str) or not raw_answer.strip():
            raise ValueError("answer must be a non-empty string")
        spec = AnswerSpec(
            kind=attempt["answer_kind"],
            value=attempt["answer_value"],
            intent=ANSWER_INTENT_FOR_FAMILY.get(attempt.get("kind")),
        )
        result = grade_answer_spec(spec, raw_answer)
        # Wrong vs unverified: a parseable answer is GRADED (graded=1) whether
        # it is right or wrong. verified=1 only when parsed AND correct.
        # Unparseable is *unverified*: graded=0, verified=0.
        graded = 1 if result.parsed is not None else 0
        verified = 1 if (result.correct and result.parsed is not None) else 0
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE attempts SET status = 'submitted', parsed = ?, correct = ?, verified = ?,"
                    "  graded = ?, message = ?, updated_at = ?, submitted_at = ?"
                    "  WHERE id = ? AND status = 'in_progress'",
                    (
                        str(result.parsed) if result.parsed is not None else None,
                        1 if result.correct else 0,
                        verified,
                        graded,
                        result.message,
                        now,
                        now,
                        attempt_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise AttemptSubmittedError(
                        f"attempt {attempt_id!r} is already submitted"
                    )
        finally:
            conn.close()
        return self.require_attempt(attempt_id)

    # --- beginner placement diagnostic (F2g) ──────────────────────────────

    def start_diagnostic(self, kind="start") -> dict:
        """Create a fresh placement run with fresh server-side questions.

        Explicit actions ("Try placement" / "Reassess") map to the kind
        parameter. Never grants mastery, seeds a review, or unlocks a
        skill — placement evidence only.
        """
        if kind not in DIAGNOSTIC_KINDS:
            raise ValueError(f"unknown diagnostic kind {kind!r}")
        run_id = f"diag_{secrets.token_hex(12)}"
        questions = generate_questions(self.graph)
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO diagnostic_runs (id, kind, status, created_at, started_at, completed_at)"
                    " VALUES (?, ?, 'in_progress', ?, ?, NULL)",
                    (run_id, kind, now, now),
                )
                conn.executemany(
                    "INSERT INTO diagnostic_questions (run_id, position, skill_id, tier,"
                    " tier_name, family, prompt, answer_value, seed, correct, graded,"
                    " verified, created_at, submitted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 0, ?, NULL)",
                    [
                        (
                            run_id, q["position"], q["skill_id"], q["tier"], q["tier_name"],
                            q["family"], q["prompt"], q["answer_value"], q["seed"], now,
                        )
                        for q in questions
                    ],
                )
        finally:
            conn.close()
        return self.diagnostic(run_id)

    def diagnostic(self, run_id) -> Optional[dict]:
        """The persisted run with its (private) questions, or None."""
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM diagnostic_runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                return None
            rows = conn.execute(
                "SELECT * FROM diagnostic_questions WHERE run_id = ? ORDER BY position",
                (run_id,),
            ).fetchall()
            return {"run": dict(row), "questions": [dict(r) for r in rows]}
        finally:
            conn.close()

    def latest_diagnostic(self) -> Optional[dict]:
        """The most recently started run, or None."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id FROM diagnostic_runs ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        return self.diagnostic(row["id"])

    def answer_diagnostic_question(self, run_id, raw_answer) -> dict:
        """Grade exactly one question — the current step — one-shot."""
        if not isinstance(raw_answer, str) or not raw_answer.strip():
            raise ValueError("answer must be a non-empty string")
        raw = self.diagnostic(run_id)
        if raw is None:
            raise DiagnosticNotFoundError(run_id)
        questions = raw["questions"]
        pos = current_position(questions, self.graph)
        if pos is None:
            raise DiagnosticClosedError(
                f"diagnostic {run_id!r} is already completed"
            )
        question = next(q for q in questions if int(q["position"]) == pos)
        spec = AnswerSpec(kind="integer", value=question["answer_value"])
        result = grade_answer_spec(spec, raw_answer)
        graded = 1 if result.parsed is not None else 0
        verified = 1 if (result.correct and result.parsed is not None) else 0
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE diagnostic_questions SET correct = ?, graded = ?, verified = ?, submitted_at = ?"
                    " WHERE run_id = ? AND position = ? AND submitted_at IS NULL",
                    (
                        1 if result.correct else 0,
                        graded,
                        verified,
                        now,
                        run_id,
                        pos,
                    ),
                )
                if cursor.rowcount != 1:
                    raise DiagnosticAnsweredError(
                        f"diagnostic {run_id!r} question {pos} is already submitted"
                    )
                rows = conn.execute(
                    "SELECT * FROM diagnostic_questions WHERE run_id = ? ORDER BY position",
                    (run_id,),
                ).fetchall()
                if current_position([dict(r) for r in rows], self.graph) is None:
                    conn.execute(
                        "UPDATE diagnostic_runs SET status = 'completed', completed_at = ?"
                        " WHERE id = ? AND status = 'in_progress'",
                        (now, run_id),
                    )
        finally:
            conn.close()
        return self.diagnostic(run_id)

    # --- review attempts (F2d-2) ──────────────────────────────────────────

    def start_review(self, skill_id) -> dict:
        """Start a dedicated due-review attempt.

        Same prerequisite gate as practice (skill exists, playable, unlocked).
        Only skills with a persisted schedule that is due (due_date <= today)
        may be started; everything else raises StoreError subclasses.
        """
        # Gate first: same prerequisites as practice (exists, playable, unlocked).
        self._check_checkpoint_prerequisites(skill_id)
        self.ensure_review_schedules()
        row = self.review_schedule_row(skill_id)
        if row is None:
            raise ReviewNotDueError(
                f"skill {skill_id!r} has no review schedule (no passing checkpoint evidence)"
            )
        now = self._utc_now()
        today = require_utc(now, what="now").date().isoformat()
        if row["due_date"] > today:
            raise ReviewNotDueError(
                f"skill {skill_id!r} is not due (due {row['due_date']})"
            )
        attempt = self.create_attempt(skill_id, attempt_kind=ATTEMPT_KIND_REVIEW)
        return attempt

    def review_schedule_row(self, skill_id) -> Optional[dict]:
        """The raw persisted schedule row for a skill, if any."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM review_schedules WHERE skill_id = ?", (skill_id,)
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def submit_review(self, attempt_id, raw_answer) -> dict:
        """Grade once, atomically, and advance the review schedule in the same
        transaction as the attempt grade.

        Raises AttemptNotFoundError (unknown), AttemptSubmittedError
        (already submitted), WrongAttemptKindError (not a review attempt),
        ValueError (malformed answer), ReviewNotDueError (no schedule).
        """
        attempt = self.require_attempt(attempt_id)
        if attempt.get("attempt_kind", ATTEMPT_KIND_PRACTICE) != ATTEMPT_KIND_REVIEW:
            raise WrongAttemptKindError(
                f"attempt {attempt_id!r} is not a review attempt"
            )
        if not isinstance(raw_answer, str) or not raw_answer.strip():
            raise ValueError("answer must be a non-empty string")
        if attempt["status"] == STATUS_SUBMITTED:
            raise AttemptSubmittedError(f"attempt {attempt_id!r} is already submitted")
        spec = AnswerSpec(
            kind=attempt["answer_kind"],
            value=attempt["answer_value"],
            intent=ANSWER_INTENT_FOR_FAMILY.get(attempt.get("kind")),
        )
        result = grade_answer_spec(spec, raw_answer)
        graded = 1 if result.parsed is not None else 0
        verified = 1 if (result.correct and result.parsed is not None) else 0
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE attempts SET status = 'submitted', parsed = ?, correct = ?, verified = ?,"
                    "  graded = ?, message = ?, updated_at = ?, submitted_at = ?"
                    "  WHERE id = ? AND status = 'in_progress'",
                    (
                        str(result.parsed) if result.parsed is not None else None,
                        1 if result.correct else 0,
                        verified,
                        graded,
                        result.message,
                        now,
                        now,
                        attempt_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise AttemptSubmittedError(
                        f"attempt {attempt_id!r} is already submitted"
                    )
                # Atomic schedule update: apply evidence and persist it in the
                # same transaction as the attempt grade.
                skill_id = attempt["skill_id"]
                sched_row = conn.execute(
                    "SELECT skill_id, interval_index, due_date, last_evidence_utc, last_kind"
                    " FROM review_schedules WHERE skill_id = ?",
                    (skill_id,),
                ).fetchone()
                if sched_row is None:
                    raise ReviewNotDueError(
                        f"no review schedule for skill {skill_id!r}"
                    )
                current = self._schedule_from_row(sched_row)
                if verified == 1:
                    if attempt["assistance"] == "hint":
                        kind = EVIDENCE_HINTED
                    else:
                        kind = EVIDENCE_INDEPENDENT_CORRECT
                elif graded == 1:
                    kind = EVIDENCE_WRONG
                else:
                    kind = EVIDENCE_UNVERIFIED
                new = apply_evidence(current, kind, now)
                conn.execute(
                    "UPDATE review_schedules SET interval_index = ?, due_date = ?,"
                    " last_evidence_utc = ?, last_kind = ? WHERE skill_id = ?",
                    (new.interval_index, new.due_date, new.last_evidence_utc,
                     new.last_kind, skill_id),
                )
        finally:
            conn.close()
        return self.require_attempt(attempt_id)

    # --- checkpoints ──────────────────────────────────────────────────────

    def _check_checkpoint_prerequisites(self, skill_id) -> SkillNode:
        """Same prerequisites as practice: skill exists, playable, unlocked."""
        skill = self.skill(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)
        if skill.status != "playable":
            raise SkillUnavailableError(
                "pending", f"skill {skill_id!r} is not playable yet"
            )
        unmet = self.unmet_prerequisites(skill_id)
        if unmet:
            raise SkillUnavailableError(
                "locked",
                f"skill {skill_id!r} is locked until prerequisite(s) mastered: {', '.join(unmet)}",
            )
        if skill.exercise_spec is None:
            raise StoreError(f"playable skill {skill_id!r} has no exercise spec")
        return skill

    def _passing_checkpoint_rows(self, skill_id) -> list:
        """Passing, kind='checkpoint' rows for a skill (evidence to confirm)."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM checkpoints WHERE skill_id = ? AND kind = 'checkpoint'"
                " AND status = 'submitted' AND passed = 1",
                (skill_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def _passing_checkpoint_prompts(self, skill_id) -> list:
        """Prompts from every passing checkpoint for a skill (to be disallowed)."""
        prompts = []
        for row in self._passing_checkpoint_rows(skill_id):
            if not row.get("id"):
                continue
            for q in self.checkpoint_questions(row["id"]):
                if q.get("prompt"):
                    prompts.append(q["prompt"])
        return prompts

    def start_checkpoint(self, skill_id, kind="checkpoint"):
        """Start a fresh, persistent checkpoint for an eligible skill.

        Kind 'checkpoint' is the first assessment; kind 'confirmation' is a
        fresh confirmation required before unlocking (a separate checkpoint
        identity, refused without a prior passing checkpoint, and refused
        until the UTC date is strictly later than the passing checkpoint's
        submitted date — confirmation prefetch is not allowed).
        """
        skill = self._check_checkpoint_prerequisites(skill_id)
        if kind not in cp.CHECKPOINT_KINDS:
            raise ValueError(f"unknown checkpoint kind {kind!r}")
        if kind == "confirmation":
            passing = self._passing_checkpoint_rows(skill_id)
            if not passing:
                raise CheckpointUnavailableError(
                    f"skill {skill_id!r} has no passing checkpoint to confirm"
                )
            today = cp.submitted_date_from(self._utc_now())
            latest = max(r.get("submitted_date") or "" for r in passing)
            if not today or not latest or today <= latest:
                raise CheckpointUnavailableError(
                    f"skill {skill_id!r}: confirmation must start on a later UTC date "
                    f"than the passing checkpoint (submitted {latest or 'unknown'})"
                )
        spec = skill.exercise_spec
        min_correct = 8
        assert spec is not None  # _check_checkpoint_prerequisites guarantees this
        try:
            questions = cp.generate_checkpoint_questions(
                spec,
                total=10,
                confirmation=(kind == "confirmation"),
                blocked_prompts=(
                    self._passing_checkpoint_prompts(skill_id)
                    if kind == "confirmation" else None
                ),
            )
        except cp.CheckpointGenerationError as exc:
            raise CheckpointGenerationError(str(exc)) from exc
        checkpoint_id = f"ck_{secrets.token_hex(12)}"
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO checkpoints (id, skill_id, kind, status, min_correct,"
                    " total, created_at, submitted_at, submitted_date)"
                    " VALUES (?, ?, ?, 'in_progress', ?, ?, ?, NULL, NULL)",
                    (checkpoint_id, skill_id, kind, min_correct, len(questions), now),
                )
                conn.executemany(
                    "INSERT INTO checkpoint_questions (checkpoint_id, position, kind,"
                    " prompt, answer_value, seed, application)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (checkpoint_id, q["position"], q["kind"], q["prompt"],
                         q["answer_value"], q["seed"], 1 if q["application"] else 0)
                        for q in questions
                    ],
                )
        finally:
            conn.close()
        return self.get_checkpoint(checkpoint_id)

    def get_checkpoint(self, checkpoint_id):
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM checkpoints WHERE id = ?", (checkpoint_id,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def checkpoint_questions(self, checkpoint_id) -> list:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM checkpoint_questions WHERE checkpoint_id = ? ORDER BY position",
                (checkpoint_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def checkpoint_private(self, checkpoint_id) -> list:
        """Private view (tests / server internals). Never leaves the API."""
        if self.get_checkpoint(checkpoint_id) is None:
            return []
        return self.checkpoint_questions(checkpoint_id)

    def submit_checkpoint(self, checkpoint_id, answers) -> dict:
        """Grade once, atomically (one-shot). Answers in position order.

        Raises CheckpointNotFoundError (unknown), CheckpointSubmittedError
        (already submitted), ValueError (malformed answers).
        """
        checkpoint = self.get_checkpoint(checkpoint_id)
        if checkpoint is None:
            raise CheckpointNotFoundError(checkpoint_id)
        if not isinstance(answers, list):
            raise ValueError("answers must be a list of answer strings")
        questions = self.checkpoint_questions(checkpoint_id)
        if len(answers) != len(questions):
            raise ValueError(
                f"answers must be {len(questions)} entries (one per question), got {len(answers)}"
            )
        for i, a in enumerate(answers):
            if not isinstance(a, str):
                raise ValueError(f"answers[{i}] must be a string")
        if checkpoint["status"] == "submitted":
            raise CheckpointSubmittedError(f"checkpoint {checkpoint_id!r} is already submitted")
        result = cp.evaluate_checkpoint(questions, answers, checkpoint["min_correct"])
        now = self._utc_now()
        submitted_date = cp.submitted_date_from(now)
        conn = self._connect()
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE checkpoints SET status = 'submitted', passed = ?, score = ?,"
                    " application_correct = ?, submitted_at = ?, submitted_date = ?"
                    " WHERE id = ? AND status = 'in_progress'",
                    (
                        1 if result["passed"] else 0,
                        result["score"],
                        1 if result["application_correct"] else 0,
                        now,
                        submitted_date,
                        checkpoint_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise CheckpointSubmittedError(
                        f"checkpoint {checkpoint_id!r} is already submitted"
                    )
                if result["passed"]:
                    # Seed the skill's first review (due tomorrow) atomically
                    # with the passing submission; idempotent.
                    self._seed_schedule_in_conn(conn, checkpoint["skill_id"], now)
        finally:
            conn.close()
        updated = self.get_checkpoint(checkpoint_id)
        updated["per_question"] = result["per_question"]
        updated["mastered"] = self.mastered(checkpoint["skill_id"])
        return updated

    # --- timed study sessions (DAILY-02A) ---------------------------------

    def open_session_row(self) -> Optional[dict]:
        """The current open (in_progress) session row, or None."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM study_sessions WHERE status = ?"
                " ORDER BY rowid DESC LIMIT 1",
                (SESSION_STATUS_IN_PROGRESS,),
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def latest_session_row(self) -> Optional[dict]:
        """The most recently started session row (open or completed), or None."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM study_sessions ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def all_sessions(self) -> list:
        """Every persisted session row, oldest first."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM study_sessions ORDER BY rowid"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def _session_by_id(self, session_id) -> Optional[dict]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM study_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def _require_open_session_in_conn(self, conn, session_id, expected_revision) -> dict:
        """The identity-guarded open-session row, or a refusal.

        Every mutate after start must address the session it was issued for:
        a stale tab holding session A and revision 1 must never land on the
        fresh session B that shares that revision. Raises
        SessionNotFoundError for an unknown id, SessionCompletedError for a
        row that is not in_progress, or StaleRevisionError on a mismatch —
        and never mutates anything.
        """
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError(f"session_id must be a non-empty string, got {session_id!r}")
        row = conn.execute(
            "SELECT * FROM study_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            raise SessionNotFoundError(f"unknown study session {session_id!r}")
        row = dict(row)
        if row["status"] != SESSION_STATUS_IN_PROGRESS:
            raise SessionCompletedError(
                f"study session {row['id']!r} is already {row['status']}"
            )
        self._check_expected_revision(row, expected_revision)
        return row

    @staticmethod
    def _check_expected_revision(row, expected) -> None:
        """Expected-revision guard: the client must act on the revision it saw."""
        if not isinstance(expected, int) or isinstance(expected, bool):
            raise ValueError(f"expected revision must be an integer, got {expected!r}")
        if expected != int(row["revision"]):
            raise StaleRevisionError(
                f"stale revision: expected {expected}, current is {int(row['revision'])}"
            )

    def _require_eligible_for_exit(self, row) -> None:
        """The learning skill must be live at the server clock to enter exit."""
        skill_id = row.get("learning_skill_id")
        if not skill_id:
            raise NoEligibleSkillError("session has no eligible learning skill")
        reason = self.lock_reason(skill_id)
        if reason is not None:
            raise NoEligibleSkillError(
                f"session learning skill {skill_id!r} is not eligible ({reason})"
            )
        skill = self.skill(skill_id)
        if skill is None or skill.exercise_spec is None:
            raise NoEligibleSkillError(
                f"session learning skill {skill_id!r} has no exercise spec"
            )

    def _ensure_exit_question_in_conn(self, conn, row, now) -> dict:
        """Fresh, one-time, server-issued exit question for an exit-stage session.

        Issued exactly once per session — a pending question is never re-issued
        and is never re-used by another session. Does NOT bump the revision;
        it is an artifact of the session's state, not a new transition.
        """
        skill_id = row.get("learning_skill_id")
        skill = self.skill(skill_id) if skill_id else None
        if skill is None or skill.exercise_spec is None:
            raise NoEligibleSkillError(
                f"session has no eligible learning skill ({skill_id!r})"
            )
        existing = conn.execute(
            "SELECT * FROM session_exit_questions WHERE session_id = ?",
            (row["id"],),
        ).fetchone()
        if existing is not None:
            return dict(existing)
        seed = secrets.randbelow(MAX_SEED)
        question = attach_skill(generate_question(skill.exercise_spec, seed), skill_id)
        question_id = f"exit_{secrets.token_hex(12)}"
        conn.execute(
            "INSERT INTO session_exit_questions (session_id, id, skill_id, kind, prompt,"
            " answer_kind, answer_value, seed, status, correct, graded, verified,"
            " parsed, message, created_at, submitted_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 0, NULL, NULL, ?, NULL)",
            (
                row["id"], question_id, skill_id, question.kind, question.prompt,
                question.answer.kind, question.answer.value, question.seed,
                EXIT_STATUS_PENDING, now,
            ),
        )
        return dict(conn.execute(
            "SELECT * FROM session_exit_questions WHERE session_id = ?",
            (row["id"],),
        ).fetchone())

    def _require_usable_open_row(self, row) -> dict:
        """Refuse to start over a no-usable-target open row (legacy evidence)."""
        if not row.get("learning_skill_id"):
            raise NoEligibleSkillError(
                f"existing open session {row['id']!r} has no eligible learning skill "
                "(pre-fix legacy row) — refusing to start a new session; the row is "
                "preserved as evidence, never deleted"
            )
        return row

    def start_session(self, capacity_minutes=DEFAULT_DAILY_PLAN_CAPACITY_MINUTES) -> dict:
        """Start the day's study session — idempotently.

        Fails closed on an empty target: when the daily plan proposes no
        eligible learning skill, no row is created — a session with no skill
        could never reach the exit stage and would be permanently
        unfinishable. An existing open row is the authoritative one; when that
        row is unusable (no learning skill, e.g. a legacy row predating this
        guard) the start is refused with a clear error and the row is kept as
        evidence, never deleted.

        The check-and-insert is serialized with BEGIN IMMEDIATE, so two
        concurrent starts yield the same ID with exactly one open row — a
        partial unique index enforces the same invariant at the database.

        Returns the open session row. A second call never creates a second
        session: the existing open session is returned unchanged (a different
        budget argument is ignored — the snapshot is immutable).
        """
        plan = self.daily_plan(capacity_minutes=capacity_minutes)
        if not plan.learning_skill_id:
            raise NoEligibleSkillError(
                "daily plan has no eligible learning skill — cannot start a study session"
            )
        snapshot = build_snapshot(plan)
        now = self._utc_now()
        conn = self._connect()
        committed = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM study_sessions WHERE status = ?"
                " ORDER BY rowid DESC LIMIT 1",
                (SESSION_STATUS_IN_PROGRESS,),
            ).fetchone()
            if existing is not None:
                row = dict(existing)
                conn.execute("COMMIT")
                committed = True
                return self._require_usable_open_row(row)
            session_id = f"sess_{secrets.token_hex(12)}"
            try:
                conn.execute(
                    "INSERT INTO study_sessions (id, status, date, capacity_minutes,"
                    " learning_skill_id, plan_json, current_stage, revision,"
                    " active_seconds, paused_at, created_at, last_event_at, completed_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        session_id, SESSION_STATUS_IN_PROGRESS, plan.date,
                        plan.capacity_minutes, plan.learning_skill_id,
                        snapshot_json(snapshot), "theory", 1, 0, None, now, now, None,
                    ),
                )
                conn.execute("COMMIT")
                committed = True
            except sqlite3.IntegrityError:
                # Lost the race against a concurrent starter — the winner's
                # row is now the open one. Re-read and return it.
                conn.execute("ROLLBACK")
                row = conn.execute(
                    "SELECT * FROM study_sessions WHERE status = ?"
                    " ORDER BY rowid DESC LIMIT 1",
                    (SESSION_STATUS_IN_PROGRESS,),
                ).fetchone()
                if row is None:
                    raise NoEligibleSkillError("concurrently started session disappeared")
                return self._require_usable_open_row(dict(row))
            return self._session_by_id(session_id)
        finally:
            if not committed:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            conn.close()

    def pause_session(self, session_id, expected_revision) -> dict:
        """Pause the session. Idempotent no-op when already paused.

        Active time accrues for the window since the last event (bounded by the
        idle cap); paused wall-clock never counts. The exit question is never
        deleted or re-issued by a pause — it is preserved exactly as issued.
        """
        conn = self._connect()
        committed = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = self._require_open_session_in_conn(conn, session_id, expected_revision)
            if row["paused_at"] is not None:
                conn.execute("COMMIT")
                committed = True
                return row
            now = self._utc_now()
            elapsed, new_last = accrual(row["last_event_at"], now)
            new_active = int(row["active_seconds"]) + elapsed
            cursor = conn.execute(
                "UPDATE study_sessions SET paused_at = ?, active_seconds = ?,"
                " last_event_at = ?, revision = ?"
                " WHERE id = ? AND status = ? AND revision = ?",
                (
                    now, new_active, new_last, int(row["revision"]) + 1,
                    row["id"], SESSION_STATUS_IN_PROGRESS, int(row["revision"]),
                ),
            )
            if cursor.rowcount != 1:
                raise StaleRevisionError("session state changed before the pause could land")
            conn.execute("COMMIT")
            committed = True
        finally:
            if not committed:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            conn.close()
        return self._session_by_id(session_id)

    def resume_session(self, session_id, expected_revision) -> dict:
        """Resume the session. Idempotent no-op when already active.

        The paused wall-clock never accrues; the window since the resume event
        is what counts from here.
        """
        conn = self._connect()
        committed = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = self._require_open_session_in_conn(conn, session_id, expected_revision)
            if row["paused_at"] is None:
                conn.execute("COMMIT")
                committed = True
                return row
            now = self._utc_now()
            cursor = conn.execute(
                "UPDATE study_sessions SET paused_at = NULL, last_event_at = ?,"
                " revision = ?"
                " WHERE id = ? AND status = ? AND revision = ?",
                (
                    now, int(row["revision"]) + 1,
                    row["id"], SESSION_STATUS_IN_PROGRESS, int(row["revision"]),
                ),
            )
            if cursor.rowcount != 1:
                raise StaleRevisionError("session state changed before the resume could land")
            conn.execute("COMMIT")
            committed = True
        finally:
            if not committed:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            conn.close()
        return self._session_by_id(session_id)

    def advance_session(self, session_id, expected_revision) -> dict:
        """Advance the session to the next plan stage.

        Re-checks the learning skill at the server clock when entering the exit
        stage; the exit question is issued in the same transaction. Advancing
        past the terminal stage is refused. Revision must match the caller's
        view or a StaleRevisionError is raised — no state changes on failure.
        """
        conn = self._connect()
        committed = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = self._require_open_session_in_conn(conn, session_id, expected_revision)
            current = row["current_stage"]
            next_ = next_stage(current)
            if next_ is None:
                raise SessionStageError("cannot advance past the exit stage")
            if next_ == FINAL_STAGE:
                self._require_eligible_for_exit(row)
            now = self._utc_now()
            paused = row["paused_at"] is not None
            if paused:
                # Paused wall-clock never accrues: the transition is a navigation
                # event, not active work. The clock is held until resume.
                elapsed = 0
                new_last = format_utc(require_utc(row["last_event_at"], what="last_event_at"))
            else:
                elapsed, new_last = accrual(row["last_event_at"], now)
            new_active = int(row["active_seconds"]) + elapsed
            cursor = conn.execute(
                "UPDATE study_sessions SET current_stage = ?, active_seconds = ?,"
                " last_event_at = ?, revision = ?"
                " WHERE id = ? AND status = ? AND revision = ?",
                (
                    next_, new_active, new_last, int(row["revision"]) + 1,
                    row["id"], SESSION_STATUS_IN_PROGRESS, int(row["revision"]),
                ),
            )
            if cursor.rowcount != 1:
                raise StaleRevisionError("session state changed before the advance could land")
            if next_ == FINAL_STAGE:
                self._ensure_exit_question_in_conn(conn, row, now)
            conn.execute("COMMIT")
            committed = True
        finally:
            if not committed:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            conn.close()
        return self._session_by_id(session_id)

    def exit_question_row(self) -> Optional[dict]:
        """The open session's exit question, or None (not at exit / no question).

        Lazily issues the one-time exit question when the session is in the
        exit stage and none exists yet — the same get-or-issue invariant the
        advance path enforces, so the exit view is never empty.
        """
        row = self.open_session_row()
        if row is None or row["current_stage"] != FINAL_STAGE:
            return None
        now = self._utc_now()
        conn = self._connect()
        try:
            with conn:
                return self._ensure_exit_question_in_conn(conn, row, now)
        finally:
            conn.close()

    def exit_question_for(self, session_id) -> Optional[dict]:
        """Read-only fetch of a session's exit question row (no issue, no bump)."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM session_exit_questions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def submit_exit_question(self, session_id, expected_revision, raw_answer) -> dict:
        """Grade the session's one-time exit question, then complete the session.

        One-shot: a submitted question is immutable. The exit question is the
        only artifact graded here — previous checkpoints/reviews are untouched.

        A paused session cannot be completed: pausing must never let the
        learner slip past the guard. The question is preserved as-is and the
        resume path is the documented way back.
        """
        if not isinstance(raw_answer, str) or not raw_answer.strip():
            raise ValueError("answer must be a non-empty string")
        conn = self._connect()
        committed = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = self._require_open_session_in_conn(conn, session_id, expected_revision)
            if row["current_stage"] != FINAL_STAGE:
                raise SessionStageError(
                    "the session has not reached the exit stage"
                )
            if row["paused_at"] is not None:
                raise SessionPausedError(
                    "the session is paused — resume it before submitting the exit question"
                )
            now = self._utc_now()
            question = self._ensure_exit_question_in_conn(conn, row, now)
            if question["status"] == EXIT_STATUS_SUBMITTED:
                raise SessionCompletedError(
                    "the exit question has already been submitted"
                )
            spec = AnswerSpec(
                kind=question["answer_kind"],
                value=question["answer_value"],
                intent=ANSWER_INTENT_FOR_FAMILY.get(question["kind"]),
            )
            result = grade_answer_spec(spec, raw_answer)
            graded = 1 if result.parsed is not None else 0
            verified = 1 if (result.correct and result.parsed is not None) else 0
            elapsed, new_last = accrual(row["last_event_at"], now)
            new_active = int(row["active_seconds"]) + elapsed
            cursor = conn.execute(
                "UPDATE session_exit_questions SET status = ?, correct = ?,"
                " graded = ?, verified = ?, parsed = ?, message = ?, submitted_at = ?"
                " WHERE session_id = ? AND status = ?",
                (
                    EXIT_STATUS_SUBMITTED,
                    1 if result.correct else 0,
                    graded,
                    verified,
                    str(result.parsed) if result.parsed is not None else None,
                    result.message,
                    now,
                    row["id"],
                    EXIT_STATUS_PENDING,
                ),
            )
            if cursor.rowcount != 1:
                raise SessionCompletedError(
                    "the exit question has already been submitted"
                )
            cursor = conn.execute(
                "UPDATE study_sessions SET status = ?, last_event_at = ?,"
                " active_seconds = ?, revision = ?, completed_at = ?"
                " WHERE id = ? AND status = ? AND revision = ?",
                (
                    SESSION_STATUS_COMPLETED, new_last, new_active,
                    int(row["revision"]) + 1, now,
                    row["id"], SESSION_STATUS_IN_PROGRESS, int(row["revision"]),
                ),
            )
            if cursor.rowcount != 1:
                raise StaleRevisionError("session state changed before the exit submission could land")
            conn.execute("COMMIT")
            committed = True
        finally:
            if not committed:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            conn.close()
        return self._session_by_id(session_id)


    # --- mistake repair: bounded recent mistakes + fresh retries ----------

    def recent_practice_mistakes(self) -> list:
        """The graded-incorrect practice mistakes a retry may legitimately target.

        Only practice attempts on playable skills are kept: submitted, graded,
        wrong, and with a concrete parsed answer. Review attempts, unsubmitted
        rows, correct rows, unparseable rows and rows on non-playable (pending)
        skills are all excluded. The list is ordered most-recent-first
        (deterministic: ties broken by id descending); the API layer bounds
        it for display and reports the full untruncated count alongside it.
        """
        conn = self._connect()
        try:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM attempts"
                    " WHERE status = 'submitted' AND graded = 1 AND correct = 0"
                    "   AND attempt_kind = 'practice'"
                ).fetchall()
            ]
        finally:
            conn.close()
        kept = []
        for row in rows:
            skill = self.skill(row["skill_id"])
            if skill is None or skill.status != "playable":
                continue
            kept.append(row)
        return remediation.select_mistakes(kept, limit=None)

    def start_retry_attempt(self, attempt_id) -> dict:
        """Start a fresh practice attempt for a real graded-incorrect practice mistake.

        Guards: the attempt must exist, be a practice row (not a review row),
        be a submitted graded-incorrect mistake (never a correct/hinted-verified
        row), and be on a skill still eligible for practice. The fresh prompt
        must differ from the failed prompt; generation is bounded and, when the
        generator has no distinct prompt available (small/degenerate space), a
        RetryGenerationError is raised instead of silently reusing the old one.
        """
        attempt = self.require_attempt(attempt_id)
        if attempt.get("attempt_kind") != ATTEMPT_KIND_PRACTICE:
            raise WrongAttemptKindError(
                f"attempt {attempt_id!r} is a {attempt.get('attempt_kind')!r} attempt; "
                "retries only start from practice mistakes"
            )
        if attempt["status"] != STATUS_SUBMITTED:
            raise remediation.NotWrongPracticeAttemptError(
                f"attempt {attempt_id!r} is not submitted yet"
            )
        if not (int(attempt.get("graded") or 0) == 1 and int(attempt.get("correct") or 0) == 0):
            raise remediation.NotWrongPracticeAttemptError(
                f"attempt {attempt_id!r} is not a graded-incorrect practice mistake"
            )
        skill_id = attempt["skill_id"]
        skill = self.skill(skill_id)
        if skill is None:
            raise SkillNotFoundError(skill_id)
        if skill.status != "playable":
            raise SkillUnavailableError(
                "pending", f"skill {skill_id!r} is not playable yet"
            )
        unmet = self.unmet_prerequisites(skill_id)
        if unmet:
            raise SkillUnavailableError(
                "locked",
                f"skill {skill_id!r} is locked until prerequisite(s) mastered: {', '.join(unmet)}",
            )
        spec = skill.exercise_spec
        if spec is None:
            raise StoreError(f"playable skill {skill_id!r} has no exercise spec")
        failed_prompt = attempt["prompt"]
        now = self._utc_now()
        for _ in range(remediation.RETRY_MAX_GENERATION_ATTEMPTS):
            seed = secrets.randbelow(MAX_SEED)
            question = attach_skill(generate_question(spec, seed), skill_id)
            if question.prompt == failed_prompt:
                continue
            attempt_id_new = f"att_{secrets.token_hex(12)}"
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        "INSERT INTO attempts (id, skill_id, kind, prompt, answer_kind,"
                        " answer_value, seed, status, hint_level, assistance, parsed,"
                        " correct, verified, graded, message, created_at, updated_at, submitted_at,"
                        " attempt_kind)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (attempt_id_new, skill_id, question.kind, question.prompt,
                         question.answer.kind, question.answer.value, seed,
                         STATUS_IN_PROGRESS, 0, "none", None, None, 0, 0, None,
                         now, now, None, ATTEMPT_KIND_PRACTICE),
                    )
            finally:
                conn.close()
            created = self.get_attempt(attempt_id_new)
            if created is None:
                raise StoreError(f"retry attempt {attempt_id_new!r} missing after insert")
            return created
        raise remediation.RetryGenerationError(
            f"could not generate a distinct prompt for {skill_id!r} within "
            f"{remediation.RETRY_MAX_GENERATION_ATTEMPTS} attempts; the generator "
            "space for this skill appears degenerate"
        )

    def all_rows(self) -> list:
        conn = self._connect()
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM attempts ORDER BY created_at")]
        finally:
            conn.close()
