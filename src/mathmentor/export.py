"""Human-readable, private-safe JSON export of learner progress.

The command line is::

    python -m mathmentor.export --source PATH --destination PATH

It reads an existing MathMentor SQLite database **read-only** (via a single
consistent read snapshot) and publishes a versioned, UTF-8, UTF-8-compatible
JSON document of the learner-facing progress data. The export is NOT a
backup: no binary copy, no rows are rewritten, the source is never modified.

Safety contract:
* the source is opened **read-only** and never modified — the same
  validation and read-only posture as ``mathmentor.backup``;
* the source is validated before anything is published: it must be a
  MathMentor database — a SQLite file with the required tables, a
  ``schema_migrations`` table with no future (unsupported) version, a
  passing ``PRAGMA integrity_check`` and a clean ``PRAGMA foreign_key_check``;
* the export contains only the explicit, documented field allowlist. Private
  keys (the expected answers), generation seeds, pending (unsubmitted) exit /
  checkpoint questions, the learner's expected answers, DB/source paths and
  internal aliases are NEVER included — neither top-level nor nested;
* publication is atomic: the JSON is built in an owned private temporary
  directory next to the destination (exclusively allocated) and published
  with a same-volume no-clobber hardlink — the link is the commit point. An
  existing destination is never overwritten; nothing is published on failure.

Limits: local trusted export only. Not encrypted, not integrity-signed, not a
backup. ``generated_at_utc`` is the wall-clock time the export was built — it
makes two exports of the same database byte-different, which is by design.

Schema range: v5 through v8. The v8 ``learner_notes`` table is deliberately
NOT exported yet — no notes section, no note title/body/id/revision anywhere
in the document — so existing sections and the document format are unchanged.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from .backup import (
    BackupError,
    SQLITE_RE_NAME,
    _normalize_destination,
    _sidecar_names,
    validate_source,
)
from .session import FINAL_STAGE, parse_snapshot
from .diagnostic import evaluate_run as _diagnostic_results
from .checkpoints import mastered_from_evidence

#: The exported document schema, versioned so a future reader can migrate.
EXPORT_SCHEMA = "mathmentor-learner-export"
EXPORT_VERSION = 1

SQLITE_MAGIC_LENGTH = 16


class ExportError(Exception):
    """A safe, user-facing failure. CLI prints this to stderr and exits 1."""


# --- explicit field allowlist ───────────────────────────────────────────────
#
# Every key the export may emit, at any nesting level, is declared here. The
# finished document is walked recursively and any key NOT in this allowlist
# aborts the export (fail closed). Adding a field means adding it here too —
# that is the deliberate friction for leaking private data.

_TOP_LEVEL_KEYS = (
    "schema",
    "version",
    "generated_at_utc",
    "schema_version",
    "summary",
    "attempts",
    "checkpoints",
    "diagnostic_runs",
    "review_schedules",
    "study_sessions",
    "mastery",
)

_SUMMARY_KEYS = (
    "attempts_total",
    "attempts_submitted",
    "attempts_verified",
    "checkpoints_total",
    "checkpoints_submitted",
    "checkpoints_passed",
    "diagnostic_runs_total",
    "diagnostic_runs_completed",
    "review_schedules_total",
    "study_sessions_total",
    "study_sessions_completed",
    "mastered_skills",
)

_ATTEMPT_KEYS = (
    "attempt_id",
    "skill_id",
    "skill_title",
    "kind",
    "attempt_kind",
    "prompt",
    "status",
    "hint_level",
    "assistance",
    "parsed",
    "correct",
    "graded",
    "verified",
    "grading_outcome",
    "message",
    "created_at",
    "submitted_at",
)

_CHECKPOINT_KEYS = (
    "checkpoint_id",
    "skill_id",
    "skill_title",
    "kind",
    "status",
    "min_correct",
    "total",
    "passed",
    "score",
    "application_correct",
    "created_at",
    "submitted_at",
    "submitted_date",
)

_DIAGNOSTIC_RUN_KEYS = (
    "id",
    "kind",
    "status",
    "created_at",
    "started_at",
    "completed_at",
    "submitted_questions",
    "results",
)

_DIAGNOSTIC_QUESTION_KEYS = (
    "position",
    "skill_id",
    "skill_title",
    "tier",
    "tier_name",
    "family",
    "prompt",
    "correct",
    "graded",
    "verified",
    "submitted_at",
)

_DIAGNOSTIC_RESULT_KEYS = (
    "strengths",
    "gaps",
    "partial",
    "not_assessed",
    "per_skill",
    "strength_count",
    "gap_count",
    "not_assessed_count",
    "partial_count",
)

_DIAGNOSTIC_SKILL_EVIDENCE_KEYS = (
    "skill_id",
    "title",
    "outcome",
    "passed_tiers",
    "total_tiers",
    "correct_count",
    "failed_tier",
    "failed_tier_name",
    "reason",
)

_SCHEDULE_KEYS = (
    "skill_id",
    "skill_title",
    "interval_index",
    "due_date",
    "last_evidence_utc",
    "last_kind",
    "seeded_at",
)

_SESSION_STAGE_KEYS = (
    "stage",
    "label",
    "skill_id",
    "skill_title",
    "minutes",
    "action",
    "note",
)

_SESSION_EXIT_KEYS = (
    "stage",
    "label",
    "minutes",
    "note",
    "requires",
)

_SESSION_KEYS = (
    "session_id",
    "status",
    "date",
    "capacity_minutes",
    "learning_skill_id",
    "learning_skill_title",
    "current_stage",
    "current_stage_label",
    "current_stage_minutes",
    "current_stage_action",
    "current_stage_note",
    "revision",
    "active_seconds",
    "paused_at",
    "created_at",
    "last_event_at",
    "completed_at",
    "stages",
    "exit_contract",
    "exit_question",
)

_MASTERY_KEYS = (
    "skill_id",
    "skill_title",
    "mastered",
)

_EXIT_QUESTION_KEYS = (
    "id",
    "session_id",
    "skill_id",
    "skill_title",
    "status",
    "verified",
    "graded",
    "correct",
    "parsed",
    "message",
    "created_at",
    "submitted_at",
)

_PENDING_EXIT_QUESTION_KEYS = ("status",)

_ALLOWED_KEYS = (
    _TOP_LEVEL_KEYS
    + _SUMMARY_KEYS
    + _ATTEMPT_KEYS
    + _CHECKPOINT_KEYS
    + _DIAGNOSTIC_RUN_KEYS
    + _DIAGNOSTIC_QUESTION_KEYS
    + _DIAGNOSTIC_RESULT_KEYS
    + _DIAGNOSTIC_SKILL_EVIDENCE_KEYS
    + _SCHEDULE_KEYS
    + _SESSION_STAGE_KEYS
    + _SESSION_EXIT_KEYS
    + _SESSION_KEYS
    + _MASTERY_KEYS
    + _EXIT_QUESTION_KEYS
    + _PENDING_EXIT_QUESTION_KEYS
)


def _check_keys(node, path="$"):
    """Fail closed if any key anywhere in the document is not allowlisted."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key not in _ALLOWED_KEYS:
                raise ExportError(f"forbidden key {key!r} at {path}")
            _check_keys(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _check_keys(value, f"{path}[{index}]")


# --- low-level helpers ────────────────────────────────────────────────────────

def _utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _bool_or_none(value):
    """Stored flag -> bool | None (None for absent)."""
    if value is None:
        return None
    return bool(value)


def _grading_outcome(row):
    """Human-readable grading outcome for a stored attempt row.

    Never claims correctness for an unparseable answer: an unverified
    (unparseable) attempt is reported as ``unverified``, never as incorrect.
    """
    if row["status"] != "submitted":
        return "not_submitted"
    if not row["graded"]:
        return "unverified"
    if row["verified"]:
        return "verified"
    return "incorrect"


def _sort_attempts(rows):
    return sorted(rows, key=lambda r: (r["created_at"], r["id"]))


def _sort_checkpoints(rows):
    return sorted(rows, key=lambda r: (r["created_at"], r["id"]))


def _sort_runs(rows):
    return sorted(rows, key=lambda r: (r["created_at"], r["id"]))


def _sort_sessions(rows):
    return sorted(rows, key=lambda r: (r["created_at"], r["id"]))


def _sort_schedules(rows):
    return sorted(rows, key=lambda r: r["skill_id"])


def _sort_mastery(rows):
    return sorted(rows, key=lambda r: r["skill_id"])


# --- view builders (field pickers only — no weighting, no reinterpretation) ──

def _title_of(graph, skill_id):
    skill = graph.skills.get(skill_id) if graph is not None else None
    return skill.title if skill is not None else (skill_id if skill_id else None)


def _attempt_view(row, graph):
    return {
        "attempt_id": row["id"],
        "skill_id": row["skill_id"],
        "skill_title": _title_of(graph, row["skill_id"]),
        "kind": row["kind"],
        "attempt_kind": row.get("attempt_kind") or "practice",
        "prompt": row["prompt"],
        "status": row["status"],
        "hint_level": int(row["hint_level"]),
        "assistance": row["assistance"],
        "parsed": row["parsed"],
        "correct": _bool_or_none(row["correct"]),
        "graded": _bool_or_none(row["graded"]),
        "verified": _bool_or_none(row["verified"]),
        "grading_outcome": _grading_outcome(row),
        "message": row["message"],
        "created_at": row["created_at"],
        "submitted_at": row["submitted_at"],
    }


def _checkpoint_view(row, graph):
    return {
        "checkpoint_id": row["id"],
        "skill_id": row["skill_id"],
        "skill_title": _title_of(graph, row["skill_id"]),
        "kind": row["kind"],
        "status": row["status"],
        "min_correct": int(row["min_correct"]),
        "total": int(row["total"]),
        "passed": _bool_or_none(row["passed"]),
        "score": int(row["score"]) if row["score"] is not None else None,
        "application_correct": _bool_or_none(row["application_correct"]),
        "created_at": row["created_at"],
        "submitted_at": row["submitted_at"],
        "submitted_date": row["submitted_date"],
    }


def _diagnostic_run_view(run, questions, graph):
    submitted = [q for q in questions if q["correct"] is not None]
    results = _diagnostic_results(graph, questions)
    questions_sorted = sorted(submitted, key=lambda q: int(q["position"]))
    return {
        "id": run["id"],
        "kind": run["kind"],
        "status": run["status"],
        "created_at": run["created_at"],
        "started_at": run["started_at"],
        "completed_at": run["completed_at"],
        "submitted_questions": [
            {
                "position": int(q["position"]),
                "skill_id": q["skill_id"],
                "skill_title": _title_of(graph, q["skill_id"]),
                "tier": int(q["tier"]),
                "tier_name": q["tier_name"],
                "family": q["family"],
                "prompt": q["prompt"],
                "correct": _bool_or_none(q["correct"]),
                "graded": _bool_or_none(q["graded"]),
                "verified": _bool_or_none(q["verified"]),
                "submitted_at": q["submitted_at"],
            }
            for q in questions_sorted
        ],
        "results": results,
    }


def _schedule_view(row, graph):
    return {
        "skill_id": row["skill_id"],
        "skill_title": _title_of(graph, row["skill_id"]),
        "interval_index": int(row["interval_index"]),
        "due_date": row["due_date"],
        "last_evidence_utc": row["last_evidence_utc"],
        "last_kind": row["last_kind"],
        "seeded_at": row["seeded_at"],
    }


def _session_view(row, graph):
    try:
        snapshot = parse_snapshot(row["plan_json"])
    except ValueError as exc:
        raise ExportError(
            f"session {row['id']!r} has an unreadable plan snapshot: {exc}"
        ) from exc
    stages_view = []
    for stage in snapshot["stages"]:
        stages_view.append(
            {
                "stage": stage["stage"],
                "label": stage["label"],
                "skill_id": stage.get("skill_id"),
                "skill_title": _title_of(graph, stage.get("skill_id")),
                "minutes": int(stage["minutes"]),
                "action": stage.get("action"),
                "note": stage.get("note"),
            }
        )
    current = row["current_stage"]
    current_stage_view = next(
        (s for s in snapshot["stages"] if s["stage"] == current), None
    )
    exit_contract = None
    if current == FINAL_STAGE:
        exit_stage = next(
            (s for s in snapshot["stages"] if s["stage"] == FINAL_STAGE), None
        )
        if exit_stage is not None:
            exit_contract = {
                "stage": exit_stage["stage"],
                "label": exit_stage["label"],
                "minutes": int(exit_stage["minutes"]),
                "note": exit_stage.get("note"),
                "requires": "graded_exit_question",
            }
    return {
        "session_id": row["id"],
        "status": row["status"],
        "date": row["date"],
        "capacity_minutes": int(row["capacity_minutes"]),
        "learning_skill_id": row["learning_skill_id"],
        "learning_skill_title": _title_of(graph, row["learning_skill_id"]),
        "current_stage": current,
        "current_stage_label": current_stage_view["label"] if current_stage_view else None,
        "current_stage_minutes": int(current_stage_view["minutes"]) if current_stage_view else None,
        "current_stage_action": current_stage_view.get("action") if current_stage_view else None,
        "current_stage_note": current_stage_view.get("note") if current_stage_view else None,
        "revision": int(row["revision"]),
        "active_seconds": int(row["active_seconds"]),
        "paused_at": row["paused_at"],
        "created_at": row["created_at"],
        "last_event_at": row["last_event_at"],
        "completed_at": row["completed_at"],
        "stages": stages_view,
        "exit_contract": exit_contract,
        "exit_question": None,  # filled in by the caller (needs the exit row)
    }


def _exit_question_view(row, graph):
    """Pending exit questions are withheld (no prompt, no content). A session
    at the exit stage always carries an exit_question entry — it is either a
    bare status marker (pending) or the graded outcome (submitted)."""
    if row["status"] != "submitted":
        return {"status": "pending"}
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "skill_id": row["skill_id"],
        "skill_title": _title_of(graph, row["skill_id"]),
        "status": row["status"],
        "verified": _bool_or_none(row["verified"]),
        "graded": _bool_or_none(row["graded"]),
        "correct": _bool_or_none(row["correct"]),
        "parsed": row["parsed"],
        "message": row["message"],
        "created_at": row["created_at"],
        "submitted_at": row["submitted_at"],
    }


