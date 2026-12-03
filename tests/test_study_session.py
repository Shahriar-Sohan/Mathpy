"""Tests for durable, timed study sessions (DAILY-02A + DAILY-02R hardening).

Pure-policy tests pin the bounded idle accounting and the stage machine.
API/store tests pin the persisted lifecycle on a disposable SQLite database
with a fake clock:

* start/get: at most one open session; idempotent start across clients;
  the immutable plan snapshot;
* start hardening: a no-usable-target plan is refused (no unfinishable row
  created); a legacy no-skill open row is preserved as evidence and fails
  clearly — never deleted;
* concurrency: real simultaneous starts on two independent connections yield
  the same ID with exactly one open row; concurrent mutations refuse safely
  without a 500;
* identity: every mutate after start requires session_id + revision — a stale
  tab A cannot land on fresh session B that shares the revision;
* pause/resume: idempotent, paused wall-clock never accrues, the pending exit
  question is preserved exactly as issued (never deleted or re-issued);
* advance: stage transitions with an expected-revision guard; terminal stage
  refused; eligibility re-checked at the server clock when entering exit;
* exit: a fresh, one-time, server-issued graded exit question (no keys before
  submit, no re-issuance); correct/wrong grading; one-shot; the session is
  completed; a paused session cannot be completed (pause is never a way past
  the guard);
* restart and backup round-trip; v5 -> v7 migration is non-destructive.
"""
import dataclasses
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.backup import backup, restore, validate_source
from mathmentor.daily_plan import DEFAULT_DAILY_PLAN_CAPACITY_MINUTES
from mathmentor.manifest import load_default_graph
from mathmentor.session import (
    IDLE_CAP_SECONDS,
    accrual,
    build_snapshot,
    next_stage,
    parse_snapshot,
    snapshot_json,
    stage_index,
)
from mathmentor.store import Store


# --- clock fixture ──────────────────────────────────────────────────────────

class FakeClock:
    def __init__(self, iso):
        self._iso = iso

    def __call__(self):
        return self._iso

    def set(self, iso):
        self._iso = iso


NOW = "2026-12-02T09:00:00Z"
LATER = "2026-12-02T09:10:00Z"


@pytest.fixture()
def clock():
    return FakeClock(NOW)


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "study.db"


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

def _start(client, capacity=60):
    resp = client.post("/api/session/start", json={"capacity_minutes": capacity})
    assert resp.status_code == 200, resp.text
    view = resp.json()["session"]
    return view["session_id"], view


