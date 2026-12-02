"""Behavioral tests for prompt-scoped expanded-form grading (ALG-04).

The graph's symbolic_equivalence prompts author an expanded-form intent
("Expand the following algebraic expression: <factored>"). Under that intent
the answer must be fully expanded — equivalent expanded sums in any order,
benign parentheses and rational/decimal coefficients pass; copied prompt
forms, unexpanded products, powers of variable-bearing sums and partial
expansions are rejected. Every path (practice, review, checkpoint,
confirmation) shares one rule.
"""
import json
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.contracts import AnswerSpec, ExerciseSpec
from mathmentor.content import generate_question
from mathmentor.grading import grade_answer_spec, grade_expression
from mathmentor.symbolic import compare_expressions

SKILL_ID = "sn.unit-ii.symbolic-equivalence"
FACTOR_RE = re.compile(r"(?:\d+\*)?\(x \+ \d+\)(?:\*\(x \+ \d+\))+")


def factored_part(prompt: str) -> str:
    """The factored target embedded in any authored symbolic prompt."""
    m = FACTOR_RE.search(prompt)
    return m.group(0) if m else prompt
EXPECTED = "x^2 + 5*x + 6"  # fully expanded canonical of (x + 2)*(x + 3)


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


def _spec(min_value=2, max_value=3):
    return ExerciseSpec(
        family="symbolic_equivalence",
        context="algebraic expression",
        min_value=min_value,
        max_value=max_value,
    )


def _unlock_skill(client, store, clock, skill_id):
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


# --- engine-level: an expanded-form intent over the shared engine ─────────────

def test_expanded_intent_accepts_canonical_and_reordered_sums():
    for raw in (
        "x^2 + 5*x + 6",
        "6 + 5*x + x^2",
        "x^2 + 6 + 5*x",
        "  x^2 + 5*x + 6  ",
    ):
        r = grade_expression(EXPECTED, raw, intent="expanded")
        assert r.correct is True, raw
        assert r.status == "equivalent", raw
        assert r.parsed is not None, raw
        assert r.parsed.strip() == raw.strip(), raw


def test_expanded_intent_accepts_benign_parentheses_and_rational_coefficients():
    # benign parentheses + grouping inside an expanded sum
    for raw in (
        "(x^2) + (5*x) + (6)",
        "(x^2 + 2*x) + (3*x + 6)",
        "(6) + (x^2) + (5*x)",
        "x^2 + 5*x + (6 + 0)",
    ):
        r = grade_expression(EXPECTED, raw, intent="expanded")
        assert r.status == "equivalent", raw
        assert r.correct is True, raw
    # rational/decimal coefficients (expected whose coefficients are non-integer)
    scaled = "0.5*x^2 + 1.5*x + 1"
    for raw in (
        "1/2*x^2 + 3/2*x + 1",
        "1/2*(x^2) + 3/2*(x) + 1",
        "0.5*x^2 + 1.5*x + 1",
        "1.5*x + 0.5*x^2 + 1",
    ):
        r = grade_expression(scaled, raw, intent="expanded")
        assert r.status == "equivalent", raw
        assert r.correct is True, raw


def test_expanded_intent_accepts_unit_coefficient_grouping():
    r = grade_expression(EXPECTED, "1*x^2 + 5*x + 6", intent="expanded")
    assert r.status == "equivalent"


def test_expanded_intent_rejects_equivalent_but_unexpanded_answers():
    # all of these are equivalent to EXPECTED as functions — but not expanded
    for raw in (
        "(x + 2)*(x + 3)",                # the copied factored prompt
        "(x + 3)*(x + 2)",                # same product, reordered factors
        "x*(x + 3) + 2*(x + 3)",          # partial expansion (distribute x)
        "x*(x + 1) + 4*x + 6",           # partial expansion (different shape)
    ):
        r = grade_expression(EXPECTED, raw, intent="expanded")
        assert r.correct is False, raw
        assert r.status == "wrong", raw
        assert r.parsed is not None, raw  # graded, never unverified
        assert "expanded" in r.message.lower(), raw
        assert "different rational functions" not in r.message, raw

    # other unexpanded shapes paired with the matching expected values so the
    # two sides agree as functions, but the answer stays unexpanded
    for scaled, unexpanded in (
        ("x^2 + 4*x + 4", "(x + 2)^2"),
        ("2*x^2 + 10*x + 12", "2*(x + 2)*(x + 3)"),
        ("2*x^2 + 6*x + 4", "2*(x + 1)*(x + 2)"),
        ("x^2 + 8*x + 16", "(x + 4)^2"),
    ):
        r = grade_expression(scaled, unexpanded, intent="expanded")
        assert r.correct is False, (scaled, unexpanded)
        assert r.status == "wrong", (scaled, unexpanded)
        assert "expanded" in r.message.lower(), (scaled, unexpanded)
        assert "different rational functions" not in r.message, (scaled, unexpanded)