# --- graph (best effort; titles degrade gracefully) ──────────────────────────

class _FallbackGraph:
    """Shim used when the curriculum graph cannot be loaded. Titles fall back
    to raw skill ids; the export never fails over cosmetics."""

    def __init__(self):
        self.skills = {}


def _load_graph():
    try:
        from .manifest import load_default_graph

        return load_default_graph()
    except Exception:
        return _FallbackGraph()


# --- single consistent read snapshot ─────────────────────────────────────────

def _open_readonly(source):
    uri = f"{source.as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        raise ExportError(f"cannot open source database: {source} ({exc})") from exc
    # A single explicit read transaction so every query in the export sees the
    # same snapshot — none of the sections may read from a later commit.
    conn.execute("BEGIN")
    return conn


def _fetch(conn, version):
    """Read every supported learner-facing table once, inside the transaction.

    v6+ tables (``study_sessions`` / ``session_exit_questions``) are queried
    only when the source schema carries them — a valid v5 database has neither
    table, and querying them would abort the export. Missing tables are
    reported as empty sections (v5 predates timed sessions by definition).
    """
    attempts = conn.execute(
        "SELECT * FROM attempts ORDER BY created_at, id"
    ).fetchall()
    checkpoints = conn.execute(
        "SELECT * FROM checkpoints ORDER BY created_at, id"
    ).fetchall()
    schedules = conn.execute(
        "SELECT * FROM review_schedules ORDER BY skill_id"
    ).fetchall()
    diagnostic_runs = conn.execute(
        "SELECT * FROM diagnostic_runs ORDER BY created_at, id"
    ).fetchall()
    diagnostic_questions = conn.execute(
        "SELECT * FROM diagnostic_questions ORDER BY run_id, position"
    ).fetchall()
    if int(version) >= 6:
        sessions = conn.execute(
            "SELECT * FROM study_sessions ORDER BY created_at, id"
        ).fetchall()
        exit_questions = conn.execute(
            "SELECT * FROM session_exit_questions ORDER BY session_id"
        ).fetchall()
    else:
        sessions = []
        exit_questions = []
    return {
        "attempts": [dict(r) for r in attempts],
        "checkpoints": [dict(r) for r in checkpoints],
        "review_schedules": [dict(r) for r in schedules],
        "diagnostic_runs": [dict(r) for r in diagnostic_runs],
        "diagnostic_questions": [dict(r) for r in diagnostic_questions],
        "study_sessions": [dict(r) for r in sessions],
        "session_exit_questions": [dict(r) for r in exit_questions],
    }


