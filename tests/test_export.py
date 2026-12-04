"""Tests for the local, private-safe learner-progress JSON export (DATA-02).

Covers:
* the populated disposable source roundtrip: practice attempt (with hint,
  verified correct), checkpoint + confirmation evidence (mastered), a due
  review schedule advanced by a review attempt, a diagnostic run (2 submitted
  questions, left in_progress), and a completed timed study session with a
  graded exit question — all exported with the exact known facts;
* the CLI (``python -m mathmentor.export``) end-to-end;
* fail-closed validation: corrupt / arbitrary / future-version sources are
  refused and nothing is published;
* privacy: no private key, no seed, no literal expected answer, no source
  path, no unsubmitted exit/checkpoint question — at any nesting level;
* atomic, no-clobber publication: existing destination refused byte-for-byte,
  no partial artifact on failure, source untouched;
* deterministic ordering and stable serialization shape.

The source is always a per-test disposable copy under ``tmp_path`` — the real
learner database (``.scratch/mathmentor.db``) is never touched.
"""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.export import (
    EXPORT_SCHEMA,
    EXPORT_VERSION,
    ExportError,
    build_export,
    export,
)
from mathmentor.store import Store

REPO_ROOT = Path(__file__).resolve().parents[1]


# --- clock fixture ──────────────────────────────────────────────────────────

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
def db_path(tmp_path):
    return tmp_path / "source.db"


@pytest.fixture()
def client(db_path, clock):
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def store(client):
    return client.app.state.store


# --- source population helpers ──────────────────────────────────────────────

def _practice_with_hint(client, store, skill_id="sn.counting"):
    resp = client.post(f"/api/practice/{skill_id}")
    assert resp.status_code == 200, resp.text
    attempt_id = resp.json()["attempt_id"]
    resp = client.post(f"/api/attempts/{attempt_id}/hint")
    assert resp.status_code == 200, resp.text
    attempt = store.get_attempt(attempt_id)
    resp = client.post(
        f"/api/attempts/{attempt_id}/submit",
        json={"answer": attempt["answer_value"]},
    )
    assert resp.status_code == 200, resp.text
    return attempt_id


def _pass_checkpoint(client, store, skill_id="sn.counting", kind="checkpoint"):
    url = f"/api/skills/{skill_id}/checkpoint"
    if kind == "confirmation":
        url += "/confirmation"
    resp = client.post(url)
    assert resp.status_code == 200, resp.text
    checkpoint_id = resp.json()["checkpoint_id"]
    keys = store.checkpoint_private(checkpoint_id)
    assert keys, "checkpoint must carry private keys"
    answers = [q["answer_value"] for q in keys]
    resp = client.post(
        f"/api/checkpoints/{checkpoint_id}/submit",
        json={"answers": answers},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is True, resp.json()
    return checkpoint_id


def _answer_diagnostic_step(client, store, run_id):
    view = client.get(f"/api/diagnostic/{run_id}").json()
    assert view["current"] is not None, view
    q = next(
        q for q in store.diagnostic(run_id)["questions"]
        if int(q["position"]) == int(view["current"]["position"])
    )
    resp = client.post(
        f"/api/diagnostic/{run_id}/answer",
        json={"answer": q["answer_value"]},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _complete_session(client):
    resp = client.post("/api/session/start", json={"capacity_minutes": 60})
    assert resp.status_code == 200, resp.text
    view = resp.json()["session"]
    session_id = view["session_id"]
    # advance theory -> practice -> corrections -> exit
    for rev in (1, 2, 3):
        resp = client.post(
            "/api/session/advance",
            json={"session_id": session_id, "revision": rev},
        )
        assert resp.status_code == 200, resp.text
    row = client.app.state.store.exit_question_row()
    assert row is not None
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 4, "answer": row["answer_value"]},
    )
    assert resp.status_code == 200, resp.text
    return session_id, resp.json()["session"], resp.json()["exit"]


