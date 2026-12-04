"""TDD tests for FOUND-02A: original deterministic place-value generator.

Contract under test: ``generate_place_value(seed, min_digits, max_digits)``
returns a frozen ``PlaceValueQuestion`` for a whole number with between 2 and
4 digits (never a leading zero). One of the places that number actually has
(ones, tens, hundreds, thousands) is selected, and ``answer_literal`` is the
exact contribution of the digit in that place — ``digit * multiplier`` — not
the digit itself. A zero digit contributes exactly zero.

All seeds are chosen deterministically. The zero and repeated-digit cases are
found by searching a fixed seed family, never by assuming a number in advance.
"""
from dataclasses import FrozenInstanceError, fields, is_dataclass

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.place_value import PlaceValueQuestion, generate_place_value

PLACE_MULTIPLIERS = {
    "ones": 1,
    "tens": 10,
    "hundreds": 100,
    "thousands": 1000,
}
PLACE_ORDER = ("ones", "tens", "hundreds", "thousands")


def digit_at(number: int, place: str) -> int:
    return (number // PLACE_MULTIPLIERS[place]) % 10


def find_question(predicate, *, label: str, min_digits: int = 2, max_digits: int = 4,
                  limit: int = 2000):
    """Return the first generated question matching ``predicate``.

    Deterministic: the same label always searches the same seed sequence.
    """
    for i in range(limit):
        question = generate_place_value(f"{label}-{i}", min_digits, max_digits)
        if predicate(question):
            return question
    raise AssertionError(f"no {label} question found in {limit} deterministic seeds")


@pytest.mark.parametrize("min_d,max_d", [(2, 2), (2, 3), (2, 4), (3, 3), (3, 4), (4, 4)])
def test_question_contract_and_bounds(min_d, max_d):
    for i in range(40):
        question = generate_place_value(f"contract-{min_d}-{max_d}-{i}", min_d, max_d)
        text = str(question.number)
        assert type(question.number) is int
        assert min_d <= len(text) <= max_d
        assert text[0] != "0"
        assert question.place in PLACE_ORDER[: len(text)]
        assert type(question.place) is str
        assert type(question.digit) is int
        assert question.digit == digit_at(question.number, question.place)
        assert 0 <= question.digit <= 9
        expected = question.digit * PLACE_MULTIPLIERS[question.place]
        assert type(question.answer_literal) is str
        assert question.answer_literal == str(expected)
        assert question.answer_literal == str(int(question.answer_literal))


@pytest.mark.parametrize("min_d,max_d", [(2, 2), (2, 4), (4, 4)])
def test_prompt_asks_for_value_contributed_by_digit_in_place(min_d, max_d):
    for i in range(40):
        question = generate_place_value(f"prompt-{min_d}-{max_d}-{i}", min_d, max_d)
        assert f"In the number {question.number}" in question.prompt
        assert (
            f"what value does the digit in the {question.place} place contribute?"
            in question.prompt
        )
        assert "Give the exact value as a whole number." in question.prompt
        assert "which digit" not in question.prompt.lower()
        assert question.prompt.strip() == question.prompt


def test_place_value_question_is_a_frozen_dataclass():
    question = generate_place_value("frozen", 2, 4)
    assert is_dataclass(question)
    assert isinstance(question, PlaceValueQuestion)
    assert [field.name for field in fields(question)] == [
        "number",
        "place",
        "digit",
        "answer_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "number", 10)


def test_same_seed_is_deterministic():
    first = generate_place_value("stable-seed", 2, 4)
    second = generate_place_value("stable-seed", 2, 4)
    assert first == second
    assert first.prompt == second.prompt


def test_different_seeds_vary_and_cover_every_place():
    questions = [generate_place_value(f"dist-{i}", 2, 4) for i in range(80)]
    assert len({question.number for question in questions}) > 1
    assert len({(question.number, question.place) for question in questions}) > 1
    assert {question.place for question in questions} == set(PLACE_ORDER)


@pytest.mark.parametrize("min_d,max_d", [(2, 2), (3, 3), (4, 4)])
def test_fixed_digit_bound_covers_each_available_place(min_d, max_d):
    questions = [
        generate_place_value(f"fixed-{min_d}-{i}", min_d, max_d) for i in range(80)
    ]
    assert {question.place for question in questions} == set(PLACE_ORDER[:min_d])


def test_zero_digit_contributes_zero():
    # Zero must be read from the selected place, not assumed from a trailing digit.
    question = find_question(
        lambda q: q.digit == 0 and q.place != "ones", label="zero"
    )
    assert question.digit == 0
    assert digit_at(question.number, question.place) == 0
    # A leading digit can never be zero, so the selected place is not leading.
    leading_place = PLACE_ORDER[len(str(question.number)) - 1]
    assert question.place != leading_place
    assert question.answer_literal == "0"

    answer = AnswerSpec(kind="integer", value=question.answer_literal)
    assert grade_answer_spec(answer, "0").correct is True
    assert grade_answer_spec(answer, "10").correct is False


def test_repeated_digit_uses_the_selected_place_multiplier():
    # The selected digit occurs at least twice in a non-ones place, so a
    # digit-only answer cannot be mistaken for the place contribution.
    question = find_question(
        lambda q: (
            q.digit != 0
            and q.place != "ones"
            and str(q.number).count(str(q.digit)) >= 2
        ),
        label="repeat",
    )
    text = str(question.number)
    occurrences = [
        place for place in PLACE_ORDER[: len(text)] if digit_at(question.number, place) == question.digit
    ]
    assert len(occurrences) >= 2
    assert question.place in occurrences
    assert question.answer_literal == str(
        question.digit * PLACE_MULTIPLIERS[question.place]
    )
    for other_place in occurrences:
        if other_place == question.place:
            continue
        # The same digit in another place contributes a different multiple.
        assert question.answer_literal != str(
            question.digit * PLACE_MULTIPLIERS[other_place]
        )


def test_answer_is_not_the_bare_digit_outside_the_ones_place():
    question = find_question(
        lambda q: q.place != "ones" and q.digit != 0,
        label="place",
    )
    assert question.answer_literal != str(question.digit)
    answer = AnswerSpec(kind="integer", value=question.answer_literal)
    assert grade_answer_spec(answer, question.answer_literal).correct is True
    assert grade_answer_spec(answer, str(question.digit)).correct is False


@pytest.mark.parametrize("min_d,max_d", [(2, 2), (2, 4), (4, 4)])
def test_exact_public_integer_grader_accepts_generated_answers(min_d, max_d):
    for i in range(30):
        question = generate_place_value(f"grade-{min_d}-{max_d}-{i}", min_d, max_d)
        expected = question.digit * PLACE_MULTIPLIERS[question.place]
        answer = AnswerSpec(kind="integer", value=question.answer_literal)
        correct = grade_answer_spec(answer, question.answer_literal)
        assert correct.correct is True
        assert correct.parsed == expected
        assert grade_answer_spec(answer, str(expected + 10)).correct is False


@pytest.mark.parametrize(
    "min_d,max_d",
    [
        (True, 4),
        (2, False),
        (1, 4),
        (2, 5),
        (3, 2),
        (2.0, 4),
        (2, "4"),
        (-1, 4),
    ],
)
def test_invalid_bounds_are_rejected(min_d, max_d):
    with pytest.raises(ValueError):
        generate_place_value("seed", min_d, max_d)


@pytest.mark.parametrize("seed", [None, 7, b"bytes", True, ["seed"]])
def test_non_string_seed_is_rejected(seed):
    with pytest.raises(ValueError):
        generate_place_value(seed, 2, 4)


@pytest.mark.parametrize("seed", ["", "x" * 129])
def test_empty_or_overlong_seed_is_rejected(seed):
    with pytest.raises(ValueError):
        generate_place_value(seed, 2, 4)


@pytest.mark.parametrize("seed", ["\ud800", "ok\udfff"])
def test_seed_must_be_valid_utf8(seed):
    with pytest.raises(ValueError):
        generate_place_value(seed, 2, 4)


def test_seed_of_exactly_128_characters_is_accepted():
    seed = "seed-" + "x" * 123
    assert len(seed) == 128
    first = generate_place_value(seed, 2, 4)
    second = generate_place_value(seed, 2, 4)
    assert first == second


def test_non_ascii_utf8_seed_is_accepted_and_deterministic():
    seed = "café-数学-π"
    first = generate_place_value(seed, 2, 4)
    second = generate_place_value(seed, 2, 4)
    assert first == second
    assert 2 <= len(str(first.number)) <= 4