# --- the export builder ───────────────────────────────────────────────────────

def build_export(source):
    """Build the JSON-able dict for ``source`` (read-only).

    Raises ``ExportError`` (or ``BackupError`` from the shared validator).
    """
    source = Path(source).expanduser().resolve()
    if not source.exists():
        raise ExportError(f"source does not exist: {source}")
    # Shared, reviewed validation: supported MathMentor DB, read-only,
    # fail closed on corrupt/future/foreign-key-violating sources.
    try:
        facts = validate_source(source)
    except BackupError as exc:
        raise ExportError(str(exc)) from exc

    # Supported range: v5+ only. The exporter queries v3 (checkpoints), v4
    # (review_schedules) and v5 (diagnostic tables) feature tables unconditionally,
    # so lower schema versions are refused here — before any query or publish —
    # rather than failing inside a section. Each v5 table is therefore required;
    # future versions (v9+) are still refused by validate_source above.
    #
    # v8 (NOTES-03) adds the learner_notes table; that table is deliberately
    # NOT exported yet: no notes section is emitted and no note title, body,
    # id or revision appears anywhere in the document. The exported document
    # format is unchanged from v5..v7.
    version = int(facts["version"])
    if version < 5:
        raise ExportError(
            f"unsupported source schema version ({version}; this build supports 5-8): {source}"
        )

    graph = _load_graph()
    conn = _open_readonly(source)
    try:
        try:
            data = _fetch(conn, facts["version"])
        finally:
            conn.commit()
            conn.close()
    except sqlite3.Error as exc:
        raise ExportError(f"cannot read source database: {source} ({exc})") from exc

    attempts = data["attempts"]
    checkpoints = data["checkpoints"]
    schedules = data["review_schedules"]
    runs = data["diagnostic_runs"]
    questions = data["diagnostic_questions"]
    sessions = data["study_sessions"]
    exit_rows = {row["session_id"]: row for row in data["session_exit_questions"]}

    # group diagnostic questions by run
    questions_by_run: dict[str, list] = {}
    for q in questions:
        questions_by_run.setdefault(q["run_id"], []).append(q)

    # mastery per skill that has checkpoint evidence
    mastery_rows = []
    for skill_id in sorted({r["skill_id"] for r in checkpoints}):
        mastery_rows.append(
            {
                "skill_id": skill_id,
                "skill_title": _title_of(graph, skill_id),
                "mastered": mastered_from_evidence(
                    [r for r in checkpoints
                     if r["skill_id"] == skill_id
                     and r["status"] == "submitted"
                     and r["passed"] == 1]
                ),
            }
        )

    # skills with no checkpoint evidence but with other activity also get a
    # mastery row (false) so a human sees the skill was never mastered
    other_skill_ids = sorted(
        {r["skill_id"] for r in attempts}
        | {r["skill_id"] for r in schedules}
        | {q["skill_id"] for q in questions}
        | {r["learning_skill_id"] for r in sessions if r["learning_skill_id"]}
        | {r["skill_id"] for r in exit_rows.values()}
    )
    mastered_ids = {row["skill_id"] for row in mastery_rows}
    for skill_id in other_skill_ids:
        if skill_id in mastered_ids:
            continue
        mastery_rows.append(
            {"skill_id": skill_id, "skill_title": _title_of(graph, skill_id), "mastered": False}
        )
    mastery_rows = _sort_mastery(mastery_rows)

    # sessions (with exit questions attached)
    session_views = []
    for row in _sort_sessions(sessions):
        view = _session_view(row, graph)
        exit_row = exit_rows.get(row["id"])
        if row["current_stage"] == FINAL_STAGE:
            if exit_row is not None:
                view["exit_question"] = _exit_question_view(exit_row, graph)
            else:
                # Exit stage reached with no exit question row yet: the
                # question is issued by the server when the learner is at the
                # exit stage, so this state cannot occur in normal operation;
                # report it as pending rather than fabricating a question.
                view["exit_question"] = {"status": "pending"}
        else:
            view["exit_question"] = None
        session_views.append(view)

    document = {
        "schema": EXPORT_SCHEMA,
        "version": EXPORT_VERSION,
        "generated_at_utc": _utc_now(),
        "schema_version": int(facts["version"]),
        "summary": {
            "attempts_total": len(attempts),
            "attempts_submitted": sum(1 for a in attempts if a["status"] == "submitted"),
            "attempts_verified": sum(1 for a in attempts if a["verified"] == 1),
            "checkpoints_total": len(checkpoints),
            "checkpoints_submitted": sum(1 for c in checkpoints if c["status"] == "submitted"),
            "checkpoints_passed": sum(1 for c in checkpoints if c["passed"] == 1),
            "diagnostic_runs_total": len(runs),
            "diagnostic_runs_completed": sum(1 for r in runs if r["status"] == "completed"),
            "review_schedules_total": len(schedules),
            "study_sessions_total": len(sessions),
            "study_sessions_completed": sum(1 for s in sessions if s["status"] == "completed"),
            "mastered_skills": sum(1 for m in mastery_rows if m["mastered"]),
        },
        "attempts": [_attempt_view(a, graph) for a in _sort_attempts(attempts)],
        "checkpoints": [_checkpoint_view(c, graph) for c in _sort_checkpoints(checkpoints)],
        "diagnostic_runs": [
            _diagnostic_run_view(r, questions_by_run.get(r["id"], []), graph)
            for r in _sort_runs(runs)
        ],
        "review_schedules": [_schedule_view(s, graph) for s in _sort_schedules(schedules)],
        "study_sessions": session_views,
        "mastery": mastery_rows,
    }

    # fail closed on any key not in the documented allowlist
    _check_keys(document)

    return document