def _populate_source(client, store, clock):
    practice_attempt_id = _practice_with_hint(client, store)

    checkpoint_id = _pass_checkpoint(client, store)

    # fresh confirmation on a later UTC date (required for mastery)
    clock.set("2026-12-03T10:00:00Z")
    confirmation_id = _pass_checkpoint(client, store, kind="confirmation")

    # the seeded schedule (due 2026-12-04) is now due; run a review attempt
    resp = client.post("/api/reviews/sn.counting")
    assert resp.status_code == 200, resp.text
    review_attempt_id = resp.json()["attempt_id"]
    review_attempt = store.get_attempt(review_attempt_id)
    resp = client.post(
        f"/api/reviews/{review_attempt_id}/submit",
        json={"answer": review_attempt["answer_value"]},
    )
    assert resp.status_code == 200, resp.text

    # diagnostic: two submitted questions, left in_progress
    resp = client.post("/api/diagnostic/start", json={"kind": "start"})
    assert resp.status_code == 200, resp.text
    run_id = resp.json()["run"]["id"]
    _answer_diagnostic_step(client, store, run_id)
    _answer_diagnostic_step(client, store, run_id)

    # completed timed session with a verified exit question
    session_id, session_view, exit_view = _complete_session(client)

    return {
        "practice_attempt_id": practice_attempt_id,
        "checkpoint_id": checkpoint_id,
        "confirmation_id": confirmation_id,
        "review_attempt_id": review_attempt_id,
        "diagnostic_run_id": run_id,
        "session_id": session_id,
        "session_view": session_view,
        "exit_view": exit_view,
    }


# --- expected facts ──────────────────────────────────────────────────────────

def _expected_facts(store, ids):
    practice = store.require_attempt(ids["practice_attempt_id"])
    checkpoint = store.get_checkpoint(ids["checkpoint_id"])
    confirmation = store.get_checkpoint(ids["confirmation_id"])
    review = store.get_attempt(ids["review_attempt_id"])
    diagnostic = store.diagnostic(ids["diagnostic_run_id"])
    session = store._session_by_id(ids["session_id"])
    exit_row = store.exit_question_for(ids["session_id"])
    schedule = store.review_schedule("sn.counting")
    return {
        "practice_attempt": {
            "status": practice["status"],
            "hint_level": int(practice["hint_level"]),
            "assistance": practice["assistance"],
            "verified": int(practice["verified"]),
            "graded": int(practice["graded"]),
            "parsed": practice["parsed"],
            "attempt_kind": practice["attempt_kind"],
            "skill_id": practice["skill_id"],
            "grading_outcome": "verified",
        },
        "checkpoint": {
            "kind": checkpoint["kind"],
            "status": checkpoint["status"],
            "passed": int(checkpoint["passed"]),
            "score": int(checkpoint["score"]),
            "submitted_date": checkpoint["submitted_date"],
        },
        "confirmation": {
            "kind": confirmation["kind"],
            "status": confirmation["status"],
            "passed": int(confirmation["passed"]),
            "submitted_date": confirmation["submitted_date"],
        },
        "review_attempt": {
            "attempt_kind": review["attempt_kind"],
            "status": review["status"],
            "verified": int(review["verified"]),
        },
        "schedule": {
            "skill_id": schedule.skill_id,
            "interval_index": int(schedule.interval_index),
            "due_date": schedule.due_date,
            "last_kind": schedule.last_kind,
        },
        "diagnostic": {
            "id": diagnostic["run"]["id"],
            "kind": diagnostic["run"]["kind"],
            "status": diagnostic["run"]["status"],
            "submitted": sum(1 for q in diagnostic["questions"] if q["correct"] is not None),
        },
        "session": {
            "id": session["id"],
            "status": session["status"],
            "date": session["date"],
            "learning_skill_id": session["learning_skill_id"],
            "current_stage": session["current_stage"],
            "revision": int(session["revision"]),
            "completed_at": session["completed_at"],
        },
        "exit": {
            "session_id": exit_row["session_id"],
            "status": exit_row["status"],
            "verified": int(exit_row["verified"]),
            "graded": int(exit_row["graded"]),
            "correct": int(exit_row["correct"]),
            "parsed": exit_row["parsed"],
        },
        "mastered": bool(store.mastered("sn.counting")),
    }


