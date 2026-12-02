"""TDD tests for the bounded symbolic algebra skill (F3b).

Covers:
* the symbolic_equivalence generator (determinism, boundedness, answer
  equals its factored prompt as a function, distinct prompts across seeds)
* spec validation (degree bounds 2..3, no group bounds, strict rejection)
* grading through the shared dispatch (equivalent / wrong / unsupported,
  never raising, wrong vs unsupported never conflated)
* the graph (the new skill loads, its checkpoint is consistent)
* checkpoint flow for the new skill (10 distinct prompts, position-0
  transfer item, all-correct pass, wrong application item fails, one-shot,
  confirmation on a later UTC date, private keys never leaked)
* the full practice path over HTTP (submit the canonical expanded key → correct;
  submit the copied factored prompt → rejected as wrong-form)
"""
import json

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.contracts import AnswerSpec, ExerciseSpec
from mathmentor.content import (
    ANSWER_KIND_FOR_FAMILY,
    SUPPORTED_FAMILIES,
    _symbolic_question_dict,
    generate_question,
    generate_variants,
)
from mathmentor.errors import GraphValidationError
from mathmentor.grading import grade_answer_spec, grade_expression
from mathmentor.graph import load_graph
from mathmentor.symbolic import compare_expressions

SKILL_ID = "sn.unit-ii.symbolic-equivalence"


def _spec(min_value=2, max_value=3, min_groups=None, max_groups=None):
    return ExerciseSpec(
        family="symbolic_equivalence",
        context="algebraic expression",
        min_value=min_value,
        max_value=max_value,
        min_groups=min_groups,
        max_groups=max_groups,
    )


# --- generator ──────────────────────────────────────────────────────────────

def test_symbolic_generator_is_deterministic_for_same_seed():
    a = generate_variants(_spec(), seeds=[1, 2, 3])
    b = generate_variants(_spec(), seeds=[1, 2, 3])
    assert a == b


def test_symbolic_generator_prompt_carries_factored_form_and_answer_is_equivalent():
    for seed in range(1, 25):
        q = generate_question(_spec(), seed)
        assert q.kind == "symbolic_equivalence"
        assert q.answer.kind == "expression"
        factored = q.prompt.split(": ", 1)[1]
        r = compare_expressions(q.answer.value, factored)
        assert r.status == "equivalent"
        assert r.correct is True


def test_symbolic_generator_degrees_are_bounded_to_spec():
    for seed in range(1, 40):
        q = generate_question(_spec(), seed)
        factored = q.prompt.split(": ", 1)[1]
        degree = factored.count("(x +")
        assert 2 <= degree <= 3


