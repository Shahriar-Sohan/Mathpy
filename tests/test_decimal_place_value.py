"""Tests for FOUND-04A: original deterministic tenths-and-hundredths generator.

Contract under test: ``generate_decimal_place_value(seed)`` returns a frozen
``DecimalPlaceValueQuestion`` for a proper fraction ``n/d`` with
``d`` in {10, 100} and ``1 <= n < d``. ``decimal_text`` is the fixed-width
rendering (one decimal place for tenths, two for hundredths — ``"0.5"``,
``"0.07"``, ``"0.50"``) built with integer/string formatting only, never
floats; hundredths-scale numerators below 10 are included so zero tenths can
appear, and numerators divisible by 10 give trailing zeros.
``answer_literal`` is the exact decimal string the grader compares against.
The prompt presents the fraction ``n/d``, asks for the decimal, and says an
equivalent exact fraction is accepted — the exact rational grader accepts
both forms, which is what the instruction says it does.

All seeds are chosen deterministically. The relevant zero positions and both
scales are found by searching a fixed seed family, never by assuming a
question in advance.
"""
from dataclasses import FrozenInstanceError, fields, is_dataclass

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.decimal_place_value import (
    DecimalPlaceValueQuestion,
    generate_decimal_place_value,
)


def find_question(predicate, *, label, limit=2000):
    """Return the first generated question matching ``predicate``.

    Deterministic: the same label always searches the same seed sequence.
    """
    for i in range(limit):
        question = generate_decimal_place_value(f"{label}-{i}")
        if predicate(question):
            return question
    raise AssertionError(f"no {label} question found in {limit} deterministic seeds")


def _expected_decimal_text(numerator: int, denominator: int) -> str:
    if denominator == 10:
        return f"0.{numerator}"
    return f"0.{numerator:02d}"