@pytest.fixture()
def populated(client, store, clock, tmp_path):
    ids = _populate_source(client, store, clock)
    source = tmp_path / "source.db"
    expected = _expected_facts(store, ids)
    return {"ids": ids, "expected": expected, "source": source, "clock": clock}


# --- happy path ─────────────────────────────────────────────────────────────

def test_export_matches_known_activity(populated):
    facts = populated["expected"]
    document = build_export(populated["source"])

    assert document["schema"] == EXPORT_SCHEMA
    assert document["version"] == EXPORT_VERSION
    assert document["schema_version"] == 8
    assert isinstance(document["generated_at_utc"], str)

    practice = next(a for a in document["attempts"] if a["attempt_id"] == populated["ids"]["practice_attempt_id"])
    assert practice["status"] == "submitted"
    assert practice["hint_level"] == 1
    assert practice["assistance"] == "hint"
    assert practice["verified"] is True
    assert practice["graded"] is True
    assert practice["grading_outcome"] == "verified"
    assert practice["parsed"] == facts["practice_attempt"]["parsed"]
    assert practice["attempt_kind"] == "practice"
    assert practice["skill_id"] == "sn.counting"

    review = next(a for a in document["attempts"] if a["attempt_id"] == populated["ids"]["review_attempt_id"])
    assert review["attempt_kind"] == "review"
    assert review["verified"] is True
    assert review["grading_outcome"] == "verified"

    checkpoint = next(c for c in document["checkpoints"] if c["checkpoint_id"] == populated["ids"]["checkpoint_id"])
    confirmation = next(c for c in document["checkpoints"] if c["checkpoint_id"] == populated["ids"]["confirmation_id"])
    assert checkpoint["kind"] == "checkpoint"
    assert checkpoint["passed"] is True
    assert checkpoint["score"] == facts["checkpoint"]["score"]
    assert confirmation["kind"] == "confirmation"
    assert confirmation["passed"] is True
    assert confirmation["submitted_date"] > checkpoint["submitted_date"]

    schedule = next(s for s in document["review_schedules"] if s["skill_id"] == "sn.counting")
    assert schedule["skill_id"] == "sn.counting"
    assert schedule["last_kind"] == facts["schedule"]["last_kind"]

    run = next(r for r in document["diagnostic_runs"] if r["id"] == populated["ids"]["diagnostic_run_id"])
    assert run["status"] == "in_progress"
    assert len(run["submitted_questions"]) == facts["diagnostic"]["submitted"]
    assert all(q["submitted_at"] for q in run["submitted_questions"])
    assert run["results"]["strength_count"] + run["results"]["gap_count"] + run["results"]["partial_count"] + run["results"]["not_assessed_count"] == len(run["results"]["per_skill"])

    session = next(s for s in document["study_sessions"] if s["session_id"] == populated["ids"]["session_id"])
    assert session["status"] == "completed"
    assert session["current_stage"] == "exit"
    assert session["revision"] == facts["session"]["revision"]
    assert session["completed_at"] == facts["session"]["completed_at"]
    assert session["learning_skill_id"] == facts["session"]["learning_skill_id"]
    assert session["exit_contract"] is not None
    assert session["exit_contract"]["requires"] == "graded_exit_question"
    assert session["exit_question"] is not None
    assert session["exit_question"]["status"] == "submitted"
    assert session["exit_question"]["verified"] is True
    assert session["exit_question"]["graded"] is True
    assert session["exit_question"]["parsed"] == facts["exit"]["parsed"]

    mastery = next(m for m in document["mastery"] if m["skill_id"] == "sn.counting")
    assert mastery["mastered"] is True

    summary = document["summary"]
    assert summary["attempts_total"] == 2
    assert summary["attempts_submitted"] == 2
    assert summary["attempts_verified"] == 2
    assert summary["checkpoints_total"] == 2
    assert summary["checkpoints_passed"] == 2
    assert summary["review_schedules_total"] == 1
    assert summary["study_sessions_total"] == 1
    assert summary["study_sessions_completed"] == 1
    assert summary["mastered_skills"] == 1