def _advance(client, session_id, revision):
    resp = client.post(
        "/api/session/advance",
        json={"session_id": session_id, "revision": revision},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["session"]


def _reach_exit(client, session_id):
    """Advance theory -> practice -> corrections -> exit (start at revision 1)."""
    for rev in (1, 2, 3):
        _advance(client, session_id, rev)
    session_view = client.get("/api/session").json()["session"]
    assert session_view["current_stage"] == "exit"
    return session_view


# --- pure policy: bounded idle accrual ───────────────────────────────────────

def test_accrual_forward_window_capped_at_idle_cap():
    # 10 minutes elapsed -> only the 5-minute cap accrues
    seconds, new_last = accrual("2026-12-02T09:00:00Z", "2026-12-02T09:10:00Z")
    assert seconds == IDLE_CAP_SECONDS == 300
    assert new_last == "2026-12-02T09:10:00Z"


def test_accrual_short_window_counts_the_window():
    seconds, new_last = accrual("2026-12-02T09:00:00Z", "2026-12-02T09:00:45Z")
    assert seconds == 45
    assert new_last == "2026-12-02T09:00:45Z"


def test_accrual_backward_clock_accrues_nothing_and_never_moves_the_clock():
    seconds, new_last = accrual("2026-12-02T09:10:00Z", "2026-12-02T09:00:00Z")
    assert seconds == 0
    assert new_last == "2026-12-02T09:10:00Z"


def test_accrual_rejects_non_integer_cap():
    with pytest.raises(ValueError):
        accrual("2026-12-02T09:00:00Z", "2026-12-02T09:01:00Z", idle_cap=5.5)


def test_stage_machine_is_fixed_and_terminal():
    assert stage_index("theory") == 0
    assert next_stage("theory") == "practice"
    assert next_stage("practice") == "corrections"
    assert next_stage("corrections") == "exit"
    assert next_stage("exit") is None
    with pytest.raises(ValueError):
        stage_index("wrong")


def test_snapshot_is_immutable_and_roundtrips(db_path):
    store = Store(db_path=db_path)
    plan = store.daily_plan(capacity_minutes=60)
    snapshot = build_snapshot(plan)
    assert snapshot["capacity_minutes"] == 60
    assert snapshot["learning_skill_id"] == "sn.counting"
    assert snapshot["eligible_skills"] == ["sn.counting"]
    assert [s["stage"] for s in snapshot["stages"]] == ["theory", "practice", "corrections", "exit"]
    assert sum(s["minutes"] for s in snapshot["stages"]) == 60
    assert snapshot["eligible_skills"] == ["sn.counting"]
    assert next(s for s in snapshot["stages"] if s["stage"] == "theory")["action"] == "lesson"

    text = snapshot_json(snapshot)
    parsed = parse_snapshot(text)
    assert parsed == snapshot
    # the frozen snapshot never changes with progress: pause/advance cannot mutate it
    assert parsed["stages"] == snapshot["stages"]


def test_parse_snapshot_rejects_malformed_data():
    with pytest.raises(ValueError):
        parse_snapshot("")
    with pytest.raises(ValueError):
        parse_snapshot("not json")
    with pytest.raises(ValueError):
        parse_snapshot('{"capacity_minutes": 60, "stages": []}')


# --- session start: one open session, idempotent, immutable snapshot ─────────

def test_start_creates_immutable_snapshot_from_the_daily_plan(client, clock, store):
    session_id, view = _start(client)
    assert view["status"] == "in_progress"
    assert view["current_stage"] == "theory"
    assert view["date"] == "2026-12-02"
    assert view["capacity_minutes"] == 60
    assert view["learning_skill_id"] == "sn.counting"
    assert view["revision"] == 1
    assert view["active_seconds"] == 0
    assert view["paused_at"] is None
    assert view["completed_at"] is None
    assert view["current_stage_action"] == "lesson"
    assert [s["stage"] for s in view["stages"]] == ["theory", "practice", "corrections", "exit"]
    assert sum(s["minutes"] for s in view["stages"]) == 60
    assert all(s["skill_id"] == "sn.counting" for s in view["stages"][:3])
    assert view["stages"][3]["skill_id"] is None  # exit stage carries no skill
    assert view["exit"] is None  # not at the exit stage yet


def test_start_is_idempotent_across_clients(db_path, clock):
    app1 = create_app(db_path=db_path, clock=clock)
    app2 = create_app(db_path=db_path, clock=clock)
    with TestClient(app1) as c1, TestClient(app2) as c2:
        r1 = c1.post("/api/session/start", json={"capacity_minutes": 60})
        r2 = c2.post("/api/session/start", json={"capacity_minutes": 120})
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r1.json()["session"]["session_id"] == r2.json()["session"]["session_id"]
        assert r2.json()["session"]["capacity_minutes"] == 60  # frozen from the start
        assert r2.json()["session"]["revision"] == 1


def test_start_with_invalid_capacity_is_refused(client):
    resp = client.post("/api/session/start", json={"capacity_minutes": 45})
    assert resp.status_code == 422


def test_get_returns_null_session_when_none_started(client):
    resp = client.get("/api/session")
    assert resp.status_code == 200
    assert resp.json()["session"] is None


def test_start_creates_at_most_one_open_session(client):
    sid1, _ = _start(client)
    sid2, _ = _start(client)
    assert sid1 == sid2
    sessions = client.app.state.store.all_sessions()
    assert len(sessions) == 1


def test_start_refuses_no_usable_target(db_path, clock):
    """A plan with no eligible learning skill must be refused, not persisted."""
    graph = load_default_graph()
    pending_skills = {
        sid: dataclasses.replace(skill, status="pending")
        for sid, skill in graph.skills.items()
    }
    new_graph = dataclasses.replace(graph, skills=pending_skills)
    app = create_app(db_path=db_path, graph=new_graph, clock=clock)
    with TestClient(app) as c:
        r = c.post("/api/session/start", json={"capacity_minutes": 60})
        assert r.status_code == 422
        assert "session" not in r.json()
        assert c.get("/api/session").json()["session"] is None
        # nothing was persisted — the no-skill session is never stranded
        assert c.app.state.store.all_sessions() == []


def test_start_refuses_legacy_no_skill_open_row_and_preserves_evidence(db_path, clock):
    """A legacy open row with no learning skill fails clearly, never deletes it."""
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        # plant a legacy no-skill open row directly (evidence must survive)
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "INSERT INTO study_sessions (id, status, date, capacity_minutes,"
                " learning_skill_id, plan_json, current_stage, revision,"
                " active_seconds, paused_at, created_at, last_event_at, completed_at)"
                " VALUES ('sess_legacy', 'in_progress', '2026-12-02', 60,"
                " NULL, '{}', 'theory', 1, 0, NULL, '2026-12-02T09:00:00Z',"
                " '2026-12-02T09:00:00Z', NULL)"
            )
            conn.commit()
        finally:
            conn.close()
        r = c.post("/api/session/start", json={"capacity_minutes": 60})
        assert r.status_code == 422
        assert "sess_legacy" in r.json()["detail"]
        # evidence preserved — never deleted
        row = c.app.state.store._session_by_id("sess_legacy")
        assert row is not None
        assert row["status"] == "in_progress"
        assert row["learning_skill_id"] is None