def test_expanded_intent_rejects_equivalent_prompt_copy_with_distinct_message():
    r = grade_expression(EXPECTED, "(x + 2)*(x + 3)", intent="expanded")
    assert r.status == "wrong"
    assert r.correct is False
    assert r.parsed == "(x + 2)*(x + 3)"
    # the learner gave an equivalent answer, in the wrong form — the feedback
    # must distinguish that from a genuinely different function
    assert "equivalent" in r.message.lower()
    assert "expanded" in r.message.lower()
    assert "different rational functions" not in r.message


def test_expanded_intent_rejects_genuinely_wrong_functions_with_function_message():
    # wrong functions must NOT be reported as a form failure
    for raw in (
        "x^2 + 4*x + 6",
        "x^2 + 5*x + 7",
        "2*(x + 3)",
        "(x + 2)*(x + 2)",
    ):
        r = grade_expression(EXPECTED, raw, intent="expanded")
        assert r.correct is False, raw
        assert r.status == "wrong", raw
        assert "different rational functions" in r.message, raw


def test_expanded_intent_never_raises_and_preserves_unsupported_semantics():
    for raw in ("", "   ", "garbage!!", "x^2 + 3/0", "y", "(((((", "x" * 300, "x^21"):
        r = grade_expression(EXPECTED, raw, intent="expanded")
        assert r.correct is False, raw
        assert r.status == "unsupported", raw
        assert r.parsed is None, raw
    # misconfigured expected is still a build-time error
    with pytest.raises(ValueError):
        grade_expression("", "x", intent="expanded")
    with pytest.raises(ValueError):
        grade_expression(123, "x", intent="expanded")
    with pytest.raises(ValueError):
        grade_expression("(x + 2)*(x + 3)", "x", intent="expanded")  # non-expanded expected


def test_expanded_intent_required_value_must_be_authored_expanded():
    from mathmentor.symbolic import compare_expanded_expressions

    with pytest.raises(ValueError):
        compare_expanded_expressions("(x + 2)*(x + 3)", "x^2 + 5*x + 6")


# --- content/generation path ─────────────────────────────────────────────────

def test_generated_symbolic_question_carries_expanded_intent():
    q = generate_question(_spec(), 1)
    assert q.answer.kind == "expression"
    assert q.answer.intent == "expanded"
    # the canonical key really is expanded and the prompt carries the factored form
    assert q.prompt.split(": ", 1)[1].count("(x +") >= 2
    from mathmentor.symbolic import is_expanded_form, parse_expression

    assert is_expanded_form(parse_expression(q.answer.value))


# --- graph authored answers carry the authored intent ─────────────────────────

def test_graph_symbolic_questions_author_expanded_intent():
    from mathmentor.graph import load_graph

    graph = load_graph("data/curriculum/cbse-041-2026-27.graph.json")
    found = 0
    for q in graph.questions.values():
        if q.skill_id == SKILL_ID:
            assert q.answer.kind == "expression"
            assert q.answer.intent == "expanded"
            found += 1
    assert found == 10