def test_symbolic_generator_distinct_seeds_give_distinct_prompts():
    variants = generate_variants(_spec(), seeds=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    prompts = [v.prompt for v in variants]
    assert len(prompts) == len(set(prompts))


def test_symbolic_generator_question_carries_stable_id_and_kind():
    q = generate_question(_spec(), 7)
    assert q.id == "q.symbolic_equivalence.7"
    assert q.kind == "symbolic_equivalence"


def test_symbolic_generator_answer_kind_matches_family_mapping():
    assert ANSWER_KIND_FOR_FAMILY["symbolic_equivalence"] == "expression"


def test_symbolic_generator_spec_validation_rejects_bad_bounds():
    with pytest.raises(GraphValidationError):
        generate_question(_spec(min_value=1, max_value=3), 1)
    with pytest.raises(GraphValidationError):
        generate_question(_spec(min_value=2, max_value=4), 1)
    with pytest.raises(GraphValidationError):
        generate_question(_spec(min_value=3, max_value=2), 1)


def test_symbolic_generator_spec_validation_rejects_group_bounds():
    with pytest.raises(GraphValidationError):
        generate_question(_spec(min_value=2, max_value=3, min_groups=2, max_groups=3), 1)


def test_symbolic_generator_spec_validation_rejects_unknown_family():
    with pytest.raises(GraphValidationError):
        generate_question(
            ExerciseSpec(family="nope", context="x", min_value=1, max_value=2), 1
        )


def test_symbolic_question_dict_transfer_template_shares_shape():
    standard = _symbolic_question_dict(_spec(), 1, prompt_template="standard")
    transfer = _symbolic_question_dict(_spec(), 1, prompt_template="transfer")
    assert standard["kind"] == transfer["kind"] == "symbolic_equivalence"
    assert transfer["prompt"] != standard["prompt"]
    assert "robotics workshop" in transfer["prompt"]
    assert "Expand the following" in standard["prompt"]


def test_symbolic_question_dict_confirmation_template_uses_alternate_context():
    q = _symbolic_question_dict(
        _spec(), 1, prompt_template="confirmation", context="lab notebook"
    )
    assert "lab notebook" in q["prompt"]
    assert "Expand the following" not in q["prompt"]


def test_symbolic_question_dict_confirmation_requires_context():
    with pytest.raises(GraphValidationError):
        _symbolic_question_dict(_spec(), 1, prompt_template="confirmation")


# --- grading ────────────────────────────────────────────────────────────────

def test_expression_grading_equivalent_any_form():
    expected = "x^2 + 5*x + 6"
    for raw in ("x^2 + 5*x + 6", "(x + 2)*(x + 3)", "(x + 3)*(x + 2)", "x^2 + 5*x + 6 "):
        r = grade_expression(expected, raw)
        assert r.correct is True
        assert r.status == "equivalent"
        assert r.parsed is not None and r.parsed.strip() == raw.strip()
        assert r.expected == expected
        assert r.message


def test_expression_grading_wrong_vs_unsupported_are_distinct():
    expected = "x^2 + 5*x + 6"
    wrong = grade_expression(expected, "x^2 + 4*x + 6")
    assert wrong.correct is False
    assert wrong.status == "wrong"
    assert wrong.parsed == "x^2 + 4*x + 6"

    unsupported = grade_expression(expected, "garbage!!")
    assert unsupported.correct is False
    assert unsupported.status == "unsupported"
    assert unsupported.parsed is None

    # two distinct results, never conflated
    assert wrong.status != unsupported.status


def test_expression_grading_never_raises_for_learner_input():
    for raw in ("", "   ", "x/2", "y", "x^99", "(((((", "a*b", "x + x + x + x", "x" * 500):
        try:
            r = grade_expression("x^2 + 5*x + 6", raw)
        except Exception as exc:  # must never raise
            raise AssertionError(f"grade_expression raised for {raw!r}: {exc}")
        assert r.correct is False
        assert r.status in ("wrong", "unsupported")


def test_expression_grading_misconfigured_expected_raises():
    with pytest.raises(ValueError):
        grade_expression("", "x")
    with pytest.raises(ValueError):
        grade_expression(123, "x")


def test_expression_grading_via_shared_dispatch():
    r = grade_answer_spec(AnswerSpec(kind="expression", value="x^2 + 5*x + 6"), "(x + 2)*(x + 3)")
    from mathmentor.contracts import ExpressionResult

    assert isinstance(r, ExpressionResult)
    assert r.correct is True
    assert r.status == "equivalent"


def test_shared_dispatch_rejects_unknown_answer_kind():
    with pytest.raises(ValueError):
        grade_answer_spec(AnswerSpec(kind="nope", value="x"), "x")


# --- graph ──────────────────────────────────────────────────────────────────

def test_graph_loads_with_symbolic_skill():
    graph = load_graph("data/curriculum/cbse-041-2026-27.graph.json")
    skill = graph.skills[SKILL_ID]
    assert skill.status == "playable"
    assert skill.strand == "unit-ii"
    assert skill.prerequisites == ("sn.equal_groups",)
    assert skill.exercise_spec is not None
    assert skill.exercise_spec.family == "symbolic_equivalence"
    assert skill.exercise_spec.min_value == 2
    assert skill.exercise_spec.max_value == 3
    checkpoint = graph.checkpoints["ckpt.symbolic-equivalence"]
    assert checkpoint.skill_id == SKILL_ID
    assert checkpoint.min_correct == 8
    assert checkpoint.total == 10


def test_graph_symbolic_checkpoint_question_ids_are_consistent():
    graph = load_graph("data/curriculum/cbse-041-2026-27.graph.json")
    checkpoint = graph.checkpoints["ckpt.symbolic-equivalence"]
    assert len(checkpoint.question_ids) == 10
    for qid in checkpoint.question_ids:
        question = graph.questions[qid]
        assert question.skill_id == SKILL_ID
        assert question.kind == "symbolic_equivalence"
        assert question.answer.kind == "expression"


def test_graph_rejects_symbolic_skill_with_bad_degree_bounds():
    from mathmentor.graph import validate_graph_structural
    from mathmentor.graph import load_graph as _load

    with open("data/curriculum/cbse-041-2026-27.graph.json", encoding="utf-8") as f:
        raw = json.load(f)
    for skill in raw["skills"]:
        if skill["id"] == SKILL_ID:
            skill["exercise_spec"]["min_value"] = 1  # below the beginner degree floor
            with pytest.raises(Exception):
                validate_graph_structural(raw)
            skill["exercise_spec"]["min_value"] = 2
            skill["exercise_spec"]["max_value"] = 4  # above the bound
            with pytest.raises(Exception):
                validate_graph_structural(raw)
            skill["exercise_spec"]["max_value"] = 3
            skill["exercise_spec"]["min_groups"] = 2  # group bounds must not be present
            with pytest.raises(Exception):
                validate_graph_structural(raw)
            break


# --- checkpoint flow (HTTP level, through the real API) ─────────────────────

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


def _unlock_skill(client, store, clock, skill_id):
    """Pass checkpoint + confirmation on a later date (the only mastery path)."""
    from datetime import date, timedelta

    resp = client.post(f"/api/skills/{skill_id}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit", json={"answers": answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is True
    passed_date = resp.json()["submitted_date"]
    next_day = (date.fromisoformat(passed_date) + timedelta(days=1)).isoformat()
    clock.set(f"{next_day}T08:00:00Z")
    resp = client.post(f"/api/skills/{skill_id}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    conf = resp.json()
    conf_keys = store.checkpoint_private(conf["checkpoint_id"])
    conf_answers = [q["answer_value"] for q in conf_keys]
    resp = client.post(f"/api/checkpoints/{conf['checkpoint_id']}/submit", json={"answers": conf_answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is True


def _unlocked_client(client, store, clock):
    _unlock_skill(client, store, clock, "sn.counting")
    _unlock_skill(client, store, clock, "sn.equal_groups")


def test_checkpoint_start_refused_when_skill_is_locked(client):
    # the symbolic skill is locked before equal_groups is mastered
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 403


def test_checkpoint_start_and_submit_all_correct_passes(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    assert start["kind"] == "checkpoint"
    assert start["total"] == 10
    assert start["min_correct"] == 8
    questions = start["questions"]
    prompts = [q["prompt"] for q in questions]
    assert len(prompts) == len(set(prompts))
    assert sum(1 for q in questions if q["application"]) == 1
    application = next(q for q in questions if q["application"])
    assert application["position"] == 0
    # private keys are not disclosed before scoring
    keys = set(_recursive_keys(start))
    assert not (keys & {"answer_value", "seed", "answer", "parsed"})

    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit", json={"answers": answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is True
    assert resp.json()["score"] == 10


def _recursive_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _recursive_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _recursive_keys(v)


def test_checkpoint_wrong_application_item_fails(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    start = resp.json()
    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    answers[0] = "0"  # application item deliberately wrong
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit", json={"answers": answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is False
    assert resp.json()["application_correct"] is False


def test_checkpoint_below_min_correct_fails(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    start = resp.json()
    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    # force exactly 7 correct: corrupt 3 regular questions (keep application correct)
    answers[1] = "zzz"
    answers[2] = "zzz"
    answers[3] = "zzz"
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit", json={"answers": answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is False
    assert resp.json()["score"] == 7


def test_checkpoint_one_shot(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    start = resp.json()
    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit", json={"answers": answers})
    assert resp.status_code == 200
    assert resp.json()["passed"] is True
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit", json={"answers": answers})
    assert resp.status_code == 409


def test_confirmation_flow_unlocks_mastery(client, store, clock):
    _unlocked_client(client, store, clock)
    clock.set("2026-12-10T10:00:00Z")
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit", json={"answers": answers})
    assert resp.json()["passed"] is True
    # single pass never grants mastery
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.json()["mastered"] is False

    clock.set("2026-12-11T08:00:00Z")
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    conf = resp.json()
    assert conf["checkpoint_id"] != start["checkpoint_id"]
    assert conf["kind"] == "confirmation"
    conf_keys = store.checkpoint_private(conf["checkpoint_id"])
    conf_answers = [q["answer_value"] for q in conf_keys]
    resp = client.post(f"/api/checkpoints/{conf['checkpoint_id']}/submit", json={"answers": conf_answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is True
    assert resp.json()["mastered"] is True


def test_confirmation_prompts_differ_from_checkpoint(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    start = resp.json()
    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit", json={"answers": answers})
    assert resp.json()["passed"] is True
    clock.set("2026-12-15T09:00:00Z")
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    conf = resp.json()
    checkpoint_prompts = {q["prompt"] for q in start["questions"]}
    conf_prompts = {q["prompt"] for q in conf["questions"]}
    assert checkpoint_prompts.isdisjoint(conf_prompts)
    # application items differ too
    assert start["questions"][0]["prompt"] != conf["questions"][0]["prompt"]


# --- practice path (HTTP) ───────────────────────────────────────────────────

def test_practice_accepts_canonical_expanded_answer_as_correct(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    assert attempt["skill_id"] == SKILL_ID
    assert attempt["kind"] == "symbolic_equivalence"

    # answer via the private key (canonical expanded form accepted)
    keys = store.get_attempt(attempt["attempt_id"])
    assert keys is not None
    expected = keys["answer_value"]
    r = compare_expressions(expected, expected)
    assert r.correct is True

    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": expected},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["correct"] is True
    assert resp.json()["graded"] is True
    assert resp.json()["verified"] is True


def test_practice_wrong_answer_scores_unverified_or_graded_wrong(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/practice/{SKILL_ID}")
    attempt = resp.json()
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": "garbage!!"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["correct"] is False
    # unparseable: graded False (never "verified")
    assert resp.json()["verified"] is False


def test_practice_factored_prompt_copy_scores_incorrect_with_form_message(client, store, clock):
    """The expanded-form intent rejects the copied factored prompt."""
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/practice/{SKILL_ID}")
    attempt = resp.json()
    # answer in the factored prompt form — the lesson asks for the expansion
    factored = attempt["prompt"].split(": ", 1)[1]
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": factored},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["correct"] is False
    assert body["verified"] is False
    assert body["graded"] is True
    assert "expanded" in body["message"].lower()


def test_practice_wrong_form_grades_wrong_not_unverified(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/practice/{SKILL_ID}")
    attempt = resp.json()
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": "x^2 + 0*x + 0"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["correct"] is False
    assert body["verified"] is False
    # parseable wrong answers are graded, never conflated with unverified
    assert body["graded"] is True
