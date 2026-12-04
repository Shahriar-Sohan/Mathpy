"""FOUND-04F dispatch tests: the decimal_place_value family behind the question contract.

RED expectation: ``content.py`` does not register ``decimal_place_value`` yet,
so the tests below currently fail on the unknown exercise family.

Contract under test:

* ``decimal_place_value`` is a supported family whose answer kind is the exact
  ``fraction`` answer kind, graded by the existing shared rational grader;
* ``generate_question`` maps an integer seed through ``str(seed)`` to
  ``generate_decimal_place_value(seed)``, preserving the authored prompt and
  exact decimal ``answer_literal`` under id ``q.decimal_place_value.<seed>``
  with no answer intent;
* the fixed denominator envelope is EXACTLY ``min_value=10, max_value=100`` —
  the generator draws only 10 or 100, so no other choice is allowed. Bounds
  are strict non-bool ints and no group bounds are carried;
* ``attach_skill`` preserves the generated question.
"""
import pytest

from mathmentor.contracts import AnswerSpec, ExerciseSpec, Question
from mathmentor.content import (
    ANSWER_KIND_FOR_FAMILY,
    SUPPORTED_FAMILIES,
    attach_skill,
    generate_question,
)
from mathmentor.decimal_place_value import generate_decimal_place_value
from mathmentor.errors import GraphValidationError
from mathmentor.grading import grade_answer_spec
from mathmentor.graph import QUESTION_KINDS


def _spec(min_value=10, max_value=100, min_groups=None, max_groups=None):
    return ExerciseSpec(
        family="decimal_place_value",
        context="tenths and hundredths",
        min_value=min_value,
        max_value=max_value,
        min_groups=min_groups,
        max_groups=max_groups,
    )


# --- supported-family registration -------------------------------------------

def test_decimal_place_value_is_a_supported_family_with_exact_fraction_answers():
    assert "decimal_place_value" in SUPPORTED_FAMILIES
    assert "decimal_place_value" in QUESTION_KINDS
    assert ANSWER_KIND_FOR_FAMILY["decimal_place_value"] == "fraction"


# --- question shape and determinism ------------------------------------------

@pytest.mark.parametrize("seed", [0, 1, 2, 7, 31, 36, 42, 987654])
def test_generate_question_matches_the_generator_exactly(seed):
    parts = generate_decimal_place_value(str(seed))
    question = generate_question(_spec(), seed)
    assert question == Question(
        id=f"q.decimal_place_value.{seed}",
        skill_id="",
        kind="decimal_place_value",
        prompt=parts.prompt,
        answer=AnswerSpec(kind="fraction", value=parts.answer_literal),
        seed=seed,
    )
    assert question.answer.intent is None
    assert question == generate_question(_spec(), seed)


# --- representative known cases grading through the shared rational grader ----

def test_known_zero_tenths_case_grades_exactly():
    # Seed 36 draws 5/100, rendering "0.05" (zero tenths).
    parts = generate_decimal_place_value("36")
    assert (parts.numerator, parts.denominator, parts.answer_literal) == (5, 100, "0.05")
    question = generate_question(_spec(), 36)
    assert question.answer == AnswerSpec(kind="fraction", value="0.05")
    assert "5/100" in question.prompt
    assert grade_answer_spec(question.answer, "0.05").correct is True
    # equivalent exact fraction, and its reduced form, are accepted
    assert grade_answer_spec(question.answer, "5/100").correct is True
    assert grade_answer_spec(question.answer, "1/20").correct is True
    # a wrong factor-ten answer is rejected
    assert grade_answer_spec(question.answer, "0.5").correct is False


def test_known_trailing_zero_case_grades_exactly():
    # Seed 31 draws 30/100, rendering "0.30" (trailing zero).
    parts = generate_decimal_place_value("31")
    assert (parts.numerator, parts.denominator, parts.answer_literal) == (30, 100, "0.30")
    question = generate_question(_spec(), 31)
    assert question.answer == AnswerSpec(kind="fraction", value="0.30")
    assert "30/100" in question.prompt
    assert grade_answer_spec(question.answer, "0.30").correct is True
    # equivalent exact fraction, and its reduced form, are accepted
    assert grade_answer_spec(question.answer, "30/100").correct is True
    assert grade_answer_spec(question.answer, "3/10").correct is True
    # a wrong factor-ten answer is rejected
    assert grade_answer_spec(question.answer, "3.0").correct is False


# --- attach_skill preserves the question --------------------------------------

def test_attach_skill_preserves_the_generated_question():
    question = generate_question(_spec(), 42)
    attached = attach_skill(question, "sn.decimal-place-value")
    assert attached == Question(
        id=question.id,
        skill_id="sn.decimal-place-value",
        kind="decimal_place_value",
        prompt=question.prompt,
        answer=question.answer,
        seed=42,
    )
    assert question.skill_id == ""
    assert attached.answer.intent is None


# --- direct spec validation ───────────────────────────────────────────────────

@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"min_value": 9}, "min_value"),
        ({"min_value": 11}, "min_value"),
        ({"max_value": 99}, "max_value"),
        ({"max_value": 101}, "max_value"),
        ({"min_value": 0}, "min_value"),
        ({"max_value": 0}, "max_value"),
    ],
)
def test_direct_spec_rejects_out_of_envelope_bounds_for_the_right_reason(kwargs, field):
    with pytest.raises(GraphValidationError) as excinfo:
        generate_question(_spec(**kwargs), 1)
    reason = str(excinfo.value)
    # An unknown-family rejection must not masquerade as a bounds rejection.
    assert "unknown exercise family" not in reason, reason
    assert field in reason, reason


@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"min_value": True}, "min_value"),
        ({"max_value": False}, "max_value"),
    ],
)
def test_direct_spec_rejects_boolean_bounds_for_the_right_reason(kwargs, field):
    with pytest.raises(GraphValidationError) as excinfo:
        generate_question(_spec(**kwargs), 1)
    reason = str(excinfo.value)
    assert "unknown exercise family" not in reason, reason
    assert field in reason, reason


@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"min_groups": 2}, "min_groups"),
        ({"max_groups": 3}, "max_groups"),
    ],
)
def test_direct_spec_rejects_group_bounds_for_the_right_reason(kwargs, field):
    with pytest.raises(GraphValidationError) as excinfo:
        generate_question(_spec(**kwargs), 1)
    reason = str(excinfo.value)
    assert "unknown exercise family" not in reason, reason
    assert field in reason, reason
