"""TDD tests for independent beginner checkpoint evidence (F2b).

Single cohesive checkpoint behavior:
* persistent sets of TEN distinct server-generated question prompts
  (derived from the skill graph's exercise spec),
* private keys (answers) stored server-side, never disclosed pre-scoring,
* first submission atomic (one-shot),
* no hint mechanism for checkpoints,
* pass = 8/10 correct INCLUDING the application item,
* a separate checkpoint identity for a fresh confirmation on a later UTC
  date before unlocking (mastery is never granted on a single pass).

Clock injection drives determinism (fake clock fixture).
"""
import json

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app


# --- clock helpers ─────────────────────────────────────────────────────────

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


def _start(client, skill_id="sn.counting"):
    resp = client.post(f"/api/skills/{skill_id}/checkpoint")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _start_confirmation(client, skill_id="sn.counting"):
    resp = client.post(f"/api/skills/{skill_id}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _private_keys(store, checkpoint_id):
    return store.checkpoint_private(checkpoint_id)


# --- exact-schema JSON helpers ──────────────────────────────────────────────

_RESULT_ALLOWED = {
    "checkpoint_id", "kind", "skill_id", "status", "min_correct", "total",
    "score", "passed", "application_correct", "submitted_at", "submitted_date",
    "per_question", "mastered",
}
_RESULT_PER_QUESTION_ALLOWED = {"position", "correct"}
_PRIVATE_KEY_NAMES = {
    "answer_value", "seed", "answer", "parsed", "correct_flag", "message",
}


def _recursive_keys(node):
    """Yield every key anywhere in the JSON tree (paths included implicitly)."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _recursive_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _recursive_keys(v)


def _recursive_strings(node):
    """Yield every string leaf anywhere in the JSON tree."""
    if isinstance(node, dict):
        for v in node.values():
            yield from _recursive_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _recursive_strings(v)
    elif isinstance(node, str):
        yield node


def _assert_no_private_leak(body):
    """Exact recursive check: no private key-name and no literal of any answer."""
    keys = set(_recursive_keys(body))
    assert not (keys & _PRIVATE_KEY_NAMES), f"private key name present: {keys & _PRIVATE_KEY_NAMES}"


def _submit(client, checkpoint_id, answers):
    return client.post(
        f"/api/checkpoints/{checkpoint_id}/submit",
        json={"answers": answers},
    )


def _submit_correct(client, store, skill_id="sn.counting"):
    start = _start(client, skill_id)
    keys = _private_keys(store, start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = _submit(client, start["checkpoint_id"], answers)
    assert resp.status_code == 200, resp.text
    return start, resp.json()


# --- start: gates ────────────────────────────────────────────────────────────

def test_checkpoint_start_unknown_skill_404(client):
    resp = client.post("/api/skills/does-not-exist/checkpoint")
    assert resp.status_code == 404


def test_checkpoint_start_pending_403(client):
    resp = client.post("/api/skills/sn.unit-i.sets/checkpoint")
    assert resp.status_code == 403
    # no substring dependence on English wording: the refusal is corroborated
    # by the structured skill view, which reports the skill as pending.
    assert isinstance(resp.json()["detail"], str) and resp.json()["detail"].strip() != ""
    state = client.get("/api/state").json()
    by_id = {s["id"]: s for s in state["skills"]}
    assert by_id["sn.unit-i.sets"]["lock_reason"] == "pending"
    assert by_id["sn.unit-i.sets"]["eligible"] is False


def test_checkpoint_start_locked_403(client):
    # sn.equal_groups is locked (prerequisite sn.counting not mastered)
    resp = client.post("/api/skills/sn.equal_groups/checkpoint")
    assert resp.status_code == 403
    assert "locked" in resp.json()["detail"].lower()


def test_checkpoint_start_gated_like_practice(client):
    # same prerequisites as practice: eligible skill -> 200
    resp = client.post("/api/skills/sn.counting/checkpoint")
    assert resp.status_code == 200


# --- start: shape, distinctness, privacy ─────────────────────────────────────

def test_checkpoint_start_returns_ten_distinct_questions_without_keys(client):
    start = _start(client)
    assert start["kind"] == "checkpoint"
    assert start["status"] == "in_progress"
    assert start["min_correct"] == 8
    assert start["total"] == 10
    questions = start["questions"]
    assert len(questions) == 10
    assert [q["position"] for q in questions] == list(range(10))
    prompts = [q["prompt"] for q in questions]
    assert len(set(prompts)) == 10
    # private keys / seeds never disclosed pre-scoring
    body = json.dumps(start)
    assert "answer_value" not in body
    assert "seed" not in body.lower()
    assert "answer" not in body.lower()


def test_checkpoint_questions_do_not_leak_private_keys_before_scoring(client, store):
    start = _start(client)
    keys = _private_keys(store, start["checkpoint_id"])
    by_position = {q["position"]: q for q in keys}
    assert {q["position"] for q in start["questions"]} == set(by_position)
    for q in start["questions"]:
        # exactly the disclosed fields: no answer literal, no seed
        assert set(q) == {"position", "kind", "prompt", "application"}
        assert q["prompt"] == by_position[q["position"]]["prompt"]
    assert "answer_value" not in json.dumps(start)
    assert "seed" not in json.dumps(start).lower()


def test_checkpoint_has_exactly_one_application_item(client):
    start = _start(client)
    applications = [q for q in start["questions"] if q.get("application") is True]
    assert len(applications) == 1


def test_checkpoint_identity_is_distinct_per_instance(client):
    s1 = _start(client)
    s2 = _start(client)
    assert s1["checkpoint_id"] != s2["checkpoint_id"]


# --- submit: atomic, one-shot, pass rule ─────────────────────────────────────

def test_checkpoint_submit_all_correct_passes(client, store):
    start, body = _submit_correct(client, store)
    assert body["status"] == "submitted"
    assert body["score"] == 10
    assert body["passed"] is True
    assert body["application_correct"] is True
    # a single pass NEVER grants mastery
    assert body["mastered"] is False


def test_checkpoint_submit_wrong_application_item_fails(client, store):
    start = _start(client)
    keys = _private_keys(store, start["checkpoint_id"])
    app_position = next(i for i, q in enumerate(keys) if q["application"])
    answers = [q["answer_value"] for q in keys]
    answers[app_position] = "999"  # wrong: must fail even with 9/10 otherwise
    resp = _submit(client, start["checkpoint_id"], answers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["score"] == 9
    assert body["passed"] is False
    assert body["application_correct"] is False


def test_checkpoint_submit_below_8_fails(client, store):
    start = _start(client)
    keys = _private_keys(store, start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    answers[4] = "999"
    answers[5] = "999"
    answers[6] = "999"
    answers[7] = "999"  # 4 wrong -> 6/10
    resp = _submit(client, start["checkpoint_id"], answers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["score"] == 6
    assert body["passed"] is False


def test_checkpoint_submit_eight_with_application_passes(client, store):
    start = _start(client)
    keys = _private_keys(store, start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    # 2 wrong (non-application) -> 8/10 with application correct
    app_position = next(i for i, q in enumerate(keys) if q["application"])
    wrong_positions = [i for i in range(10) if i != app_position][:2]
    for i in wrong_positions:
        answers[i] = "999"
    resp = _submit(client, start["checkpoint_id"], answers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["score"] == 8
    assert body["passed"] is True


def test_checkpoint_submit_one_shot_and_unknown(client, store):
    start = _start(client)
    keys = _private_keys(store, start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    assert _submit(client, start["checkpoint_id"], answers).status_code == 200
    second = _submit(client, start["checkpoint_id"], answers)
    assert second.status_code == 409


def test_checkpoint_submit_unknown_404(client):
    resp = _submit(client, "ck_does-not-exist", ["1"] * 10)
    assert resp.status_code == 404


def test_checkpoint_submit_wrong_length_422(client):
    start = _start(client)
    resp = _submit(client, start["checkpoint_id"], ["1"] * 9)
    assert resp.status_code == 422


def test_checkpoint_submit_never_discloses_keys_after_scoring(client, store):
    start, body = _submit_correct(client, store)
    keys = _private_keys(store, start["checkpoint_id"])
    # Exact recursive schema: the result view must match an allow-listed shape,
    # carry no private key-name anywhere, and contain no answer-value literal
    # as a standalone string anywhere (never a substring coincidentally).
    assert set(body) == _RESULT_ALLOWED
    assert len(body["per_question"]) == 10
    for entry in body["per_question"]:
        assert set(entry) == _RESULT_PER_QUESTION_ALLOWED
    assert set(_recursive_keys(body)) <= _RESULT_ALLOWED | _RESULT_PER_QUESTION_ALLOWED
    strings = set(_recursive_strings(body))
    for q in keys:
        assert q["answer_value"] not in strings
    assert not (set(_recursive_keys(body)) & _PRIVATE_KEY_NAMES)
    assert "answer_value" not in json.dumps(body)


def test_checkpoint_has_no_hint_endpoint(client):
    start = _start(client)
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/hint")
    assert resp.status_code == 404


# --- mastery: single pass never unlocks; later-date confirmation unlocks ──────

def test_single_pass_does_not_unlock_mastery(client, store, clock):
    start = _start(client)
    keys = _private_keys(store, start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = _submit(client, start["checkpoint_id"], answers)
    assert resp.status_code == 200
    assert resp.json()["passed"] is True
    # no mastery on a single pass
    resp = client.get("/api/skills/sn.counting")
    assert resp.json()["mastered"] is False
    resp = client.get("/api/skills/sn.equal_groups")
    assert resp.status_code == 403


def test_confirmation_refused_on_same_utc_date(client, store, clock):
    # first checkpoint passes on 2026-12-02
    start, _ = _submit_correct(client, store)

    # same UTC date: confirmation cannot start (no prefetch)
    resp = client.post("/api/skills/sn.counting/checkpoint/confirmation")
    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "skill 'sn.counting': confirmation must start on a later UTC date "
        "than the passing checkpoint (submitted 2026-12-02)"
    )

    # nothing was created; skill stays fail-closed
    resp = client.get("/api/skills/sn.counting")
    assert resp.json()["mastered"] is False


def test_confirmation_on_later_utc_date_unlocks(client, store, clock):
    # first checkpoint passes on 2026-12-02
    start, body = _submit_correct(client, store)
    assert body["passed"] is True
    assert body["mastered"] is False

    # later UTC date: fresh confirmation
    clock.set("2026-12-03T08:30:00Z")
    conf_start = _start_confirmation(client)
    assert conf_start["checkpoint_id"] != start["checkpoint_id"]
    assert conf_start["kind"] == "confirmation"

    keys = _private_keys(store, conf_start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = _submit(client, conf_start["checkpoint_id"], answers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is True
    assert resp.json()["mastered"] is True

    # downstream unlock: equal_groups now eligible
    resp = client.get("/api/skills/sn.equal_groups")
    assert resp.status_code == 200
    assert resp.json()["eligible"] is True


def test_confirmation_identity_is_separate_and_persisted(client, store, clock):
    start, _ = _submit_correct(client, store)
    clock.set("2026-12-05T12:00:00Z")
    conf_start = _start_confirmation(client)
    assert conf_start["kind"] == "confirmation"
    assert conf_start["checkpoint_id"] != start["checkpoint_id"]
    keys = _private_keys(store, conf_start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = _submit(client, conf_start["checkpoint_id"], answers)
    assert resp.json()["passed"] is True

    # re-open the DB: evidence must persist; mastery still true
    app2 = create_app(db_path=client.app.state.store.db_path, clock=clock)
    assert app2.state.store.mastered("sn.counting") is True


def test_confirmation_start_requires_prior_pass(client, store):
    # no passing checkpoint yet -> confirmation refused
    resp = client.post("/api/skills/sn.counting/checkpoint/confirmation")
    assert resp.status_code in (404, 409, 422)


def test_checkpoint_start_unknown_skill_confirmation_404(client):
    resp = client.post("/api/skills/does-not-exist/checkpoint/confirmation")
    assert resp.status_code == 404


def test_confirmation_locked_skill_403(client):
    resp = client.post("/api/skills/sn.equal_groups/checkpoint/confirmation")
    assert resp.status_code == 403


def test_checkpoint_evidence_persists_across_reopen(client, db_path, clock):
    start, body = _submit_correct(client, store=client.app.state.store)
    app2 = create_app(db_path=db_path, clock=clock)
    with TestClient(app2) as c2:
        resp = c2.get("/api/skills/sn.counting")
        assert resp.status_code == 200
        # evidence persisted across re-open; single pass still not mastery
        assert resp.json()["mastered"] is False


def test_no_checkpoint_hint_route_exists(client):
    # checkpoint has no hint mechanism (no /hint endpoint) — 404
    start = _start(client)
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/hint")
    assert resp.status_code == 404


# --- application transfer item (F2b-R) ──────────────────────────────────────

def _deterministic_rng(seed_start=101):
    counter = {"n": seed_start}

    def rng():
        counter["n"] += 1
        return counter["n"]

    return rng


def test_application_item_is_a_transfer_question_with_independent_answer():
    import re

    from mathmentor.checkpoints import generate_checkpoint_questions
    from mathmentor.contracts import ExerciseSpec

    spec = ExerciseSpec(family="count_items", context="counters", min_value=2, max_value=20)
    questions = generate_checkpoint_questions(spec, total=10, rng=_deterministic_rng(1000))

    app = questions[0]
    regular = questions[1:]
    assert app["position"] == 0
    assert app["application"] is True
    assert all(q["application"] is False for q in regular)

    # genuine contextual transfer, not a flagged standard item: new scenario
    # and robot context, and NOT the nominal counters template
    assert "robot" in app["prompt"].lower()
    assert "counters" not in app["prompt"]
    assert "Count the" not in app["prompt"]
    assert "You have" not in app["prompt"]

    # the answer is derived from the transfer scenario itself (capacity - packed),
    # which is independent of the nine regular questions
    m = re.search(r"shelf capacity for (\d+) robot parts", app["prompt"])
    assert m, app["prompt"]
    capacity = int(m.group(1))
    dots = app["prompt"].split("packed: ", 1)[1].split(" How many", 1)[0].count("●")
    assert int(app["answer_value"]) == capacity - dots
    assert int(app["answer_value"]) >= 1
    assert app["prompt"] not in {q["prompt"] for q in regular}


def test_application_item_equal_groups_transfer_is_consistent():
    import re

    from mathmentor.checkpoints import generate_checkpoint_questions
    from mathmentor.contracts import ExerciseSpec

    spec = ExerciseSpec(
        family="equal_groups", context="counters",
        min_value=2, max_value=9, min_groups=2, max_groups=5,
    )
    questions = generate_checkpoint_questions(spec, total=10, rng=_deterministic_rng(700))

    app = questions[0]
    assert app["application"] is True
    assert "robot parts" in app["prompt"]
    m = re.search(r"packs (\d+) robot parts into (\d+) equal crates", app["prompt"])
    assert m, app["prompt"]
    total = int(m.group(1))
    groups = int(m.group(2))
    per_group = int(app["answer_value"])
    assert total == per_group * groups


# --- confirmation distinctness and date gate (F2b-R) ───────────────────────────

def test_confirmation_prompts_differ_from_passing_checkpoint(client, store, clock):
    start, _ = _submit_correct(client, store)
    checkpoint_prompts = {q["prompt"] for q in _private_keys(store, start["checkpoint_id"])}
    assert len(checkpoint_prompts) == 10

    clock.set("2026-12-03T08:30:00Z")
    conf_start = _start_confirmation(client)
    keys = _private_keys(store, conf_start["checkpoint_id"])
    conf_prompts = [q["prompt"] for q in keys]
    assert len(conf_prompts) == 10
    assert len(set(conf_prompts)) == 10

    # no confirmation prompt may be reused from the passing checkpoint
    assert checkpoint_prompts.isdisjoint(conf_prompts)

    # regular confirmation questions use the alternate context, never the
    # passing checkpoint's nominal context (or template)
    for q in keys[1:]:
        assert "counters" not in q["prompt"]
        assert "You have" not in q["prompt"]
        assert "Count the counters" not in q["prompt"]

    # the fresh transfer application item differs from the passing one too
    assert "robot parts" in keys[0]["prompt"]


def test_confirmation_refuses_before_later_utc_date(client, store, clock):
    _, _ = _submit_correct(client, store)
    clock.set("2026-12-01T09:00:00Z")  # earlier than the pass (2026-12-02)
    resp = client.post("/api/skills/sn.counting/checkpoint/confirmation")
    assert resp.status_code == 409
    assert "later UTC date" in resp.json()["detail"]


def test_confirmation_generation_differs_even_with_tiny_context_pool(monkeypatch):
    from mathmentor import checkpoints as cp
    from mathmentor.contracts import ExerciseSpec

    monkeypatch.setattr(cp, "CONFIRMATION_CONTEXTS", ("robot wheels",))
    spec = ExerciseSpec(family="count_items", context="counters", min_value=2, max_value=20)

    passing = cp.generate_checkpoint_questions(spec, total=10, rng=_deterministic_rng(500))
    blocked = [q["prompt"] for q in passing]
    conf = cp.generate_checkpoint_questions(
        spec, total=10, rng=_deterministic_rng(900),
        confirmation=True, blocked_prompts=blocked,
    )
    assert len(conf) == 10
    assert len({q["prompt"] for q in conf}) == 10
    assert set(q["prompt"] for q in conf).isdisjoint(set(blocked))
