"""TDD tests for persisted spaced reviews (F2d-2).

Covers the F2d-2 contract:

* one ``review_schedules`` row per playable skill with passing checkpoint /
  confirmation evidence (seeded on pass, not on practice),
* the first review is seeded due the next UTC date,
* dedicated review attempts advance the schedule atomically on submission,
* ordinary practice never alters the schedule,
* mastered skills stay due for review (mastery is never revoked),
* due-review start is gated to due, eligible skills,
* the budgeted plan returns due-only, stable-order placements with expiry,
* privacy: no answer literal / seed / internal parse outcome in any payload,
* schedules persist across restart; backfill is idempotent.

Clock injection drives determinism (fake clock fixture).
"""
import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app


# --- clock / app fixtures ───────────────────────────────────────────────────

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
    return tmp_path / "mathmentor.db"


@pytest.fixture()
def client(db_path, clock):
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def store(client):
    return client.app.state.store


# --- helpers ─────────────────────────────────────────────────────────────────

def _checkpoint_start(client, skill_id="sn.counting", kind="checkpoint"):
    url = f"/api/skills/{skill_id}/checkpoint"
    if kind == "confirmation":
        url += "/confirmation"
    resp = client.post(url)
    assert resp.status_code == 200, resp.text
    return resp.json()["checkpoint_id"]


def _checkpoint_answers(store, checkpoint_id):
    keys = store.checkpoint_private(checkpoint_id)
    assert keys, "checkpoint must have private keys"
    return [q["answer_value"] for q in keys]


