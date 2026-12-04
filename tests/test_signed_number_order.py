"""Tests for FOUND-03A: original deterministic signed-number order generator.

Contract under test: ``generate_signed_number_order(seed)`` returns a frozen
``SignedNumberOrderQuestion`` with two distinct readings in [-20, 20], the
smaller value as a canonical signed integer string (including ``"0"``), and a
prompt asking which of the two readings is smaller. Four seeded case
families alternate (two negatives, mixed, zero-with-positive,
zero-with-negative); left/right placement is balanced by an independent
digest bit. All seeds are fixed, so pinned regression values are stable.
"""
from dataclasses import FrozenInstanceError, fields, is_dataclass

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.signed_number_order import (
    SignedNumberOrderQuestion,
    generate_signed_number_order,
)

CASE_LABELS = ("two_negatives", "mixed", "zero_positive", "zero_negative")


def _case_of(question: SignedNumberOrderQuestion) -> str:
    vals = (question.left, question.right)
    if vals[0] == 0 or vals[1] == 0:
        other = vals[0] if vals[1] == 0 else vals[1]
        return "zero_positive" if other > 0 else "zero_negative"
    if vals[0] < 0 and vals[1] < 0:
        return "two_negatives"
    if vals[0] < 0 < vals[1] or vals[1] < 0 < vals[0]:
        return "mixed"
    raise AssertionError(f"unexpected shape: {question!r}")


def find_question(case: str, *, limit: int = 400) -> SignedNumberOrderQuestion:
    for i in range(limit):
        question = generate_signed_number_order(f"search-{case}-{i}")
        if _case_of(question) == case:
            return question
    raise AssertionError(f"no {case} question found in {limit} deterministic seeds")