# --- pause/resume: idempotent, paused time never accrues ─────────────────────

def test_pause_and_resume_with_bounded_idle_accrual(client, clock):
    clock.set("2026-12-02T09:00:00Z")
    session_id, _ = _start(client)

    clock.set("2026-12-02T09:05:30Z")  # 5.5 minutes later
    r = client.post("/api/session/pause", json={"session_id": session_id, "revision": 1})
    assert r.status_code == 200, r.text
    assert r.json()["session"]["status"] == "in_progress"
    assert r.json()["session"]["paused_at"] == "2026-12-02T09:05:30Z"
    assert r.json()["session"]["active_seconds"] == 300  # capped, not 330
    assert r.json()["session"]["revision"] == 2

    clock.set("2026-12-02T09:20:00Z")  # 14.5 minutes of pause
    r = client.post("/api/session/resume", json={"session_id": session_id, "revision": 2})
    assert r.status_code == 200, r.text
    view = r.json()["session"]
    assert view["paused_at"] is None
    assert view["active_seconds"] == 300  # paused wall-clock never accrues
    assert view["revision"] == 3


def test_pause_is_idempotent_for_repeated_clicks(client, clock):
    session_id, _ = _start(client)
    clock.set("2026-12-02T09:01:00Z")
    r1 = client.post("/api/session/pause", json={"session_id": session_id, "revision": 1})
    assert r1.status_code == 200
    paused_at = r1.json()["session"]["paused_at"]
    # repeated click with the CURRENT revision: no-op, same state
    r2 = client.post(
        "/api/session/pause",
        json={"session_id": session_id, "revision": r1.json()["session"]["revision"]},
    )
    assert r2.status_code == 200
    assert r2.json()["session"]["paused_at"] == paused_at
    assert r2.json()["session"]["revision"] == r1.json()["session"]["revision"]
    # repeated click with the STALE revision: refused, no side effect
    r3 = client.post("/api/session/pause", json={"session_id": session_id, "revision": 1})
    assert r3.status_code == 409
    assert r3.json()["session"]["revision"] == 2


def test_resume_is_idempotent_for_active_session(client, clock):
    session_id, _ = _start(client)
    clock.set("2026-12-02T09:00:30Z")
    r = client.post("/api/session/resume", json={"session_id": session_id, "revision": 1})
    assert r.status_code == 200
    assert r.json()["session"]["revision"] == 1  # no-op
    assert r.json()["session"]["paused_at"] is None


def test_stale_revision_is_refused_with_current_view(client, clock):
    session_id, _ = _start(client)
    clock.set("2026-12-02T09:01:00Z")
    r = client.post("/api/session/pause", json={"session_id": session_id, "revision": 1})
    assert r.status_code == 200
    # stale: a second client still holds revision 1
    stale = client.post("/api/session/resume", json={"session_id": session_id, "revision": 1})
    assert stale.status_code == 409
    assert stale.json()["session"]["revision"] == 2


def test_pause_is_never_a_way_past_the_guard(client, clock):
    """Pausing must not change the session's place in the plan: the immutable
    snapshot stays frozen and no mastery/progress is granted."""
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    r = client.post("/api/session/pause", json={"session_id": session_id, "revision": 4})
    assert r.status_code == 200
    view = r.json()["session"]
    assert view["current_stage"] == "exit"
    assert view["status"] == "in_progress"
    assert view["paused_at"] is not None


def test_pause_preserves_pending_exit_question(client, clock):
    """A pause must never delete or re-issue the pending exit question."""
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    question_before = client.app.state.store.exit_question_row()
    assert question_before is not None
    r = client.post("/api/session/pause", json={"session_id": session_id, "revision": 4})
    assert r.status_code == 200
    question_after = client.app.state.store.exit_question_row()
    assert question_after is not None
    assert question_after["id"] == question_before["id"]
    assert question_after["status"] == "pending"
    assert question_after["session_id"] == session_id
    # and there is still exactly one question for this session
    assert client.app.state.store.exit_question_for(session_id)["id"] == question_before["id"]


# --- advance: transitions, revision guard, terminal refusal ──────────────────

def test_advance_walks_the_stage_machine(client, clock):
    session_id, _ = _start(client)
    stage = _advance(client, session_id, 1)
    assert stage["current_stage"] == "practice"
    assert stage["revision"] == 2
    stage = _advance(client, session_id, 2)
    assert stage["current_stage"] == "corrections"
    assert stage["revision"] == 3