# --- no-clobber atomic publish ────────────────────────────────────────────────

def _remove_owned_temp(temp):
    tmpdir = temp.parent
    for path in (temp, *_sidecar_names(temp)):
        try:
            path.unlink()
        except OSError:
            pass
    try:
        tmpdir.rmdir()
    except OSError:
        pass


def _check_destination_free(dest):
    for path in [dest, *_sidecar_names(dest)]:
        if os.path.lexists(str(path)):
            raise ExportError(f"destination already exists (or its sidecar does): {path}")


def _allocate_temp(dest):
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExportError(f"cannot create destination parent directory {dest.parent}: {exc}") from exc
    tmpdir = None
    for _ in range(10):
        candidate = dest.parent / (
            ".tmp-%s-%s" % (
                SQLITE_RE_NAME.sub("_", dest.name),
                f"{os.getpid()}-{random.randint(0, 1_000_000)}",
            )
        )
        try:
            candidate.mkdir(exist_ok=False)
        except FileExistsError:
            continue
        except OSError as exc:
            raise ExportError(f"cannot create temp directory in {dest.parent}: {exc}") from exc
        tmpdir = candidate
        break
    if tmpdir is None:
        raise ExportError(f"could not allocate a unique temp directory in {dest.parent}")
    temp = tmpdir / dest.name
    try:
        fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except OSError as exc:
        _remove_owned_temp(temp)
        raise ExportError(f"cannot create temp file in {tmpdir}: {exc}") from exc
    try:
        os.close(fd)
    except OSError as exc:
        _remove_owned_temp(temp)
        raise ExportError(f"cannot create temp file in {tmpdir}: {exc}") from exc
    return temp


