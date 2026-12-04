"""FOUND-03E dispatch tests: the signed_number_order family behind the question contract.

RED expectation: ``content.py`` does not register ``signed_number_order`` yet,
so the tests below currently fail on the unknown exercise family.

Contract under test:

* ``signed_number_order`` is a supported family whose answer kind is exact
  ``integer``;
* ``generate_question`` maps an integer seed through ``str(seed)`` to
  ``generate_signed_number_order(seed)``, preserving the authored prompt and
  exact integer answer under id ``q.signed_number_order.<seed>`` with no
  answer intent;
* ``min_value``/``max_value`` describe a positive magnitude envelope, not
  signed endpoints: for this increment ONLY ``min_value=1, max_value=20`` is
  accepted, as strict non-bool ints, with no group bounds;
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
from mathmentor.errors import GraphValidationError
from mathmentor.grading import grade_answer_spec
from mathmentor.signed_number_order import generate_signed_number_order


def _spec(min_value=1, max_value=20, min_groups=None, max_groups=None):
    return ExerciseSpec(
        family="signed_number_order",
        context="signed number line",
        min_value=min_value,
        max_value=max_value,
        min_groups=min_groups,
        max_groups=max_groups,
    )


# --- supported-family registration -------------------------------------------

def test_signed_number_order_is_a_supported_family_with_exact_integer_answers():
    assert "signed_number_order" in SUPPORTED_FAMILIES
    assert ANSWER_KIND_FOR_FAMILY["signed_number_order"] == "integer"


# --- question shape and determinism ------------------------------------------

@pytest.mark.parametrize("seed", [0, 7, 987654])
def test_generate_question_matches_the_generator_exactly(seed):
    parts = generate_signed_number_order(str(seed))
    question = generate_question(_spec(), seed)
    assert question == Question(
        id=f"q.signed_number_order.{seed}",
        skill_id="",
        kind="signed_number_order",
        prompt=parts.prompt,
        answer=AnswerSpec(kind="integer", value=parts.smaller_literal),
        seed=seed,
    )
    assert question.answer.intent is None
    assert question == generate_question(_spec(), seed)


# --- exact integer grading ----------------------------------------------------

def test_exact_integer_grader_accepts_generated_answers():
    for seed in (0, 1, 7, 42):
        question = generate_question(_spec(), seed)
        expected = int(question.answer.value)
        result = grade_answer_spec(question.answer, question.answer.value)
        assert result.correct is True, seed
        assert result.parsed == expected, seed
        wrong = grade_answer_spec(question.answer, str(expected + 1))
        assert wrong.correct is False, seed


def test_zero_and_negative_answers_grade_as_exact_integers():
    # The signed-number envelope admits zero and negative readings; both must
    # grade as exact integer answers, not just positive ones.
    seen = set()
    for seed in range(200):
        question = generate_question(_spec(), seed)
        value = question.answer.value
        if value == "0" and "zero" not in seen:
            assert grade_answer_spec(question.answer, "0").correct is True
            assert grade_answer_spec(question.answer, "1").correct is False
            seen.add("zero")
        elif int(value) < 0 and "negative" not in seen:
            assert grade_answer_spec(question.answer, value).correct is True
            assert grade_answer_spec(question.answer, str(int(value) + 1)).correct is False
            seen.add("negative")
        if len(seen) == 2:
            break
    assert seen == {"zero", "negative"}


# --- attach_skill preserves the question --------------------------------------

def test_attach_skill_preserves_the_generated_question():
    question = generate_question(_spec(), 42)
    attached = attach_skill(question, "sn.signed-number-order")
    assert attached == Question(
        id=question.id,
        skill_id="sn.signed-number-order",
        kind="signed_number_order",
        prompt=question.prompt,
        answer=question.answer,
        seed=42,
    )
    assert question.skill_id == ""
    assert attached.answer.intent is None


# --- direct spec validation ---------------------------------------------------

@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"min_value": 2}, "min_value"),
        ({"max_value": 19}, "max_value"),
        ({"max_value": 21}, "max_value"),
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