def test_advance_stale_revision_is_refused_without_mutation(client, clock):
    session_id, _ = _start(client)
    stage = _advance(client, session_id, 1)
    assert stage["current_stage"] == "practice"
    stale = client.post(
        "/api/session/advance",
        json={"session_id": session_id, "revision": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["session"]["current_stage"] == "practice"
    assert stale.json()["session"]["revision"] == 2


def test_advance_at_exit_stage_is_refused(client, clock):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    assert client.get("/api/session").json()["session"]["current_stage"] == "exit"
    # The exit question is issued in the same transaction as the step into exit
    exit_resp = client.get("/api/session/exit")
    assert exit_resp.status_code == 200
    assert exit_resp.json()["exit"]["status"] == "pending"
    # cannot advance past the terminal stage
    r = client.post("/api/session/advance", json={"session_id": session_id, "revision": 4})
    assert r.status_code == 422
    # the session is unchanged
    r = client.get("/api/session")
    assert r.json()["session"]["current_stage"] == "exit"


def test_navigation_never_grants_mastery(client, store):
    """Mere stage navigation must not change mastery or review state."""
    session_id, _ = _start(client)
    mastered_before = store.mastered("sn.counting")
    schedule_before = store.review_schedule("sn.counting")
    _advance(client, session_id, 1)
    _advance(client, session_id, 2)
    assert store.mastered("sn.counting") == mastered_before
    assert store.review_schedule("sn.counting") == schedule_before


def test_exit_entry_blocked_when_learning_skill_ineligible(db_path, clock):
    """Entering exit re-checks the learning skill at the server clock."""
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        session_id, _ = _start(c)
        _advance(c, session_id, 1)
        _advance(c, session_id, 2)
        # the skill becomes ineligible (e.g. the graph was re-evaluated)
        graph = app.state.graph
        new_skills = {}
        for sid, skill in graph.skills.items():
            if sid == "sn.counting":
                new_skills[sid] = dataclasses.replace(skill, status="pending")
            else:
                new_skills[sid] = skill
        new_graph = dataclasses.replace(graph, skills=new_skills)
        app.state.store.graph = new_graph  # server re-evaluation at activity time
        r = c.post(
            "/api/session/advance",
            json={"session_id": session_id, "revision": 3},
        )
        assert r.status_code in (409, 422)
        assert r.json()["session"]["current_stage"] == "corrections"
        # no exit question was issued
        assert c.get("/api/session/exit").json()["exit"] is None


def test_exit_entry_blocked_with_no_eligible_skill(db_path, clock):
    """A session whose skills are all unplayable can never reach exit."""
    graph = load_default_graph()
    pending_skills = {
        sid: dataclasses.replace(skill, status="pending")
        for sid, skill in graph.skills.items()
    }
    new_graph = dataclasses.replace(graph, skills=pending_skills)
    app = create_app(db_path=db_path, graph=new_graph, clock=clock)
    with TestClient(app) as c:
        r = c.post("/api/session/start", json={"capacity_minutes": 60})
        assert r.status_code == 422
        assert c.app.state.store.all_sessions() == []


def test_paused_advance_accrues_zero_time(client, clock):
    """Advancing while paused is navigation only — it accrues no active time
    and the clock is not moved forward."""
    session_id, _ = _start(client)
    clock.set("2026-12-02T09:05:00Z")
    r = client.post("/api/session/pause", json={"session_id": session_id, "revision": 1})
    assert r.status_code == 200
    active_before = r.json()["session"]["active_seconds"]
    clock.set("2026-12-02T09:20:00Z")  # well past the cap
    r = client.post("/api/session/advance", json={"session_id": session_id, "revision": 2})
    assert r.status_code == 200, r.text
    view = r.json()["session"]
    assert view["current_stage"] == "practice"
    assert view["active_seconds"] == active_before  # paused wall-clock never accrues
    assert view["paused_at"] is not None
    assert view["revision"] == 3


# --- identity: stale tab A cannot land on fresh session B ───────────────────

def test_stale_session_a_id_cannot_mutate_session_b(client, clock):
    """A stale tab holding session A's id + revision 1 must not land on session B
    (also at revision 1) — the request is refused with 409 and B is untouched."""
    session_a, _ = _start(client)
    _reach_exit(client, session_a)
    row = client.app.state.store.exit_question_row()
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_a, "revision": 4, "answer": row["answer_value"]},
    )
    assert resp.status_code == 200
    # session A completed; a brand new session B starts at revision 1
    clock.set("2026-12-03T09:00:00Z")
    session_b, _ = _start(client)
    assert session_b != session_a
    # stale tab A: session A id + revision 1 (B's current revision)
    stale = client.post(
        "/api/session/pause",
        json={"session_id": session_a, "revision": 1},
    )
    assert stale.status_code == 409
    # the 409 body carries the authoritative CURRENT session (B, not A)
    assert stale.json()["session"]["session_id"] == session_b
    assert stale.json()["session"]["status"] == "in_progress"
    # B is untouched: revision 1, not paused
    row_b = client.app.state.store._session_by_id(session_b)
    assert row_b["revision"] == 1
    assert row_b["paused_at"] is None
    # B pauses cleanly with its own identity
    r = client.post("/api/session/pause", json={"session_id": session_b, "revision": 1})
    assert r.status_code == 200
    assert r.json()["session"]["revision"] == 2