def _publish_no_clobber(temp, destination):
    _check_destination_free(destination)
    try:
        os.link(temp, destination)
    except FileExistsError as exc:
        raise ExportError(f"destination appeared or already exists: {destination}") from exc
    except OSError as exc:
        raise ExportError(f"no-clobber publish unsupported or failed for {destination}: {exc}") from exc
    _remove_owned_temp(temp)  # best-effort; the published artifact is untouched
    return destination


def export(source, destination):
    """Export ``source`` to ``destination`` — a NEW JSON file.

    Refuses to overwrite ``destination`` or anything at its sidecars, and
    refuses if the destination is the source. On any failure nothing is
    published (no partial artifact) and the source is untouched.
    """
    source = Path(source).expanduser().resolve()
    destination = _normalize_destination(destination)
    if destination == source:
        raise ExportError(f"destination must not be the source (alias): {destination}")
    _check_destination_free(destination)
    document = build_export(source)

    temp = _allocate_temp(destination)
    try:
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(document, ensure_ascii=False, indent=2))
            handle.write("\n")
        _publish_no_clobber(temp, destination)
    except ExportError:
        _remove_owned_temp(temp)
        raise
    except (sqlite3.Error, OSError) as exc:
        _remove_owned_temp(temp)
        raise ExportError(f"export failed: {exc}") from exc
    return {
        "source": str(source),
        "destination": str(destination),
        "version": document["schema_version"],
        "summary": document["summary"],
    }


# --- command line ───────────────────────────────────────────────────────────

def _build_arg_parser():
    parser = argparse.ArgumentParser(
        prog="python -m mathmentor.export",
        description="Human-readable, private-safe JSON export of learner progress.",
    )
    parser.add_argument("--source", required=True, metavar="PATH",
                        help="Path to the MathMentor database (read-only source)")
    parser.add_argument("--destination", required=True, metavar="PATH",
                        help="Path for the new JSON export — must not exist")
    return parser


def main(argv=None):
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    try:
        result = export(args.source, args.destination)
    except ExportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"export: {result['destination']}")
    print(f"  source: {result['source']} (schema v{result['version']})")
    s = result["summary"]
    print(f"  attempts={s['attempts_total']} (submitted={s['attempts_submitted']}, verified={s['attempts_verified']})")
    print(f"  checkpoints={s['checkpoints_total']} (passed={s['checkpoints_passed']})")
    print(f"  diagnostic_runs={s['diagnostic_runs_total']} (completed={s['diagnostic_runs_completed']})")
    print(f"  review_schedules={s['review_schedules_total']}, study_sessions={s['study_sessions_total']} (completed={s['study_sessions_completed']})")
    print(f"  mastered_skills={s['mastered_skills']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