def test_question_is_a_frozen_dataclass_with_exact_fields():
    question = generate_decimal_place_value("frozen")
    assert is_dataclass(question)
    assert isinstance(question, DecimalPlaceValueQuestion)
    assert [field.name for field in fields(question)] == [
        "numerator",
        "denominator",
        "decimal_text",
        "answer_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "numerator", 5)


def test_same_seed_is_deterministic():
    first = generate_decimal_place_value("stable-seed")
    second = generate_decimal_place_value("stable-seed")
    assert first == second
    assert first.prompt == second.prompt


def test_bounds_and_types():
    for i in range(100):
        question = generate_decimal_place_value(f"bounds-{i}")
        assert type(question.numerator) is int
        assert type(question.denominator) is int
        assert question.denominator in (10, 100)
        assert 1 <= question.numerator < question.denominator
        # proper fraction: never the denominator itself, never zero
        assert question.numerator != question.denominator


def test_decimal_text_is_fixed_width_integer_rendered_and_matches_answer_literal():
    for i in range(100):
        question = generate_decimal_place_value(f"render-{i}")
        expected = _expected_decimal_text(question.numerator, question.denominator)
        assert question.decimal_text == expected
        assert question.answer_literal == question.decimal_text
        # tenths: one decimal place; hundredths: two decimal places
        if question.denominator == 10:
            assert len(question.decimal_text) == 3
        else:
            assert len(question.decimal_text) == 4
        assert question.decimal_text.startswith("0.")
        # never a float-rendered value: no exponent, no extra dot
        assert "." not in question.decimal_text[2:]
        assert "e" not in question.decimal_text.lower()


def test_both_scales_are_reached_across_seeds():
    denominators = {generate_decimal_place_value(f"scales-{i}").denominator for i in range(60)}
    assert denominators == {10, 100}


def test_tenths_scale_is_one_place():
    question = find_question(lambda q: q.denominator == 10, label="tenths-scale")
    assert question.decimal_text == f"0.{question.numerator}"
    assert len(question.decimal_text) == 3
    assert len(question.prompt) > 0


def test_hundredths_scale_is_two_places_with_zero_tenths():
    # Hundredths with zero tenths: 7/100 renders "0.07".
    question = find_question(
        lambda q: q.denominator == 100 and q.numerator < 10, label="zero-tenths"
    )
    assert question.decimal_text == f"0.0{question.numerator}"
    assert question.decimal_text[2] == "0"  # tenths digit is zero
    assert int(question.decimal_text[3]) == question.numerator


def test_hundredths_scale_with_trailing_zero():
    # 0.50-shape: trailing zero in the hundredths place.
    question = find_question(
        lambda q: q.denominator == 100 and q.numerator % 10 == 0, label="trailing-zero"
    )
    assert question.decimal_text.endswith("0")
    assert question.decimal_text[-1] == "0"
    assert int(question.decimal_text[2:]) == question.numerator


def test_prompt_presents_fraction_and_asks_for_decimal():
    for i in range(100):
        question = generate_decimal_place_value(f"prompt-{i}")
        assert f"{question.numerator}/{question.denominator}" in question.prompt
        assert "to a decimal" in question.prompt
        assert "exact decimal" in question.prompt
        # equivalent exact fraction is explicitly accepted
        assert "equivalent exact fraction" in question.prompt
        assert question.prompt.strip() == question.prompt


def test_prompt_does_not_reveal_the_answer():
    for i in range(100):
        question = generate_decimal_place_value(f"reveal-{i}")
        assert question.decimal_text not in question.prompt
        assert question.answer_literal not in question.prompt


def test_exact_rational_grader_accepts_decimal_and_equivalent_fraction():
    for i in range(50):
        question = generate_decimal_place_value(f"grade-{i}")
        answer = AnswerSpec(kind="fraction", value=question.answer_literal)
        # the exact decimal answer
        assert grade_answer_spec(answer, question.answer_literal).correct is True
        # an equivalent exact fraction (the given n/d) is accepted, exactly as
        # the prompt instructs — the same exact rational grader compares them
        assert grade_answer_spec(answer, f"{question.numerator}/{question.denominator}").correct is True
        # a non-reduced equivalent of the same value is also accepted
        assert grade_answer_spec(answer, f"{question.numerator * 2}/{question.denominator * 2}").correct is True
        # grading is side-effect-free and deterministic: two runs agree
        first = grade_answer_spec(answer, question.answer_literal)
        second = grade_answer_spec(answer, question.answer_literal)
        assert first.correct == second.correct
        assert first.parsed == second.parsed


def test_exact_rational_grader_rejects_wrong_answers():
    for i in range(50):
        question = generate_decimal_place_value(f"wrong-{i}")
        answer = AnswerSpec(kind="fraction", value=question.answer_literal)
        # flip the last decimal digit to a different digit
        last = ord(question.decimal_text[-1]) - ord("0")
        wrong_last = str((last + 1) % 10)
        wrong_raw = question.decimal_text[:-1] + wrong_last
        assert wrong_raw != question.decimal_text
        assert grade_answer_spec(answer, wrong_raw).correct is False
        assert grade_answer_spec(answer, f"{question.numerator + 1}/{question.denominator}").correct is False


def test_different_seeds_vary():
    questions = [generate_decimal_place_value(f"vary-seed-{i}") for i in range(50)]
    assert len({(q.numerator, q.denominator) for q in questions}) > 1
    assert len({q.decimal_text for q in questions}) > 1


def test_pinned_regression_values():
    # Pinned end-to-end: exact fields, so a silent drift in the generator or
    # the prompt fails loudly.
    assert generate_decimal_place_value("pin-tenths-0") == DecimalPlaceValueQuestion(
        numerator=2,
        denominator=10,
        decimal_text="0.2",
        answer_literal="0.2",
        prompt="Convert the fraction 2/10 to a decimal. Give the exact decimal. An equivalent exact fraction is also accepted, because the grader compares exact rational values.",
    )
    assert generate_decimal_place_value("hundredths-0") == DecimalPlaceValueQuestion(
        numerator=97,
        denominator=100,
        decimal_text="0.97",
        answer_literal="0.97",
        prompt="Convert the fraction 97/100 to a decimal. Give the exact decimal. An equivalent exact fraction is also accepted, because the grader compares exact rational values.",
    )
    assert generate_decimal_place_value("zero_tenths-3") == DecimalPlaceValueQuestion(
        numerator=7,
        denominator=100,
        decimal_text="0.07",
        answer_literal="0.07",
        prompt="Convert the fraction 7/100 to a decimal. Give the exact decimal. An equivalent exact fraction is also accepted, because the grader compares exact rational values.",
    )
    assert generate_decimal_place_value("trailing_zero-7") == DecimalPlaceValueQuestion(
        numerator=60,
        denominator=100,
        decimal_text="0.60",
        answer_literal="0.60",
        prompt="Convert the fraction 60/100 to a decimal. Give the exact decimal. An equivalent exact fraction is also accepted, because the grader compares exact rational values.",
    )


def test_non_string_seed_is_rejected():
    for seed in (None, 7, b"bytes", True, ["seed"], 1.5):
        with pytest.raises(ValueError):
            generate_decimal_place_value(seed)


def test_empty_or_overlong_seed_is_rejected():
    for seed in ("", "x" * 129):
        with pytest.raises(ValueError):
            generate_decimal_place_value(seed)


def test_seed_must_be_valid_utf8():
    for seed in ("\ud800", "ok\udfff"):
        with pytest.raises(ValueError):
            generate_decimal_place_value(seed)


def test_seed_of_exactly_128_characters_is_accepted():
    seed = "seed-" + "x" * 123
    assert len(seed) == 128
    first = generate_decimal_place_value(seed)
    second = generate_decimal_place_value(seed)
    assert first == second


def test_non_ascii_utf8_seed_is_accepted_and_deterministic():
    seed = "café-数学-π"
    first = generate_decimal_place_value(seed)
    second = generate_decimal_place_value(seed)
    assert first == second
    assert first.denominator in (10, 100)
    assert 1 <= first.numerator < first.denominator