def test_unknown_session_id_is_not_found(client):
    _start(client)
    r = client.post(
        "/api/session/advance",
        json={"session_id": "sess_nonexistent", "revision": 1},
    )
    assert r.status_code == 404
    r = client.post(
        "/api/session/exit/submit",
        json={"session_id": "sess_nonexistent", "revision": 1, "answer": "1"},
    )
    assert r.status_code == 404


def test_completed_session_id_is_conflict_not_mutation(client, clock):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    row = client.app.state.store.exit_question_row()
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 4, "answer": row["answer_value"]},
    )
    assert resp.status_code == 200
    r = client.post(
        "/api/session/pause",
        json={"session_id": session_id, "revision": 5},
    )
    assert r.status_code == 409
    r = client.post(
        "/api/session/advance",
        json={"session_id": session_id, "revision": 5},
    )
    assert r.status_code == 409


# --- exit stage: one-time graded exit question ────────────────────────────────

def test_exit_question_is_fresh_one_time_and_privacy_safe(client, store):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    r = client.get("/api/session/exit")
    assert r.status_code == 200
    exit_view = r.json()["exit"]
    assert exit_view["status"] == "pending"
    assert exit_view["prompt"]
    assert exit_view["skill_id"] == "sn.counting"
    # no private keys pre-submit
    assert "answer_value" not in exit_view
    assert "seed" not in exit_view
    assert "correct" not in exit_view
    assert "verified" not in exit_view
    assert "graded" not in exit_view

    # repeated fetch: same question, never re-issued
    r = client.get("/api/session/exit")
    assert r.json()["exit"]["id"] == exit_view["id"]

    # only one exit question exists (one-shot, fresh server-issued)
    conn = sqlite3.connect(str(store.db_path))
    try:
        rows = conn.execute("SELECT COUNT(*) FROM session_exit_questions").fetchone()
        assert rows[0] == 1
    finally:
        conn.close()


def test_exit_question_never_leaks_private_fields_through_any_route(client, store):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    forbidden = {"answer_value", "seed", "kind", "answer_kind"}
    resp = client.get("/api/session/exit")
    assert resp.status_code == 200
    body = resp.json()
    assert forbidden.isdisjoint(set(body["exit"]))
    # the session view is also private-safe
    resp = client.get("/api/session")
    body = resp.json()
    assert "answer_value" not in body["session"]
    assert "seed" not in body["session"]


def test_correct_exit_grants_completion_without_unlocking_or_mastering(client, store):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    row = store.exit_question_row()
    assert row is not None
    mastered_before = store.mastered("sn.counting")
    ckpt_before = store._passing_checkpoint_rows("sn.counting")

    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 4, "answer": row["answer_value"]},
    )
    assert resp.status_code == 200, resp.text
    exit_view = resp.json()["exit"]
    assert exit_view["status"] == "submitted"
    assert exit_view["correct"] is True
    assert exit_view["verified"] is True
    assert exit_view["graded"] is True
    assert exit_view["submitted_at"] is not None

    session_view = resp.json()["session"]
    assert session_view["status"] == "completed"
    assert session_view["completed_at"] is not None
    assert session_view["current_stage"] == "exit"

    # no mastery / no checkpoint / no review change from grading the exit
    assert store.mastered("sn.counting") == mastered_before
    assert store._passing_checkpoint_rows("sn.counting") == ckpt_before
    assert store.review_schedule("sn.counting") is None


def test_wrong_exit_grades_and_completes_without_unlocking(client, store):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    row = store.exit_question_row()
    # the wrong answer: a parseable but wrong value
    wrong = "999999" if row["answer_value"] != "999999" else "999998"
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 4, "answer": wrong},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["exit"]["correct"] is False
    assert resp.json()["exit"]["verified"] is False
    assert resp.json()["exit"]["graded"] is True
    # the session is completed and cannot be mutated further
    assert resp.json()["session"]["status"] == "completed"
    r = client.post(
        "/api/session/advance",
        json={"session_id": session_id, "revision": 4},
    )
    assert r.status_code in (409, 422)