def _pass_checkpoint(client, store, skill_id="sn.counting", kind="checkpoint"):
    cid = _checkpoint_start(client, skill_id, kind)
    resp = client.post(
        f"/api/checkpoints/{cid}/submit",
        json={"answers": _checkpoint_answers(store, cid)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["passed"] is True, body
    return cid, body


def _start_review(client, skill_id="sn.counting"):
    resp = client.post(f"/api/reviews/{skill_id}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _start_practice(client, skill_id="sn.counting"):
    resp = client.post(f"/api/practice/{skill_id}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _attempt_answers(store, attempt_id):
    row = store.require_attempt(attempt_id)
    return row["answer_value"]


def _submit_review(client, attempt_id, answer):
    return client.post(f"/api/reviews/{attempt_id}/submit", json={"answer": answer})


def _recursive_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _recursive_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _recursive_keys(v)


def _recursive_strings(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from _recursive_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _recursive_strings(v)
    elif isinstance(node, str):
        yield node


_PRIVATE_KEY_NAMES = {
    "answer_value", "seed", "answer", "correct_flag", "parsed",
    "correct", "verified_flag", "message", "answer_kind", "answer_value_raw",
}
# 'correct', 'verified', 'graded', 'message' are legitimate public result
# fields; the private key-name set excludes those. Only truly private
# key names are guarded: answer_value / seed / answer / parsed internals.
_PRIVATE_KEY_NAMES = {
    "answer_value", "seed", "answer", "correct_flag", "parsed",
    "answer_kind", "answer_value_raw", "private_prompt", "private_seed",
}


def _assert_no_private_leak(body, private_values=None):
    keys = set(_recursive_keys(body))
    assert not (keys & _PRIVATE_KEY_NAMES), f"private key name present: {keys & _PRIVATE_KEY_NAMES}"
    # no private answer literal may appear anywhere in the payload text
    if private_values:
        strings = set(_recursive_strings(body))
        for v in private_values:
            if v is None:
                continue
            assert v not in strings, f"private answer literal leaked: {v!r}"


# --- seeding ─────────────────────────────────────────────────────────────────

def test_passing_checkpoint_seeds_schedule(client, store):
    _pass_checkpoint(client, store)
    schedule = store.review_schedule("sn.counting")
    assert schedule is not None
    assert schedule.skill_id == "sn.counting"
    assert schedule.interval_index == 0
    assert schedule.due_date == "2026-12-03"  # tomorrow (UTC)
    assert schedule.last_kind is None


def test_confirmation_seeds_schedule_too(client, store):
    _pass_checkpoint(client, store)
    # confirmation on a later UTC date (required for mastery) — seeded by the
    # checkpoint seed hook; idempotent, no second row.
    clock = client.app.state.store.clock
    clock.set("2026-12-03T08:30:00Z")
    cid = _checkpoint_start(client, "sn.counting", "confirmation")
    resp = client.post(
        f"/api/checkpoints/{cid}/submit",
        json={"answers": _checkpoint_answers(store, cid)},
    )
    assert resp.status_code == 200, resp.text
    schedule = store.review_schedule("sn.counting")
    assert schedule is not None
    assert schedule.due_date == "2026-12-03"  # seeded at 2026-12-02, unchanged
    conn = store._connect()
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM review_schedules WHERE skill_id = 'sn.counting'"
        ).fetchone()["n"]
        assert count == 1
    finally:
        conn.close()


def test_practice_does_not_seed(client, store):
    _start_practice(client)
    assert store.review_schedule("sn.counting") is None


def test_schedule_not_altered_by_practice_submit(client, store):
    _pass_checkpoint(client, store)
    attempt = _start_practice(client)
    answer = _attempt_answers(store, attempt["attempt_id"])
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": answer},
    )
    assert resp.status_code == 200, resp.text
    schedule = store.review_schedule("sn.counting")
    assert schedule.interval_index == 0
    assert schedule.due_date == "2026-12-03"  # still seeded due-tomorrow
    assert schedule.last_kind is None


def test_schedule_persists_across_restart(db_path, clock):
    from mathmentor.store import Store
    store = Store(db_path=db_path, clock=clock)
    _pass_checkpoint(_app_client(db_path, clock), store)
    # restart: fresh Store on the same DB
    reopened = Store(db_path=db_path, clock=clock)
    schedule = reopened.review_schedule("sn.counting")
    assert schedule is not None
    assert schedule.due_date == "2026-12-03"


def _app_client(db_path, clock):
    app = create_app(db_path=db_path, clock=clock)
    client = TestClient(app)
    return client


def test_backfill_idempotent_on_restart(db_path, clock):
    from mathmentor.store import Store
    store = Store(db_path=db_path, clock=clock)
    _pass_checkpoint(_app_client(db_path, clock), store)
    reopened = Store(db_path=db_path, clock=clock)
    assert reopened.ensure_review_schedules() == []  # no new seeds
    conn = reopened._connect()
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM review_schedules WHERE skill_id = 'sn.counting'"
        ).fetchone()["n"]
        assert count == 1
    finally:
        conn.close()


# --- start review ────────────────────────────────────────────────────────────

def test_start_review_requires_due(client, store):
    _pass_checkpoint(client, store)  # seeded due tomorrow
    resp = client.post("/api/reviews/sn.counting")
    assert resp.status_code == 409


def test_start_review_rejects_practice_attempt(client, store):
    attempt = _start_practice(client)
    resp = client.post(f"/api/reviews/{attempt['attempt_id']}/submit",
                       json={"answer": "1"})
    assert resp.status_code == 422


def test_practice_submit_rejects_review_attempt(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    attempt = _start_review(client)
    resp = client.post(f"/api/attempts/{attempt['attempt_id']}/submit",
                       json={"answer": "1"})
    assert resp.status_code == 422


def test_start_review_unknown_skill_404(client):
    resp = client.post("/api/reviews/does-not-exist")
    assert resp.status_code == 404


def test_start_review_pending_skill_403(client):
    resp = client.post("/api/reviews/sn.unit-i.sets")
    assert resp.status_code == 403


def test_start_review_returns_review_attempt(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    attempt = _start_review(client)
    assert attempt["attempt_kind"] == "review"
    assert attempt["status"] == "in_progress"
    assert attempt["skill_id"] == "sn.counting"
    assert "schedule" in attempt
    assert attempt["schedule"]["skill_id"] == "sn.counting"
    assert attempt["schedule"]["interval_index"] == 0


# --- submit review (evidence semantics) ─────────────────────────────────────

def test_independent_correct_advances_interval(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    attempt = _start_review(client)
    answer = _attempt_answers(store, attempt["attempt_id"])
    resp = _submit_review(client, attempt["attempt_id"], answer)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["correct"] is True
    assert body["verified"] is True
    assert body["graded"] is True
    assert body["schedule"]["interval_index"] == 1
    assert body["schedule"]["due_date"] == "2026-12-06"  # 3 days out (3rd interval)
    assert body["schedule"]["last_kind"] == "independent_correct"
    assert body["schedule"]["last_evidence_utc"] == "2026-12-03T08:00:00Z"


def test_hinted_correct_preserves_schedule(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    attempt = _start_review(client)
    resp_hint = client.post(f"/api/attempts/{attempt['attempt_id']}/hint")
    assert resp_hint.status_code == 200, resp_hint.text
    answer = _attempt_answers(store, attempt["attempt_id"])
    resp = _submit_review(client, attempt["attempt_id"], answer)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["schedule"]["interval_index"] == 0
    assert body["schedule"]["due_date"] == "2026-12-03"  # preserved for retry
    assert body["schedule"]["last_kind"] == "hinted"


def test_wrong_answer_resets_interval(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    attempt = _start_review(client)
    real = _attempt_answers(store, attempt["attempt_id"])
    wrong = str(int(real) + 1) if real.strip().isdigit() else "definitely-wrong"
    resp = _submit_review(client, attempt["attempt_id"], wrong)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["schedule"]["interval_index"] == 0
    assert body["schedule"]["due_date"] == "2026-12-04"  # tomorrow
    assert body["schedule"]["last_kind"] == "wrong"


def test_unverified_preserves_schedule(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    attempt = _start_review(client)
    resp = _submit_review(client, attempt["attempt_id"], "not-a-number")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["schedule"]["interval_index"] == 0
    assert body["schedule"]["due_date"] == "2026-12-03"
    assert body["schedule"]["last_kind"] == "unverified"


def test_submit_review_is_one_shot(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    attempt = _start_review(client)
    answer = _attempt_answers(store, attempt["attempt_id"])
    resp = _submit_review(client, attempt["attempt_id"], answer)
    assert resp.status_code == 200
    resp2 = _submit_review(client, attempt["attempt_id"], answer)
    assert resp2.status_code == 409


def test_submit_review_atomic_without_schedule(client, store, clock):
    """If the schedule row is missing, the grade must not persist (same transaction)."""
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    attempt = _start_review(client)
    # Simulate a state where the schedule vanished (e.g. data corruption):
    conn = store._connect()
    try:
        conn.execute("DELETE FROM review_schedules WHERE skill_id = 'sn.counting'")
        conn.commit()
    finally:
        conn.close()
    answer = _attempt_answers(store, attempt["attempt_id"])
    resp = _submit_review(client, attempt["attempt_id"], answer)
    # Either 409/422/500 (conflict / unprocessable) — the attempt must NOT be submitted
    assert resp.status_code in (409, 422, 500)
    fresh = store.require_attempt(attempt["attempt_id"])
    assert fresh["status"] == "in_progress"


# --- /api/state (real due reviews) ──────────────────────────────────────────

def test_state_lists_due_review_with_reason(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    body = client.get("/api/state").json()
    ids = [d["skill_id"] for d in body["due_reviews"]]
    assert "sn.counting" in ids
    entry = next(d for d in body["due_reviews"] if d["skill_id"] == "sn.counting")
    assert entry["reason"] == "due_for_review"
    assert entry["eligible"] is True
    assert entry["mastered"] is False
    _assert_no_private_leak(body)


def test_state_excludes_not_yet_due(client, store):
    _pass_checkpoint(client, store)
    body = client.get("/api/state").json()
    assert body["due_reviews"] == []


# --- /api/plan ───────────────────────────────────────────────────────────────

def test_plan_empty_when_nothing_due(client):
    body = client.get("/api/plan?minutes=60").json()
    assert body["slots"] == []
    assert body["deferred"] == []
    assert body["used_minutes"] == 0
    assert body["remaining_minutes"] == 60


def test_plan_rejects_invalid_capacity(client):
    resp = client.get("/api/plan?minutes=42")
    assert resp.status_code == 422


def test_plan_includes_mastered_skills_as_due_reviews(client, store, clock):
    _pass_checkpoint(client, store)
    # master: confirm on a later UTC date
    clock.set("2026-12-03T08:00:00Z")
    _pass_checkpoint(client, store, kind="confirmation")
    body = client.get("/api/plan?minutes=60").json()
    assert store.mastered("sn.counting") is True
    slots = {s["skill_id"]: s for s in body["slots"]}
    assert "sn.counting" in slots
    assert slots["sn.counting"]["mastered"] is True
    assert slots["sn.counting"]["minutes"] == 10


def test_plan_budget_defers_overflow(client, store, clock):
    # Two skills due the same day, one slot each of 10 minutes; capacity 15
    # fits only the first (stable order: counting before equal_groups).
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    _pass_checkpoint(client, store, kind="confirmation")  # masters counting
    # now equal_groups is eligible; seed it
    _pass_checkpoint(client, store, skill_id="sn.equal_groups")
    clock.set("2026-12-04T08:00:00Z")  # both due
    body = client.get("/api/plan?minutes=15").json()
    slot_ids = [s["skill_id"] for s in body["slots"]]
    deferred_ids = [s["skill_id"] for s in body["deferred"]]
    assert slot_ids == ["sn.counting"]
    assert deferred_ids == ["sn.equal_groups"]
    assert body["used_minutes"] == 10
    assert body["remaining_minutes"] == 5


# --- privacy ─────────────────────────────────────────────────────────────────

def test_review_payloads_do_not_leak_private_data(client, store, clock):
    _pass_checkpoint(client, store)
    clock.set("2026-12-03T08:00:00Z")
    # schedule / state / plan are all private-clean
    state = client.get("/api/state").json()
    _assert_no_private_leak(state)
    plan = client.get("/api/plan?minutes=60").json()
    _assert_no_private_leak(plan)
    start_body = _start_review(client)
    attempt = start_body
    _assert_no_private_leak(start_body)
    # private answer literals must not appear in the review submit response
    answer = _attempt_answers(store, attempt["attempt_id"])
    resp = _submit_review(client, attempt["attempt_id"], answer)
    assert resp.status_code == 200, resp.text
    _assert_no_private_leak(resp.json(), [answer])