def test_export_excludes_private_values(populated):
    document = build_export(populated["source"])
    rendered = json.dumps(document, ensure_ascii=False)

    # structural guarantees: no sensitive column name appears at any level
    def walk_keys(node, found):
        if isinstance(node, dict):
            for k, v in node.items():
                if k.lower().startswith("answer") or k.lower() in ("seed", "expected_answer", "solution", "expected"):
                    found.append(k)
                walk_keys(v, found)
        elif isinstance(node, list):
            for v in node:
                walk_keys(v, found)

    found = []
    walk_keys(document, found)
    assert found == []

    # no source/DB paths anywhere
    assert str(populated["source"]) not in rendered
    assert str(Path(populated["source"]).resolve()) not in rendered
    assert ".scratch" not in rendered

    # checkpoint entries carry exactly the documented evidence fields —
    # no question prompts, no keys, no seeds
    checkpoint_views = document["checkpoints"]
    assert all(
        set(c) == {
            "checkpoint_id", "skill_id", "skill_title", "kind", "status",
            "min_correct", "total", "passed", "score", "application_correct",
            "created_at", "submitted_at", "submitted_date",
        }
        for c in checkpoint_views
    )


def test_export_excludes_pending_questions_and_unsubmitted_exit(tmp_path, clock, db_path):
    from mathmentor.store import Store

    # direct DB rows: a pending exit question and an in-progress checkpoint
    store = Store(db_path=db_path, clock=clock)

    # fabricate an in-progress checkpoint with private questions
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO checkpoints (id, skill_id, kind, status, min_correct, total, created_at) VALUES ('chk_pending', 'sn.counting', 'checkpoint', 'in_progress', 8, 10, '2026-12-02T09:00:00Z')")
        conn.execute("INSERT INTO checkpoint_questions (checkpoint_id, position, kind, prompt, answer_value, seed) VALUES ('chk_pending', 1, 'count_items', 'Count the dots: ●●●', 'SENTINEL-KEY-1234', 55555)")
        conn.execute("INSERT INTO study_sessions (id, status, date, capacity_minutes, learning_skill_id, plan_json, current_stage, revision, active_seconds, created_at, last_event_at) VALUES ('sess_pending', 'in_progress', '2026-12-02', 60, 'sn.counting', '{\"date\": \"2026-12-02\", \"capacity_minutes\": 60, \"learning_skill_id\": \"sn.counting\", \"eligible_skills\": [\"sn.counting\"], \"stages\": [{\"stage\": \"theory\", \"label\": \"Theory\", \"skill_id\": \"sn.counting\", \"minutes\": 10, \"action\": \"lesson\", \"note\": \"Read the lesson.\"}, {\"stage\": \"practice\", \"label\": \"Practice\", \"skill_id\": \"sn.counting\", \"minutes\": 35, \"action\": \"practice\", \"note\": \"Worked, then guided.\"}, {\"stage\": \"corrections\", \"label\": \"Corrections\", \"skill_id\": \"sn.counting\", \"minutes\": 10, \"action\": null, \"note\": \"Revisit mistakes.\"}, {\"stage\": \"exit\", \"label\": \"Exit\", \"skill_id\": null, \"minutes\": 5, \"action\": null, \"note\": \"Close out.\"}]}', 'exit', 4, 0, '2026-12-02T09:00:00Z', '2026-12-02T09:30:00Z')")
        conn.execute("INSERT INTO session_exit_questions (session_id, id, skill_id, kind, prompt, answer_kind, answer_value, seed, status, created_at) VALUES ('sess_pending', 'exit_pending', 'sn.counting', 'count_items', 'SENTINEL-PROMPT-9876', 'integer', 'SENTINEL-KEY-9876', 55555, 'pending', '2026-12-02T09:30:00Z')")

    document = build_export(db_path)

    rendered = json.dumps(document, ensure_ascii=False)
    assert "SENTINEL" not in rendered

    # the in-progress checkpoint appears with status only (no questions, no keys)
    cp = next(c for c in document["checkpoints"] if c["checkpoint_id"] == "chk_pending")
    assert cp["status"] == "in_progress"
    assert cp["passed"] is None
    assert cp["score"] is None
    assert "questions" not in cp

    # the pending exit question is withheld: no prompt, no ids, no answers
    session = next(s for s in document["study_sessions"] if s["session_id"] == "sess_pending")
    assert session["exit_question"] == {"status": "pending"}