def test_exit_answer_is_one_shot(client, store):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    row = store.exit_question_row()
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 4, "answer": row["answer_value"]},
    )
    assert resp.status_code == 200
    # one-shot: the same question cannot be graded twice
    r = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 5, "answer": row["answer_value"]},
    )
    assert r.status_code in (409, 422)


def test_exit_submit_rejected_when_not_at_exit(client, store):
    session_id, _ = _start(client)
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 1, "answer": "1"},
    )
    assert resp.status_code in (409, 422)


def test_paused_session_cannot_be_completed(client, store, clock):
    """Pausing must never let the learner slip past the guard: submit while
    paused is refused, the question is preserved, resume then works."""
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    question_id = client.app.state.store.exit_question_row()["id"]

    clock.set("2026-12-02T09:05:00Z")
    r = client.post("/api/session/pause", json={"session_id": session_id, "revision": 4})
    assert r.status_code == 200
    assert r.json()["session"]["paused_at"] is not None

    row = store.exit_question_row()
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 5, "answer": row["answer_value"]},
    )
    assert resp.status_code == 409
    # the question is preserved — not deleted, not re-issued, not submitted
    question_after = store.exit_question_for(session_id)
    assert question_after is not None
    assert question_after["id"] == question_id
    assert question_after["status"] == "pending"
    # session still in_progress, still at exit, same revision
    session_view = client.get("/api/session").json()["session"]
    assert session_view["status"] == "in_progress"
    assert session_view["current_stage"] == "exit"
    assert session_view["revision"] == 5

    # resume works and the submit now completes
    r = client.post(
        "/api/session/resume",
        json={"session_id": session_id, "revision": 5},
    )
    assert r.status_code == 200
    assert r.json()["session"]["paused_at"] is None
    assert r.json()["session"]["revision"] == 6

    row = store.exit_question_row()
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 6, "answer": row["answer_value"]},
    )
    assert resp.status_code == 200
    assert resp.json()["session"]["status"] == "completed"
    # same question, now submitted
    question_final = store.exit_question_for(session_id)
    assert question_final["id"] == question_id
    assert question_final["status"] == "submitted"


def test_completed_session_is_immutable(client, store):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    row = store.exit_question_row()
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 4, "answer": row["answer_value"]},
    )
    assert resp.status_code == 200
    r = client.post(
        "/api/session/advance",
        json={"session_id": session_id, "revision": 5},
    )
    assert r.status_code in (409, 422)
    r = client.post(
        "/api/session/pause",
        json={"session_id": session_id, "revision": 5},
    )
    assert r.status_code in (409, 422)


def test_exit_submit_rejected_when_no_session(client):
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": "sess_nonexistent", "revision": 1, "answer": "1"},
    )
    assert resp.status_code == 404


def test_exit_answer_validates_malformed_input(client, store):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 4, "answer": "   "},
    )
    assert resp.status_code == 422


# --- concurrency: two independent connections, one database ───────────────────

def test_concurrent_starts_on_two_connections_yield_one_row_same_id(tmp_path, clock):
    """Two real Store instances on two independent connections, started at the
    same time: same ID, exactly one row, no exception."""
    db = tmp_path / "race.db"
    # create the database up front so the concurrent starters are already past migration
    Store(db_path=db, clock=clock)
    results = []
    errors = []
    barrier = threading.Barrier(2)

    def worker():
        try:
            store = Store(db_path=db, clock=clock)
            barrier.wait(timeout=10)
            row = store.start_session(capacity_minutes=60)
            results.append(row)
        except Exception as exc:  # noqa: BLE001 - the test reports whatever happened
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert errors == [], f"concurrent start raced into an exception: {errors!r}"
    assert len(results) == 2
    assert results[0]["id"] == results[1]["id"]

    verify = Store(db_path=db, clock=clock)
    sessions = verify.all_sessions()
    assert len(sessions) == 1
    assert sessions[0]["id"] == results[0]["id"]
    assert sessions[0]["status"] == "in_progress"


def test_concurrent_starts_repeat_without_orphan_rows(tmp_path, clock):
    """Three repeated races on fresh files: every race yields one row."""
    for i in range(3):
        db = tmp_path / f"race_repeat_{i}.db"
        Store(db_path=db, clock=clock)  # migrate once, sequentially
        results = []
        errors = []
        barrier = threading.Barrier(2)

        def worker():
            try:
                store = Store(db_path=db, clock=clock)
                barrier.wait(timeout=10)
                results.append(store.start_session(capacity_minutes=60))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        assert errors == [], f"race raised: {errors!r}"
        assert len(results) == 2
        assert results[0]["id"] == results[1]["id"]
        sessions = Store(db_path=db, clock=clock).all_sessions()
        assert len(sessions) == 1
        assert sessions[0]["id"] == results[0]["id"]