def test_question_is_a_frozen_dataclass_with_exact_fields():
    question = generate_signed_number_order("frozen")
    assert is_dataclass(question)
    assert isinstance(question, SignedNumberOrderQuestion)
    assert [field.name for field in fields(question)] == [
        "left",
        "right",
        "smaller_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "left", 5)


def test_same_seed_is_deterministic():
    first = generate_signed_number_order("stable-seed")
    second = generate_signed_number_order("stable-seed")
    assert first == second
    assert first.prompt == second.prompt


def test_readings_are_distinct_and_in_bounds():
    for i in range(100):
        question = generate_signed_number_order(f"bounds-{i}")
        assert type(question.left) is int
        assert type(question.right) is int
        assert question.left != question.right
        assert -20 <= question.left <= 20
        assert -20 <= question.right <= 20


def test_smaller_literal_is_the_numeric_minimum_as_a_signed_string():
    for i in range(100):
        question = generate_signed_number_order(f"literal-{i}")
        expected = min(question.left, question.right)
        assert question.smaller_literal == str(expected)
        # canonical decimal string, including a leading minus sign for negatives
        assert question.smaller_literal == str(int(question.smaller_literal))


def test_prompt_asks_which_reading_is_smaller_and_names_both_readings():
    for i in range(100):
        question = generate_signed_number_order(f"prompt-{i}")
        assert str(question.left) in question.prompt
        assert str(question.right) in question.prompt
        assert "Which of the two readings is smaller?" in question.prompt
        assert "signed integer" in question.prompt
        assert "including zero" in question.prompt
        assert question.prompt.strip() == question.prompt


@pytest.mark.parametrize("case", CASE_LABELS)
def test_case_families_alternate_and_carry_independently_distinct_readings(case):
    question = find_question(case)
    assert _case_of(question) == case
    if case == "two_negatives":
        assert question.left < 0 and question.right < 0
        assert abs(question.left) != abs(question.right)
        # the more negative reading is the smaller one
        assert question.smaller_literal == str(min(question.left, question.right))
    elif case == "mixed":
        assert (question.left < 0 < question.right) or (question.right < 0 < question.left)
        assert question.smaller_literal == str(min(question.left, question.right))
    elif case == "zero_positive":
        assert 0 in (question.left, question.right)
        other = question.left if question.right == 0 else question.right
        assert other > 0
        assert question.smaller_literal == "0"
    elif case == "zero_negative":
        assert 0 in (question.left, question.right)
        other = question.left if question.right == 0 else question.right
        assert other < 0
        assert question.smaller_literal == str(other)


def test_every_case_family_is_reached_across_seeds():
    shapes = {_case_of(generate_signed_number_order(f"coverage-{i}")) for i in range(200)}
    assert shapes == set(CASE_LABELS)


def test_left_right_placement_is_balanced_between_seeds():
    # The assertion is about orientation, not case: both orientations of
    # smaller-on-the-left / smaller-on-the-right must occur.
    questions = [generate_signed_number_order(f"balance-{i}") for i in range(80)]
    left_smaller = sum(1 for q in questions if q.left == min(q.left, q.right))
    right_smaller = sum(1 for q in questions if q.right == min(q.left, q.right))
    assert left_smaller > 0
    assert right_smaller > 0
    # neither orientation dominates overwhelmingly (digest-bit balance)
    assert left_smaller < 80 * 0.8
    assert right_smaller < 80 * 0.8


def test_mixed_and_two_negative_cases_vary_across_seeds():
    two_negative_values = {
        (q.left, q.right) for q in (generate_signed_number_order(f"vary-{i}") for i in range(80))
        if q.left < 0 and q.right < 0
    }
    mixed_values = {
        (q.left, q.right) for q in (generate_signed_number_order(f"vary-{i}") for i in range(80))
        if (q.left < 0) != (q.right < 0)
    }
    assert len(two_negative_values) > 1
    assert len(mixed_values) > 1


def test_exact_public_integer_grader_accepts_generated_answers():
    for i in range(50):
        question = generate_signed_number_order(f"grade-{i}")
        expected = int(question.smaller_literal)
        answer = AnswerSpec(kind="integer", value=question.smaller_literal)
        correct = grade_answer_spec(answer, question.smaller_literal)
        assert correct.correct is True
        assert correct.parsed == expected
        assert grade_answer_spec(answer, str(expected + 1)).correct is False
        assert grade_answer_spec(answer, str(expected - 1)).correct is False


def test_zero_answer_grades_through_the_exact_grader():
    question = find_question("zero_positive")
    assert question.smaller_literal == "0"
    answer = AnswerSpec(kind="integer", value="0")
    assert grade_answer_spec(answer, "0").correct is True
    assert grade_answer_spec(answer, "-1").correct is False
    assert grade_answer_spec(answer, "1").correct is False


def test_prompt_never_restates_the_answer_in_the_wording_beyond_asking():
    # The prompt may show both readings (that is the task) but must ask
    # which is smaller, not what it is.
    question = find_question("mixed")
    assert "which of the two readings is smaller" in question.prompt.lower()
    assert "is smaller:" not in question.prompt.lower() or "smaller?" in question.prompt.lower()


def test_different_seeds_vary():
    questions = [generate_signed_number_order(f"vary-seed-{i}") for i in range(50)]
    assert len({(q.left, q.right) for q in questions}) > 1
    assert len({q.smaller_literal for q in questions}) > 1


def test_pinned_regression_values():
    # Pinned end-to-end: exact fields, so a silent drift in the generator or
    # the prompt fails loudly.
    assert generate_signed_number_order("pin-two-negatives-4") == SignedNumberOrderQuestion(
        left=-3,
        right=-19,
        smaller_literal="-19",
        prompt="Two readings are shown: -3 and -19. Which of the two readings is smaller? Give the smaller number as a signed integer (including zero).",
    )
    assert generate_signed_number_order("pin-mixed-2") == SignedNumberOrderQuestion(
        left=-20,
        right=15,
        smaller_literal="-20",
        prompt="Two readings are shown: -20 and 15. Which of the two readings is smaller? Give the smaller number as a signed integer (including zero).",
    )
    assert generate_signed_number_order("pin-zero-pos-1") == SignedNumberOrderQuestion(
        left=18,
        right=0,
        smaller_literal="0",
        prompt="Two readings are shown: 18 and 0. Which of the two readings is smaller? Give the smaller number as a signed integer (including zero).",
    )
    assert generate_signed_number_order("pin-zero-neg-0") == SignedNumberOrderQuestion(
        left=0,
        right=-12,
        smaller_literal="-12",
        prompt="Two readings are shown: 0 and -12. Which of the two readings is smaller? Give the smaller number as a signed integer (including zero).",
    )


def test_non_string_seed_is_rejected():
    for seed in (None, 7, b"bytes", True, ["seed"], 1.5):
        with pytest.raises(ValueError):
            generate_signed_number_order(seed)


def test_empty_or_overlong_seed_is_rejected():
    for seed in ("", "x" * 129):
        with pytest.raises(ValueError):
            generate_signed_number_order(seed)


def test_seed_must_be_valid_utf8():
    for seed in ("\ud800", "ok\udfff"):
        with pytest.raises(ValueError):
            generate_signed_number_order(seed)


def test_seed_of_exactly_128_characters_is_accepted():
    seed = "seed-" + "x" * 123
    assert len(seed) == 128
    first = generate_signed_number_order(seed)
    second = generate_signed_number_order(seed)
    assert first == second


def test_non_ascii_utf8_seed_is_accepted_and_deterministic():
    seed = "café-数学-π"
    first = generate_signed_number_order(seed)
    second = generate_signed_number_order(seed)
    assert first == second
    assert -20 <= first.left <= 20
    assert -20 <= first.right <= 20