def test_export_never_leaks_private_sentinel_values(tmp_path, clock, db_path):
    """Direct-insert rows with unmistakable private sentinels; the export
    must never carry them — as a key, a value, or anywhere nested."""
    Store(db_path=db_path, clock=clock)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            INSERT INTO attempts (id, skill_id, kind, prompt, answer_kind, answer_value, seed, status, created_at, updated_at, submitted_at)
            VALUES ('att_sentinel', 'sn.counting', 'count_items', 'prompt', 'integer', 'SENTINEL-EXPECTED-111', 98765432101234, 'submitted', '2026-12-02T09:00:00Z', '2026-12-02T09:00:00Z', '2026-12-02T09:00:01Z');
            INSERT INTO checkpoints (id, skill_id, kind, status, min_correct, total, created_at)
            VALUES ('chk_sentinel', 'sn.counting', 'checkpoint', 'in_progress', 8, 10, '2026-12-02T09:00:00Z');
            INSERT INTO checkpoint_questions (checkpoint_id, position, kind, prompt, answer_value, seed)
            VALUES ('chk_sentinel', 1, 'count_items', 'Count the dots.', 'SENTINEL-KEY-222', 98765432101234);
            INSERT INTO diagnostic_runs (id, kind, status, created_at, started_at)
            VALUES ('run_sentinel', 'start', 'in_progress', '2026-12-02T09:00:00Z', '2026-12-02T09:00:00Z');
            INSERT INTO diagnostic_questions (run_id, position, skill_id, tier, tier_name, family, prompt, answer_value, seed, created_at)
            VALUES ('run_sentinel', 1, 'sn.counting', 0, 'easy', 'count_items', 'Count the dots.', 'SENTINEL-DIAG-333', 98765432101234, '2026-12-02T09:00:00Z');
            INSERT INTO study_sessions (id, status, date, capacity_minutes, learning_skill_id, plan_json, current_stage, revision, active_seconds, created_at, last_event_at)
            VALUES ('sess_sentinel', 'completed', '2026-12-02', 60, 'sn.counting', '{"date": "2026-12-02", "capacity_minutes": 60, "learning_skill_id": "sn.counting", "eligible_skills": ["sn.counting"], "stages": [{"stage": "theory", "label": "Theory", "skill_id": "sn.counting", "minutes": 10, "action": "lesson", "note": "Read the lesson."}, {"stage": "practice", "label": "Practice", "skill_id": "sn.counting", "minutes": 35, "action": "practice", "note": "Worked, then guided."}, {"stage": "corrections", "label": "Corrections", "skill_id": "sn.counting", "minutes": 10, "action": null, "note": "Revisit mistakes."}, {"stage": "exit", "label": "Exit", "skill_id": null, "minutes": 5, "action": null, "note": "Close out."}]}', 'exit', 5, 30, '2026-12-02T09:00:00Z', '2026-12-02T09:30:00Z');
            INSERT INTO session_exit_questions (session_id, id, skill_id, kind, prompt, answer_kind, answer_value, seed, status, verified, graded, correct, parsed, submitted_at, created_at)
            VALUES ('sess_sentinel', 'exit_sentinel', 'sn.counting', 'count_items', 'SENTINEL-PROMPT-444', 'integer', 'SENTINEL-KEY-555', 98765432101234, 'submitted', 1, 1, 1, 'SENTINEL-PARSED-666', '2026-12-02T09:30:00Z', '2026-12-02T09:30:00Z');
            """
        )

    document = build_export(db_path)
    rendered = json.dumps(document, ensure_ascii=False)

    assert "SENTINEL-EXPECTED-111" not in rendered
    assert "SENTINEL-KEY-222" not in rendered
    assert "SENTINEL-DIAG-333" not in rendered
    assert "SENTINEL-PROMPT-444" not in rendered
    assert "SENTINEL-KEY-555" not in rendered
    assert "98765432101234" not in rendered  # the unmistakable seed

    # the parsed answer IS learner-facing data and must appear (the learner's
    # own answer, stored as-is) — this is the exception, intentionally
    assert "SENTINEL-PARSED-666" in rendered

    # the checkpoint question is withheld entirely (no questions in the entry)
    cp = next(c for c in document["checkpoints"] if c["checkpoint_id"] == "chk_sentinel")
    assert "questions" not in cp
    assert cp["status"] == "in_progress"

    # the diagnostic question is pending -> withheld
    run = next(r for r in document["diagnostic_runs"] if r["id"] == "run_sentinel")
    assert run["submitted_questions"] == []

    # the exit question is submitted: prompt and key withheld, outcome shown
    session = next(s for s in document["study_sessions"] if s["session_id"] == "sess_sentinel")
    assert session["exit_question"]["status"] == "submitted"
    assert session["exit_question"]["verified"] is True
    assert "prompt" not in session["exit_question"]


def test_export_is_deterministic(populated):
    doc_a = build_export(populated["source"])
    doc_b = build_export(populated["source"])
    # excluding the wall-clock metadata, the two exports are identical
    doc_a.pop("generated_at_utc")
    doc_b.pop("generated_at_utc")
    assert doc_a == doc_b

    # canonical ordering within each section
    assert doc_a["attempts"][0]["created_at"] <= doc_a["attempts"][-1]["created_at"]
    mastery_ids = [m["skill_id"] for m in doc_a["mastery"]]
    assert mastery_ids == sorted(mastery_ids)


def test_export_is_utf8_json_with_documented_envelope(populated, tmp_path):
    destination = tmp_path / "export.json"
    export(populated["source"], destination)
    raw = destination.read_bytes()
    text = raw.decode("utf-8")
    document = json.loads(text)
    assert text.endswith("\n")
    assert document["schema"] == "mathmentor-learner-export"
    assert document["version"] == 1


# --- CLI + no-clobber ───────────────────────────────────────────────────────

def test_cli_export_end_to_end(populated, tmp_path):
    destination = tmp_path / "cli-export.json"
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))

    r = subprocess.run(
        [sys.executable, "-m", "mathmentor.export",
         "--source", str(populated["source"]),
         "--destination", str(destination)],
        capture_output=True, text=True, env=env, cwd=REPO_ROOT,
    )
    assert r.returncode == 0, r.stderr
    assert destination.exists()
    document = json.loads(destination.read_text(encoding="utf-8"))
    assert document["schema"] == EXPORT_SCHEMA
    assert document["summary"]["attempts_total"] == 2


def test_cli_refuses_existing_destination_byte_for_byte(populated, tmp_path):
    destination = tmp_path / "existing.json"
    destination.write_text(json.dumps({"keep_me": True}), encoding="utf-8")
    before = hashlib.sha256(destination.read_bytes()).hexdigest()

    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))
    r = subprocess.run(
        [sys.executable, "-m", "mathmentor.export",
         "--source", str(populated["source"]),
         "--destination", str(destination)],
        capture_output=True, text=True, env=env, cwd=REPO_ROOT,
    )
    assert r.returncode == 1
    assert "error:" in r.stderr
    # existing destination untouched
    after = hashlib.sha256(destination.read_bytes()).hexdigest()
    assert before == after
    assert json.loads(destination.read_text(encoding="utf-8")) == {"keep_me": True}


def test_export_never_overwrites_existing_destination(populated, tmp_path):
    destination = tmp_path / "keep.json"
    destination.write_text("sentinel-existing", encoding="utf-8")
    before = hashlib.sha256(destination.read_bytes()).hexdigest()

    with pytest.raises(ExportError):
        export(populated["source"], destination)

    assert hashlib.sha256(destination.read_bytes()).hexdigest() == before
    assert destination.read_text(encoding="utf-8") == "sentinel-existing"


def test_failed_export_publishes_no_partial_file(populated, tmp_path):
    # point the destination at an unwritable location by making the parent
    # an existing file (allocation fails) — the failing path must publish
    # nothing at the destination
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    destination = blocker / "out.json"

    with pytest.raises(ExportError):
        export(populated["source"], destination)

    assert not (blocker / "out.json").exists()
    # only the blocker file exists in the parent path; nothing else lingers
    assert blocker.read_text(encoding="utf-8") == "not a directory"


def test_failed_export_never_clobbers_a_racing_destination(populated, tmp_path, monkeypatch):
    """A destination created between validation and publish is not overwritten."""
    destination = tmp_path / "racer.json"
    real_link = os.link

    def racy_link(src, dst):
        # simulate a race: create the destination just before the link
        Path(dst).write_text("raced-file", encoding="utf-8")
        return real_link(src, dst)

    monkeypatch.setattr(os, "link", racy_link)
    with pytest.raises(ExportError):
        export(populated["source"], destination)

    assert destination.read_text(encoding="utf-8") == "raced-file"


def test_export_does_not_modify_source(populated, tmp_path):
    source = populated["source"]
    before_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    before_mtime = os.path.getmtime(source)

    destination = tmp_path / "out.json"
    export(source, destination)

    assert hashlib.sha256(source.read_bytes()).hexdigest() == before_hash
    assert os.path.getmtime(source) == before_mtime


# --- validation: corrupt / arbitrary / future sources ────────────────────────

def test_export_refuses_arbitrary_source(tmp_path):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is not a sqlite database at all" * 10)
    with pytest.raises(ExportError):
        build_export(junk)


def test_export_refuses_missing_source(tmp_path):
    with pytest.raises(ExportError):
        build_export(tmp_path / "does-not-exist.db")


def test_export_refuses_future_schema_version(tmp_path, populated):
    destination = tmp_path / "future.db"
    import shutil

    shutil.copy2(populated["source"], destination)
    # rewrite the migrations table to declare a future version
    with sqlite3.connect(destination) as conn:
        conn.execute("DELETE FROM schema_migrations")
        conn.execute("INSERT INTO schema_migrations (version, name, applied_at) VALUES (9, 'future', '2026-12-03T00:00:00Z')")
    with pytest.raises(ExportError):
        build_export(destination)


def test_export_refuses_foreign_key_violator(tmp_path, populated):
    import shutil

    destination = tmp_path / "fk.db"
    shutil.copy2(populated["source"], destination)
    with sqlite3.connect(destination) as conn:
        conn.execute(
            "INSERT INTO checkpoints (id, skill_id, kind, status, min_correct, total, created_at) VALUES ('chk_orphan', 'sn.does-not-exist', 'checkpoint', 'in_progress', 8, 10, '2026-12-02T09:00:00Z')"
        )
        # orphan row against session_exit_questions FK
        conn.execute(
            "INSERT INTO session_exit_questions (session_id, id, skill_id, kind, prompt, answer_kind, answer_value, seed, status, created_at) VALUES ('sess_orphan', 'orphan_exit', 'sn.counting', 'count_items', 'prompt', 'integer', '42', 1, 'pending', '2026-12-02T09:00:00Z')"
        )
    with pytest.raises(ExportError):
        build_export(destination)


def test_export_refuses_alias_destination(populated):
    with pytest.raises(ExportError):
        export(populated["source"], populated["source"])


# --- v5 schema compatibility (DATA-02 closeout) ───────────────────────────────

#: Complete table set of a genuine v5 database (migrations 0001-0005).
_V5_TABLES = {
    "schema_migrations",
    "attempts",
    "checkpoints",
    "checkpoint_questions",
    "review_schedules",
    "diagnostic_runs",
    "diagnostic_questions",
}

#: Named indexes created by migrations 0001-0005. SQLite's implicit
#: ``sqlite_autoindex_*`` entries are derived from the tables and excluded.
_V5_INDEXES = {
    "idx_attempts_skill_id",
    "idx_checkpoints_skill_id",
    "idx_review_schedules_due_date",
    "idx_diagnostic_questions_run",
}


def _downgrade_to_v5(source, destination):
    """Write a disposable, genuinely pre-notebook v5 copy of ``source``.

    v5 predates timed study sessions (v6/v7) and notebook notes (v8), so drop
    the v6 tables (and their indexes) plus the v8 ``learner_notes`` table, and
    delete every migration row from v6 on. The copy must carry only the
    v5-era tables (attempts/checkpoints/review_schedules/diagnostics) and a
    schema_migrations table whose maximum version is 5.
    """
    import shutil

    shutil.copy2(source, destination)
    with sqlite3.connect(destination) as conn:
        conn.execute("DROP TABLE learner_notes")
        conn.execute("DROP TABLE session_exit_questions")
        conn.execute("DROP TABLE study_sessions")
        conn.execute("DELETE FROM schema_migrations WHERE version >= 6")
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master"
                " WHERE type = 'index' AND name NOT LIKE 'sqlite_autoindex_%'"
            )
        }
    # the fixture is only a legitimate v5 source if its schema objects are
    # exactly v5-era: no v6 sessions tables/indexes, no v8 learner_notes
    assert tables == _V5_TABLES
    assert indexes == _V5_INDEXES
    return destination


def test_export_supports_v5_source_with_empty_sessions(tmp_path, populated):
    v5_source = _downgrade_to_v5(populated["source"], tmp_path / "v5.db")
    document = build_export(v5_source)
    assert document["schema_version"] == 5
    assert document["study_sessions"] == []
    assert document["summary"]["study_sessions_total"] == 0
    assert document["summary"]["study_sessions_completed"] == 0
    # v5 sections are fully populated
    assert document["summary"]["attempts_total"] == 2
    assert document["summary"]["checkpoints_total"] == 2
    assert document["summary"]["diagnostic_runs_total"] == 1
    assert document["summary"]["review_schedules_total"] == 1
    assert len(document["attempts"]) == document["summary"]["attempts_total"]


def test_cli_export_of_v5_source(tmp_path, populated):
    v5_source = _downgrade_to_v5(populated["source"], tmp_path / "v5.db")
    destination = tmp_path / "v5-export.json"
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))

    r = subprocess.run(
        [sys.executable, "-m", "mathmentor.export",
         "--source", str(v5_source),
         "--destination", str(destination)],
        capture_output=True, text=True, env=env, cwd=REPO_ROOT,
    )
    assert r.returncode == 0, r.stderr
    assert destination.exists()
    document = json.loads(destination.read_text(encoding="utf-8"))
    assert document["schema_version"] == 5
    assert document["study_sessions"] == []
    assert document["summary"]["study_sessions_total"] == 0


# --- v4 and below: refused cleanly, nothing published ────────────────────────

def _make_v4_source(tmp_path):
    """A genuine minimal v4 source: migrations 0001-0004 applied and recorded,
    exactly the way the server does it (no invented tables)."""
    from mathmentor.store import MIGRATIONS_DIR

    v4_source = tmp_path / "v4.db"
    conn = sqlite3.connect(v4_source)
    try:
        for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            version = int(sql_file.name.split("_")[0])
            if version > 4:
                break
            conn.executescript(sql_file.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (version, sql_file.stem, "2026-12-02T09:00:00Z"),
            )
            conn.commit()
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 4
    finally:
        conn.close()
    return v4_source


def test_export_refuses_v4_source_before_any_query(tmp_path):
    v4_source = _make_v4_source(tmp_path)
    with pytest.raises(ExportError, match="unsupported source schema version"):
        build_export(v4_source)


def test_export_v4_publishes_nothing(tmp_path):
    v4_source = _make_v4_source(tmp_path)
    destination = tmp_path / "v4-export.json"
    with pytest.raises(ExportError, match="unsupported source schema version"):
        export(v4_source, destination)
    assert not destination.exists()
    leftovers = [p for p in tmp_path.iterdir() if p.name not in {"v4.db"}]
    assert leftovers == []