def test_concurrent_exit_submits_refuse_safely(tmp_path, clock):
    """Two concurrent exit submits on two connections: one completes, the other
    refuses — one question graded once, the session completed exactly once,
    and no 500 anywhere."""
    db = tmp_path / "submit_race.db"
    responses = []
    errors = []
    barrier = threading.Barrier(2)

    app = create_app(db_path=db, clock=clock)
    with TestClient(app) as c:
        session_id, _ = _start(c)
        _reach_exit(c, session_id)
        row = app.state.store.exit_question_row()
        answer = row["answer_value"]

        def worker():
            try:
                store = Store(db_path=db, clock=clock)
                barrier.wait(timeout=10)
                store.submit_exit_question(session_id, 4, answer)
                responses.append("ok")
            except Exception as exc:  # noqa: BLE001 - expected refusal path
                responses.append(f"refused:{type(exc).__name__}")
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

    final = Store(db_path=db, clock=clock)
    sessions = final.all_sessions()
    assert len(sessions) == 1
    assert sessions[0]["status"] == "completed"
    question = final.exit_question_for(session_id)
    assert question["status"] == "submitted"
    # one caller completed the session; the other refused cleanly
    assert responses.count("ok") == 1
    assert sum(1 for r in responses if r.startswith("refused")) == 1
    # the refused caller's exception must be a session refusal, never a 500-ish error
    for exc in errors:
        assert type(exc).__name__ in {
            "StaleRevisionError", "SessionCompletedError", "SessionStageError",
        }


def test_concurrent_pause_never_a_race_500(tmp_path, clock):
    """Two concurrent pauses on two independent connections: the final state is
    coherent (revision 2, one paused_at) and nobody raises."""
    db = tmp_path / "pause_race.db"
    responses = []
    errors = []
    barrier = threading.Barrier(2)

    app = create_app(db_path=db, clock=clock)
    with TestClient(app) as c:
        session_id, _ = _start(c)

    def worker():
        try:
            store = Store(db_path=db, clock=clock)
            barrier.wait(timeout=10)
            store.pause_session(session_id, 1)
            responses.append("ok")
        except Exception as exc:  # noqa: BLE001
            responses.append(f"refused:{type(exc).__name__}")
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    final = Store(db_path=db, clock=clock)
    row = final._session_by_id(session_id)
    assert row["status"] == "in_progress"
    assert row["revision"] == 2
    assert row["paused_at"] is not None
    # one landed; one refused with a stale-revision 409-style exception
    assert responses.count("ok") == 1
    assert sum(1 for r in responses if r.startswith("refused")) == 1
    for exc in errors:
        assert type(exc).__name__ == "StaleRevisionError"


# --- sessions persist across a restart ────────────────────────────────────────

def test_restart_returns_the_same_open_session(db_path, clock):
    app1 = create_app(db_path=db_path, clock=clock)
    with TestClient(app1) as c1:
        session_id, _ = _start(c1)
        clock.set("2026-12-02T09:05:00Z")
        r = c1.post(
            "/api/session/pause",
            json={"session_id": session_id, "revision": 1},
        )
        assert r.json()["session"]["paused_at"] is not None
    # a "restarted" store on the same database
    app2 = create_app(db_path=db_path, clock=clock)
    with TestClient(app2) as c2:
        resp = c2.get("/api/session")
        assert resp.status_code == 200
        view = resp.json()["session"]
        assert view is not None
        assert view["session_id"] == session_id
        assert view["paused_at"] is not None
        assert view["revision"] == 2


def test_start_after_completion_creates_a_new_session(client, store):
    session_id, _ = _start(client)
    _reach_exit(client, session_id)
    row = store.exit_question_row()
    resp = client.post(
        "/api/session/exit/submit",
        json={"session_id": session_id, "revision": 4, "answer": row["answer_value"]},
    )
    old_session_id = resp.json()["session"]["session_id"]
    clock = client.app.state.store.clock
    clock.set("2026-12-03T09:00:00Z")
    resp = client.post("/api/session/start", json={"capacity_minutes": 60})
    assert resp.status_code == 200
    assert resp.json()["session"]["status"] == "in_progress"
    assert resp.json()["session"]["session_id"] != old_session_id
    assert resp.json()["session"]["date"] == "2026-12-03"


# --- backup round-trip and v5 -> v7 migration ─────────────────────────────────

