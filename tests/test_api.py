"""TDD tests for the persisted beginner practice API (F2a).

Covers: health, state, skills (404/403/200 + no leakage), practice issuance
(server-side seed, private answers), progressive hints, one-shot grading with
wrong-vs-unverified distinction (graded vs verified), fail-closed mastery
(practice never unlocks; equal_groups stays locked), SQLite migration
and re-open persistence.
"""
import json
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app


# --- fixtures ---------------------------------------------------------------

@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "mathmentor.db"


@pytest.fixture()
def client(db_path):
    app = create_app(db_path=db_path)
    with TestClient(app) as c:
        yield c


def _json(resp):
    return resp.json()


def _issue_and_answer_correct(client, app_store, skill_id="sn.counting"):
    """Issue a practice variant and submit the (server-side) correct answer."""
    resp = client.post(f"/api/practice/{skill_id}")
    assert resp.status_code == 200, resp.text
    attempt_id = resp.json()["attempt_id"]
    attempt = app_store.get_attempt(attempt_id)
    assert attempt is not None
    resp = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": attempt["answer_value"]})
    assert resp.status_code == 200, resp.text
    return resp.json()


# --- health -----------------------------------------------------------------

def test_health_reports_ok(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "mathmentor"
    assert "db" in body
    # health must not leak absolute filesystem paths
    assert "db_path" not in body


# --- state -------------------------------------------------------------------

def test_state_reports_eligible_locked_and_pending(client):
    body = client.get("/api/state").json()
    by_id = {s["id"]: s for s in body["skills"]}
    assert by_id["sn.counting"]["eligible"] is True
    assert by_id["sn.counting"]["lock_reason"] is None
    assert by_id["sn.equal_groups"]["eligible"] is False
    assert by_id["sn.equal_groups"]["lock_reason"] == "locked"
    assert by_id["sn.unit-i.sets"]["lock_reason"] == "pending"
    assert by_id["sn.unit-ii.symbolic-equivalence"]["eligible"] is False
    assert by_id["sn.unit-ii.symbolic-equivalence"]["lock_reason"] == "locked"
    assert by_id["sn.unit-ii.determinant-2x2"]["eligible"] is False
    assert by_id["sn.unit-ii.determinant-2x2"]["lock_reason"] == "locked"
    assert body["summary"]["total_skills"] == 17
    assert body["summary"]["playable_skills"] == 10
    assert body["summary"]["pending_skills"] == 7
    assert body["eligible"] == ["sn.counting"]


def test_state_due_reviews_empty_without_passing_evidence(client):
    # F2d-2: /api/state returns real persisted due-review schedules (empty for a
    # fresh DB — no passing checkpoint evidence yet). Behavioral cases live in
    # tests/test_review_api.py.
    body = client.get("/api/state").json()
    assert body["due_reviews"] == []


# --- skills -----------------------------------------------------------------

def test_skill_unknown_404(client):
    resp = client.get("/api/skills/does-not-exist")
    assert resp.status_code == 404


def test_skill_pending_403(client):
    resp = client.get("/api/skills/sn.unit-i.sets")
    assert resp.status_code == 403
    assert "pending" in resp.json()["detail"].lower()


def test_skill_locked_403(client):
    resp = client.get("/api/skills/sn.equal_groups")
    assert resp.status_code == 403
    assert "locked" in resp.json()["detail"].lower()


def test_skill_eligible_200_with_lesson_and_worked_example(client):
    resp = client.get("/api/skills/sn.counting")
    assert resp.status_code == 200
    body = resp.json()
    assert body["eligible"] is True
    assert body["lesson"]["title"] == "Counting objects"
    assert body["lesson"]["visual"]
    assert len(body["lesson"]["steps"]) >= 3
    assert body["worked_example"]["prompt"]
    assert body["worked_example"]["answer"]


def test_skill_response_has_no_generated_variant_answers(client):
    resp = client.get("/api/skills/sn.counting")
    assert resp.status_code == 200
    body = json.dumps(resp.json())
    # no private answer literal, seed or generated prompt may appear anywhere
    assert "answer_value" not in body
    assert "seed" not in body.lower()


# --- practice issuance --------------------------------------------------------

def test_practice_unknown_skill_404(client):
    resp = client.post("/api/practice/does-not-exist")
    assert resp.status_code == 404


def test_practice_pending_403(client):
    resp = client.post("/api/practice/sn.unit-i.sets")
    assert resp.status_code == 403


def test_practice_locked_403(client):
    resp = client.post("/api/practice/sn.equal_groups")
    assert resp.status_code == 403


def test_practice_issues_public_variant_without_answer_or_seed(client):
    resp = client.post("/api/practice/sn.counting")
    assert resp.status_code == 200
    body = resp.json()
    assert body["attempt_id"].startswith("att_")
    assert body["skill_id"] == "sn.counting"
    assert body["kind"] == "count_items"
    assert "●" in body["prompt"]
    assert body["status"] == "in_progress"
    # the public variant view must never leak answer or seed
    assert "answer_value" not in body
    assert "answer" not in body
    assert "seed" not in body
    assert "parsed" not in body


def test_practice_issues_server_generated_seed_unpersisted_to_client(client, db_path):
    app = create_app(db_path=db_path)
    with TestClient(app) as c:
        r1 = c.post("/api/practice/sn.counting")
        r2 = c.post("/api/practice/sn.counting")
        assert r1.status_code == 200 and r2.status_code == 200
        store = app.state.store
        a1 = store.get_attempt(r1.json()["attempt_id"])
        a2 = store.get_attempt(r2.json()["attempt_id"])
        # seeds are persisted server-side, generated by the server
        assert isinstance(a1["seed"], int)
        assert isinstance(a2["seed"], int)
        assert a1["seed"] != a2["seed"]
        # no user-controlled seed: request body with a seed is ignored
        r3 = c.post("/api/practice/sn.counting", json={"seed": 1})
        assert r3.status_code == 200
        a3 = store.get_attempt(r3.json()["attempt_id"])
        assert a3["seed"] != 1


# --- hints -------------------------------------------------------------------

def test_hint_progressive_levels_persisted(client):
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    levels = []
    for expected in (1, 2, 3):
        resp = client.post(f"/api/attempts/{attempt_id}/hint")
        assert resp.status_code == 200
        body = resp.json()
        assert body["level"] == expected
        assert body["hint"]
        assert body["hint_level"] == expected
        assert body["assistance"] == "hint"
        assert body["max_level"] == 3
        levels.append(body["level"])
    assert levels == [1, 2, 3]


def test_hint_exhaustion_409(client):
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    for _ in range(3):
        client.post(f"/api/attempts/{attempt_id}/hint")
    resp = client.post(f"/api/attempts/{attempt_id}/hint")
    assert resp.status_code == 409


def test_hint_unknown_attempt_404(client):
    resp = client.post("/api/attempts/att_does-not-exist/hint")
    assert resp.status_code == 404


def test_hint_after_submit_409(client):
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": "3"})
    resp = client.post(f"/api/attempts/{attempt_id}/hint")
    assert resp.status_code == 409


# --- submit --------------------------------------------------------------------

def test_submit_unknown_attempt_404(client):
    resp = client.post("/api/attempts/att_nope/submit", json={"answer": "1"})
    assert resp.status_code == 404


def test_submit_empty_answer_422(client):
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    resp = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": ""})
    assert resp.status_code == 422


def test_submit_without_hint_keeps_assistance_none(client, db_path):
    """assistance is 'none' until help is actually revealed (a hint POST)."""
    app_store = create_app(db_path=db_path).state.store
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    attempt = app_store.get_attempt(attempt_id)
    resp = client.post(
        f"/api/attempts/{attempt_id}/submit",
        json={"answer": attempt["answer_value"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["assistance"] == "none"
    assert body["hint_level"] == 0
    assert body["graded"] is True
    assert body["verified"] is True


def test_submit_wrong_answer_persists_feedback(client, db_path):
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    resp = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": "999"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["correct"] is False
    # parseable wrong answer: fully graded, but NOT verified-correct
    assert body["graded"] is True
    assert body["verified"] is False
    assert body["parsed"] == "999"
    assert body["message"]
    assert body["status"] == "submitted"
    # persisted: reopen the DB and read the attempt
    app2 = create_app(db_path=db_path)
    attempt = app2.state.store.get_attempt(attempt_id)
    assert attempt["status"] == "submitted"
    assert attempt["verified"] == 0
    assert attempt["graded"] == 1


def test_submit_unparseable_is_unverified_and_not_counted(client, db_path):
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    resp = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": "banana"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["correct"] is False
    assert body["parsed"] is None
    # unparseable => NOT graded (unverified), distinct from a parseable wrong answer
    assert body["graded"] is False
    assert body["verified"] is False
    assert body["message"]
    app2 = create_app(db_path=db_path)
    persisted = app2.state.store.get_attempt(attempt_id)
    assert persisted["graded"] == 0
    assert persisted["verified"] == 0


def test_submit_correct_answer_verified_and_persisted(client, db_path):
    app_store = create_app(db_path=db_path).state.store
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    attempt = app_store.get_attempt(attempt_id)
    resp = client.post(
        f"/api/attempts/{attempt_id}/submit",
        json={"answer": attempt["answer_value"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["correct"] is True
    assert body["graded"] is True
    assert body["verified"] is True
    assert body["parsed"] == attempt["answer_value"]
    # persisted
    app2 = create_app(db_path=db_path)
    persisted = app2.state.store.get_attempt(attempt_id)
    assert persisted["status"] == "submitted"
    assert persisted["graded"] == 1
    assert persisted["verified"] == 1


def test_submit_twice_is_one_shot_409(client):
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    first = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": "1"})
    assert first.status_code == 200
    second = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": "2"})
    assert second.status_code == 409


def test_submit_persists_assistance_and_feedback(client, db_path):
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    client.post(f"/api/attempts/{attempt_id}/hint")
    resp = client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": "1"})
    body = resp.json()
    assert body["assistance"] == "hint"
    assert body["hint_level"] == 1
    app2 = create_app(db_path=db_path)
    persisted = app2.state.store.get_attempt(attempt_id)
    assert persisted["assistance"] == "hint"
    assert persisted["hint_level"] == 1
    assert persisted["message"]


# --- mastery / unlock flow ---------------------------------------------------

def test_practice_never_unlocks_mastery_unaided_or_hinted(client, db_path):
    """Practice (correct, unaided or hinted) must NEVER unlock mastery.

    Until real checkpoint persistence lands, mastery fails CLOSED: no new
    mastery is derived from practice attempts, and equal_groups stays locked.
    """
    app_store = create_app(db_path=db_path).state.store

    def _submit_correct(hinted):
        resp = client.post("/api/practice/sn.counting")
        assert resp.status_code == 200
        attempt_id = resp.json()["attempt_id"]
        if hinted:
            resp = client.post(f"/api/attempts/{attempt_id}/hint")
            assert resp.status_code == 200
        attempt = app_store.get_attempt(attempt_id)
        submit_resp = client.post(
            f"/api/attempts/{attempt_id}/submit",
            json={"answer": attempt["answer_value"]},
        )
        assert submit_resp.status_code == 200
        return submit_resp.json()

    # 8 unaided correct attempts — the old "8 = mastered" gate must not open
    for _ in range(8):
        body = _submit_correct(hinted=False)
        assert body["verified"] is True

    state = client.get("/api/state").json()
    by_id = {s["id"]: s for s in state["skills"]}
    assert by_id["sn.counting"]["mastered"] is False
    resp = client.get("/api/skills/sn.equal_groups")
    assert resp.status_code == 403

    # same with a hint revealed — still no mastery, still locked
    for _ in range(8):
        body = _submit_correct(hinted=True)
        assert body["verified"] is True
        assert body["assistance"] == "hint"

    state = client.get("/api/state").json()
    by_id = {s["id"]: s for s in state["skills"]}
    assert by_id["sn.counting"]["mastered"] is False
    assert by_id["sn.counting"]["verified"] == 16
    resp = client.get("/api/skills/sn.equal_groups")
    assert resp.status_code == 403


def test_locked_direct_entry_and_mastery_flow_persist_across_reopen(client, db_path):
    # issue + submit a correct attempt
    attempt_id = client.post("/api/practice/sn.counting").json()["attempt_id"]
    app_store = create_app(db_path=db_path).state.store
    attempt = app_store.get_attempt(attempt_id)
    client.post(f"/api/attempts/{attempt_id}/submit", json={"answer": attempt["answer_value"]})

    # simulate restart: brand-new app over the same DB path
    app2 = create_app(db_path=db_path)
    with TestClient(app2) as c2:
        state = c2.get("/api/state").json()
        by_id = {s["id"]: s for s in state["skills"]}
        assert by_id["sn.counting"]["attempts"]["submitted"] == 1
        assert by_id["sn.counting"]["attempts"]["verified"] == 1
        assert by_id["sn.counting"]["attempts"]["graded"] == 1
        assert by_id["sn.counting"]["verified"] == 1
        # mastery is fail-closed: practice never grants it
        assert by_id["sn.counting"]["mastered"] is False
        assert by_id["sn.equal_groups"]["lock_reason"] == "locked"


# --- migrations ---------------------------------------------------------------

def test_migration_applies_once_and_reopen_is_idempotent(db_path):
    app1 = create_app(db_path=db_path)
    assert (db_path).exists()
    import sqlite3
    conn = sqlite3.connect(str(db_path))
    version_rows = list(conn.execute("SELECT version, name FROM schema_migrations"))
    conn.close()
    expected_versions = sorted(
        int(p.name.split("_")[0])
        for p in (Path(__file__).resolve().parents[1] / "src" / "mathmentor" / "migrations").glob("*.sql")
    )
    assert [v for v, _ in version_rows] == expected_versions
    # re-open: migrations not re-applied, no error
    app2 = create_app(db_path=db_path)
    conn = sqlite3.connect(str(db_path))
    version_rows2 = list(conn.execute("SELECT version FROM schema_migrations"))
    conn.close()
    assert [v for (v,) in version_rows2] == expected_versions


def test_migration_re_creates_db_file_from_scratch(tmp_path):
    fresh_db = tmp_path / "fresh.db"
    assert not fresh_db.exists()
    app = create_app(db_path=fresh_db)
    assert fresh_db.exists()
