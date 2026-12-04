"""FOUND-02E dispatch tests: the place_value family behind the question contract.

RED expectation: ``content.py`` does not register ``place_value`` yet, so the
tests below currently fail on the unknown exercise family.

Contract under test:

* ``place_value`` is a supported family whose answer kind is exact
  ``integer``;
* ``generate_question`` maps an integer seed through ``str(seed)`` to
  ``generate_place_value(seed, min_value, max_value)``, preserving the
  authored prompt and exact integer answer under id
  ``q.place_value.<seed>`` with no answer intent;
* ``min_value``/``max_value`` are strict digit counts in 2..4 and no group
  bounds are carried;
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
from mathmentor.place_value import generate_place_value


def _spec(min_value=2, max_value=4, min_groups=None, max_groups=None):
    return ExerciseSpec(
        family="place_value",
        context="place value chart",
        min_value=min_value,
        max_value=max_value,
        min_groups=min_groups,
        max_groups=max_groups,
    )


# --- supported-family registration -----------------------------------------

def test_place_value_is_a_supported_family_with_exact_integer_answers():
    assert "place_value" in SUPPORTED_FAMILIES
    assert ANSWER_KIND_FOR_FAMILY["place_value"] == "integer"


# --- question shape, exact prompt and determinism --------------------------

@pytest.mark.parametrize(
    "min_d,max_d,seed",
    [(2, 2, 0), (2, 4, 7), (4, 4, 987654)],
)
def test_generate_question_matches_the_generator_exactly(min_d, max_d, seed):
    spec = _spec(min_value=min_d, max_value=max_d)
    parts = generate_place_value(str(seed), min_d, max_d)
    question = generate_question(spec, seed)
    assert question == Question(
        id=f"q.place_value.{seed}",
        skill_id="",
        kind="place_value",
        prompt=parts.prompt,
        answer=AnswerSpec(kind="integer", value=parts.answer_literal),
        seed=seed,
    )
    assert min_d <= len(str(parts.number)) <= max_d
    assert question.answer.intent is None
    assert question == generate_question(spec, seed)


# --- exact integer grading -------------------------------------------------

def test_exact_integer_grader_accepts_generated_answers():
    for seed in (0, 1, 7, 42):
        question = generate_question(_spec(), seed)
        parts = generate_place_value(str(seed), 2, 4)
        expected = int(parts.answer_literal)
        result = grade_answer_spec(question.answer, question.answer.value)
        assert result.correct is True, seed
        assert result.parsed == expected, seed
        wrong = grade_answer_spec(question.answer, str(expected + 10))
        assert wrong.correct is False, seed


def test_publicly_known_zero_contribution_grades_as_exact_integer_zero():
    # Seed 90 under 2..4 digit bounds draws 8025 and selects the hundreds
    # place, whose digit is zero: its contribution is exactly "0".
    parts = generate_place_value("90", 2, 4)
    assert (parts.number, parts.place, parts.digit, parts.answer_literal) == (
        8025,
        "hundreds",
        0,
        "0",
    )
    question = generate_question(_spec(), 90)
    assert question.answer == AnswerSpec(kind="integer", value="0")
    assert grade_answer_spec(question.answer, "0").correct is True
    assert grade_answer_spec(question.answer, "10").correct is False


# --- direct spec validation ------------------------------------------------

def test_direct_spec_rejects_invalid_place_value_bounds_for_the_right_reason():
    cases = [
        ({"min_value": 1}, "min_value"),
        ({"max_value": 5}, "max_value"),
        ({"min_groups": 2}, "min_groups"),
        ({"max_groups": 3}, "max_groups"),
    ]
    for kwargs, field in cases:
        with pytest.raises(GraphValidationError) as excinfo:
            generate_question(_spec(**kwargs), 1)
        reason = str(excinfo.value)
        # An unknown-family rejection must not masquerade as a bounds rejection.
        assert "unknown exercise family" not in reason, reason
        assert field in reason, reason


# --- attach_skill preserves the question -----------------------------------

def test_attach_skill_preserves_the_generated_place_value_question():
    question = generate_question(_spec(), 42)
    attached = attach_skill(question, "sn.place-value")
    assert attached == Question(
        id=question.id,
        skill_id="sn.place-value",
        kind="place_value",
        prompt=question.prompt,
        answer=question.answer,
        seed=42,
    )
    assert question.skill_id == ""
    assert attached.answer.intent is None