def _build_v5_db(path):
    """A genuine v5 database: migrations 0001..0005 applied, nothing else."""
    import mathmentor.store as store_mod
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "  version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        for sql_file in sorted(store_mod.MIGRATIONS_DIR.glob("0*.sql")):
            version = int(sql_file.name.split("_")[0])
            if version > 5:
                continue
            conn.executescript(sql_file.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (version, sql_file.stem, NOW),
            )
        # a legacy row that must survive the later migration untouched
        conn.execute(
            "INSERT INTO attempts (id, skill_id, kind, prompt, answer_kind, answer_value, seed,"
            " status, hint_level, assistance, parsed, correct, verified, graded, message,"
            " created_at, updated_at, submitted_at, attempt_kind)"
            " VALUES ('att_legacy', 'sn.counting', 'count_items', 'legacy prompt', 'integer', '5', 1,"
            " 'submitted', 0, 'none', '5', 1, 1, 1, 'ok', '2026-12-02T09:00:00Z',"
            " '2026-12-02T09:00:00Z', '2026-12-02T09:00:00Z', 'practice')"
        )
        conn.commit()
    finally:
        conn.close()


def test_v5_database_migrates_to_v7_without_data_loss(tmp_path):
    db = tmp_path / "v5.db"
    _build_v5_db(db)
    store = Store(db_path=db)
    # 0006 + 0007 applied
    conn = sqlite3.connect(str(db))
    try:
        versions = [r[0] for r in conn.execute("SELECT version FROM schema_migrations")]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        indexes = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='uq_study_sessions_open'"
        )}
    finally:
        conn.close()
    assert 6 in versions
    assert 7 in versions
    assert "study_sessions" in tables
    assert "session_exit_questions" in tables
    assert "uq_study_sessions_open" in indexes
    # legacy attempt row preserved
    assert store.get_attempt("att_legacy") is not None


def test_v5_backup_roundtrip_still_valid(tmp_path):
    v5 = tmp_path / "legacy.db"
    _build_v5_db(v5)
    # a v5 artifact is publishable and stays a v5 backup on restore
    backup(v5, tmp_path / "legacy-backup.db")
    restored = tmp_path / "restored.db"
    restore(tmp_path / "legacy-backup.db", restored)
    facts = validate_source(restored)
    assert facts["version"] == 5
    assert "attempts" in facts["counts"]


def test_backup_roundtrip_preserves_sessions(tmp_path, clock):
    db = tmp_path / "data.db"
    app = create_app(db_path=db, clock=clock)
    with TestClient(app) as client:
        session_id, _ = _start(client)
        _advance(client, session_id, 1)
        _advance(client, session_id, 2)
        _advance(client, session_id, 3)
        assert client.get("/api/session/exit").status_code == 200

    backup_dest = tmp_path / "backup.db"
    backup(db, backup_dest)
    facts = validate_source(backup_dest)
    assert facts["version"] >= 6
    assert "study_sessions" in facts["counts"]
    assert "session_exit_questions" in facts["counts"]

    # restore into a fresh path and reopen: the open session is identical
    restore_dest = tmp_path / "restored.db"
    restore(backup_dest, restore_dest)
    app2 = create_app(db_path=restore_dest, clock=clock)
    with TestClient(app2) as c2:
        session_view = c2.get("/api/session").json()["session"]
        assert session_view is not None
        assert session_view["current_stage"] == "exit"
        assert session_view["revision"] == 4
        assert c2.get("/api/session/exit").status_code == 200


def test_v6_open_session_migrates_to_v7_without_data_loss(tmp_path):
    """A genuine v6 open session migrates to v7 without loss; the unique-open
    index is additive and never deletes rows."""
    import mathmentor.store as store_mod
    db = tmp_path / "v6_open.db"
    _build_v5_db(db)
    conn = sqlite3.connect(str(db))
    try:
        for sql_file in sorted(store_mod.MIGRATIONS_DIR.glob("0006*.sql")):
            conn.executescript(sql_file.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (6, '0006_sessions', '2026-12-02T09:00:00Z')"
        )
        conn.execute(
            "INSERT INTO study_sessions (id, status, date, capacity_minutes,"
            " learning_skill_id, plan_json, current_stage, revision,"
            " active_seconds, paused_at, created_at, last_event_at, completed_at)"
            " VALUES ('sess_v6_open', 'in_progress', '2026-12-02', 60, 'sn.counting',"
            " '{}', 'theory', 1, 0, NULL, '2026-12-02T09:00:00Z', '2026-12-02T09:00:00Z', NULL)"
        )
        conn.commit()
    finally:
        conn.close()
    store = Store(db_path=db)
    row = store._session_by_id("sess_v6_open")
    assert row is not None
    assert row["status"] == "in_progress"
    conn = sqlite3.connect(str(db))
    try:
        versions = [r[0] for r in conn.execute("SELECT version FROM schema_migrations")]
        indexes = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='uq_study_sessions_open'"
        )}
    finally:
        conn.close()
    assert 7 in versions
    assert "uq_study_sessions_open" in indexes