def test_graph_rejects_symbolic_question_with_bad_or_missing_intent():
    from mathmentor.graph import validate_graph_structural

    with open("data/curriculum/cbse-041-2026-27.graph.json", encoding="utf-8") as f:
        raw = json.load(f)
    for q in raw["questions"]:
        if q["skill_id"] == SKILL_ID:
            # missing intent must be rejected
            del q["answer"]["intent"]
            with pytest.raises(Exception):
                validate_graph_structural(raw)
            q["answer"]["intent"] = "expanded"
            # unsupported intent value must be rejected
            q["answer"]["intent"] = "factored"
            with pytest.raises(Exception):
                validate_graph_structural(raw)
            q["answer"]["intent"] = "expanded"
            # a non-expanded expected key must be rejected
            orig = q["answer"]["value"]
            q["answer"]["value"] = "(x + 2)*(x + 3)"
            with pytest.raises(Exception):
                validate_graph_structural(raw)
            q["answer"]["value"] = orig
            break


# --- practice path (HTTP) ────────────────────────────────────────────────────

def test_practice_rejects_copied_factored_prompt(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    factored = factored_part(attempt["prompt"])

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


def test_practice_accepts_canonical_expanded_answer(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    keys = store.get_attempt(attempt["attempt_id"])
    expected = keys["answer_value"]

    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": expected},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["correct"] is True
    assert resp.json()["verified"] is True


def test_practice_rejects_partial_expansion_answer(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    # expand only the leading factor of the copied factored prompt — a
    # partial expansion that remains function-equivalent to the answer
    factored = factored_part(attempt["prompt"])
    lead_m = re.match(r"(\d+)\*(.*)", factored)
    lead = int(lead_m.group(1)) if lead_m else 1
    rest = lead_m.group(2) if lead_m else factored
    consts = re.findall(r"x \+ (\d+)", rest)
    if len(consts) == 2:
        partial = f"{lead}*x*(x + {consts[1]}) + {lead}*{consts[0]}*(x + {consts[1]})"
    else:
        tail = "*".join(f"(x + {c})" for c in consts[1:])
        partial = f"{lead}*x*{tail} + {lead}*{consts[0]}*{tail}"

    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": partial},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["correct"] is False
    assert body["verified"] is False
    assert body["graded"] is True
    assert "expanded" in body["message"].lower()


# --- review path (HTTP) ──────────────────────────────────────────────────────

def test_review_rejects_copied_factored_prompt(client, store, clock):
    _unlocked_client(client, store, clock)
    _unlock_skill(client, store, clock, SKILL_ID)
    clock.set("2026-12-20T09:00:00Z")
    resp = client.post(f"/api/reviews/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    factored = factored_part(attempt["prompt"])
    resp = client.post(f"/api/reviews/{attempt['attempt_id']}/submit",
                       json={"answer": factored})
    assert resp.status_code == 200, resp.text
    assert resp.json()["correct"] is False
    assert resp.json()["verified"] is False
    assert "expanded" in resp.json()["message"].lower()


# --- checkpoint copying can't unlock (HTTP) ──────────────────────────────────

def test_checkpoint_copied_factored_prompts_cannot_pass(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    prompts = [q["prompt"] for q in start["questions"]]
    answers = [factored_part(p) for p in prompts]
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit",
                       json={"answers": answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is False
    assert resp.json()["score"] == 0
    assert resp.json()["application_correct"] is False


def test_checkpoint_confirmation_copied_factored_prompts_cannot_pass(client, store, clock):
    _unlocked_client(client, store, clock)
    clock.set("2026-12-10T10:00:00Z")
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    start = resp.json()
    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit",
                       json={"answers": answers})
    assert resp.json()["passed"] is True

    clock.set("2026-12-11T08:00:00Z")
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    conf = resp.json()
    # copying each prompt's factored part back must not pass
    answers = [factored_part(q["prompt"]) for q in conf["questions"]]
    resp = client.post(f"/api/checkpoints/{conf['checkpoint_id']}/submit",
                       json={"answers": answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is False
    assert resp.json()["score"] == 0


def test_checkpoint_expanded_answers_still_pass(client, store, clock):
    _unlocked_client(client, store, clock)
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    start = resp.json()
    keys = store.checkpoint_private(start["checkpoint_id"])
    answers = [q["answer_value"] for q in keys]
    resp = client.post(f"/api/checkpoints/{start['checkpoint_id']}/submit",
                       json={"answers": answers})
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is True
    assert resp.json()["score"] == 10


# --- generic expression equivalence is untouched ──────────────────────────────

def test_generic_expression_equivalence_is_unchanged_for_identical_pairs():
    r_gen = compare_expressions(EXPECTED, EXPECTED)
    assert r_gen.status == "equivalent"
    r_gen2 = compare_expressions(EXPECTED, "(x + 2)*(x + 3)")
    assert r_gen2.status == "equivalent"

    # the expanded-intent dispatch does not bypass the intent rule
    r_exp = grade_answer_spec(
        AnswerSpec(kind="expression", value=EXPECTED, intent="expanded"),
        "(x + 2)*(x + 3)",
    )
    assert r_exp.correct is False
    assert r_exp.status == "wrong"
    assert "expanded" in r_exp.message.lower()


# --- ALG-04C: ordinary scalar division + undistributed negation ─────────────────

def test_expanded_intent_accepts_scalar_division_monomials():
    # x/2 and x^2/2 are expanded rational-coefficient monomials — equivalent to
    # (1/2)*x and (1/2)*x^2; constant nonzero denominator, monomial numerator.
    for expected, raw in (
        ("1/2*x + 1", "x/2 + 1"),
        ("1/2*x^2 + 1/2*x + 1", "x^2/2 + x/2 + 1"),
        ("1/2*x + 1/4*x", "x/2 + x/4"),
        ("1/6*x", "(x/2)/3"),
    ):
        r = grade_expression(expected, raw, intent="expanded")
        assert r.status == "equivalent", raw
        assert r.correct is True, raw
        assert r.parsed is not None, raw
        assert "expanded" in r.message.lower(), raw


def test_expanded_intent_rejects_nonmonomial_numerator_over_constant_denominator():
    # (x+1)/2 is NOT a monomial — the numerator is a sum, not a monomial.
    r = grade_expression("1/2*x + 1/2", "(x + 1)/2", intent="expanded")
    assert r.status == "wrong"
    assert r.correct is False
    assert "expanded" in r.message.lower()
    assert "different rational functions" not in r.message


def test_expanded_form_rejects_variable_denominators():
    from mathmentor.symbolic import is_expanded_form, parse_expression

    for raw in ("x/(x + 1)", "2/x", "x/(2*x)"):
        assert is_expanded_form(parse_expression(raw)) is False, raw


def test_expanded_intent_accepts_natural_subtraction_but_rejects_undistributed_minus():
    # Natural subtraction of terms stays expanded.
    r = grade_expression("-x - 1", "(-x) - 1", intent="expanded")
    assert r.status == "equivalent"
    assert r.correct is True
    assert r.parsed is not None

    # -(x+1) is function-equivalent to -x - 1 but NOT fully expanded:
    # the minus has not been distributed; the sum it wraps is a variable-bearing sum.
    r2 = grade_expression("-x - 1", "-(x + 1)", intent="expanded")
    assert r2.status == "wrong"
    assert r2.correct is False
    assert r2.parsed is not None
    assert "expanded" in r2.message.lower()
    assert "different rational functions" not in r2.message


def test_expanded_intent_rejects_undistributed_minus_around_sum_as_expected():
    from mathmentor.symbolic import is_expanded_form, parse_expression

    assert is_expanded_form(parse_expression("-(x + 1)")) is False
    # -(x+1) is a non-expanded expected value — a misconfiguration, not a learner failure.
    with pytest.raises(ValueError):
        grade_expression("-(x + 1)", "-x - 1", intent="expanded")


def test_undistributed_negation_equivalent_in_generic_mode():
    # generic equivalence (no expanded-form intent) still accepts both forms
    r_generic = compare_expressions("-x - 1", "-(x + 1)")
    assert r_generic.status == "equivalent"
    r_generic2 = compare_expressions("-(x + 1)", "(-x) - 1")
    assert r_generic2.status == "equivalent"


def test_expanded_form_accepts_monomial_term_negation():
    from mathmentor.symbolic import is_expanded_form, parse_expression

    # a minus distributed over a single term (e.g. -x, -(2*x), -x/2) is expanded
    for raw in ("-x", "-(2*x)", "-(x/2)", "-((x^2))"):
        assert is_expanded_form(parse_expression(raw)) is True, raw
