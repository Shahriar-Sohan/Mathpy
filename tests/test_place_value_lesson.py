"""FOUND-02C tests: authored place-value lesson, example and staged hints.

Contract under test: the lesson-data module exports fixed, JSON-ready
dictionaries for the lesson, one worked example and three hints. The lesson
teaches the base-ten place system (rightmost ones, each move left is times
ten, the same digit contributes differently by place, zero marks a position).
The worked example asks for the tens contribution in 5050, shows the full
decomposition and answers exactly "50", which the public exact integer
grader accepts. The hints are method-only and leak neither the example
number, the example digit nor the answer.

This module is data only: no app import or mount is exercised here.
"""
import json
import re

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.place_value_lesson import (
    PLACE_VALUE_HINTS,
    PLACE_VALUE_LESSON,
    PLACE_VALUE_WORKED_EXAMPLE,
)

PLACE_MULTIPLIERS = {
    "ones": 1,
    "tens": 10,
    "hundreds": 100,
    "thousands": 1000,
}


def _text(parts):
    return " ".join(parts)


def test_place_value_lesson_has_the_exact_public_dto_shape():
    assert isinstance(PLACE_VALUE_LESSON, dict)
    assert set(PLACE_VALUE_LESSON) == {
        "title",
        "visual",
        "steps",
        "why",
        "place_value_table",
    }
    assert PLACE_VALUE_LESSON["title"] == "Place value"

    visual = PLACE_VALUE_LESSON["visual"]
    assert type(visual) is str
    assert visual.strip() == visual and visual
    assert "5050" in visual

    steps = PLACE_VALUE_LESSON["steps"]
    assert type(steps) is list
    assert len(steps) >= 4
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step

    why = PLACE_VALUE_LESSON["why"]
    assert type(why) is str
    assert why.strip() == why and why

    table = PLACE_VALUE_LESSON["place_value_table"]
    assert isinstance(table, dict)
    assert set(table) == {"number", "highlight_place"}
    assert type(table["number"]) is int
    assert table["number"] == 5050
    assert table["highlight_place"] == "tens"
    assert table["highlight_place"] in PLACE_MULTIPLIERS


def test_place_value_table_matches_the_fixed_number_and_tens_place():
    table = PLACE_VALUE_LESSON["place_value_table"]
    multiplier = PLACE_MULTIPLIERS[table["highlight_place"]]
    digit = (table["number"] // multiplier) % 10
    assert digit == 5
    assert digit * multiplier == 50


def test_lesson_steps_teach_every_required_place_value_rule():
    steps = PLACE_VALUE_LESSON["steps"]
    text = _text(steps)

    # Rightmost place is ones.
    assert "rightmost place is the ones place" in text
    # Moving left multiplies the place by ten.
    assert "ten times the place on its right" in text
    assert "ones, tens, hundreds, and thousands" in text
    # The same digit contributes differently in thousands and tens.
    assert "5 in the thousands place contributes 5000" in text
    assert "same 5 in the tens place contributes 50" in text
    # Zero marks an empty position.
    assert "zero digit is a position marker" in text
    assert "contributes 0" in text


def test_lesson_why_is_one_factual_computing_analogy():
    why = PLACE_VALUE_LESSON["why"]
    lowered = why.lower()
    assert why.count(".") == 1
    assert why.endswith(".")
    assert "computing" in lowered
    assert "base-two positional notation" in lowered
    assert "binary" in lowered
    assert "base ten" in lowered
    assert "power of the base" in lowered
    assert "zero digit marks an empty position" in lowered
    # No external or exam provenance claim.
    assert "exam" not in lowered
    assert "syllabus" not in lowered
    assert "board" not in lowered


def test_worked_example_has_the_exact_public_dto_shape():
    example = PLACE_VALUE_WORKED_EXAMPLE
    assert isinstance(example, dict)
    assert set(example) == {"title", "prompt", "steps", "answer"}

    for key in ("title", "prompt", "answer"):
        assert type(example[key]) is str
        assert example[key].strip() == example[key] and example[key]

    steps = example["steps"]
    assert type(steps) is list
    assert len(steps) >= 3
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step

    # The answer is an exact canonical integer literal, not a bare digit.
    assert example["answer"] == "50"
    assert str(int(example["answer"])) == example["answer"]


def test_worked_example_asks_for_the_tens_contribution_and_shows_decomposition():
    example = PLACE_VALUE_WORKED_EXAMPLE
    assert "In the number 5050" in example["prompt"]
    assert "digit in the tens place" in example["prompt"]
    assert "contribute" in example["prompt"]
    assert "exact value as a whole number" in example["prompt"]

    text = _text(example["steps"])
    assert "digit in the tens place is 5" in text
    assert "5 x 10 = 50" in text
    # The full place decomposition is shown, including zero positions.
    assert "5050 = 5 x 1000 + 0 x 100 + 5 x 10 + 0 x 1" in text
    assert "5000 + 0 + 50 + 0" in text


def test_worked_example_answer_matches_the_lesson_table_contribution():
    table = PLACE_VALUE_LESSON["place_value_table"]
    multiplier = PLACE_MULTIPLIERS[table["highlight_place"]]
    digit = (table["number"] // multiplier) % 10
    assert str(digit * multiplier) == PLACE_VALUE_WORKED_EXAMPLE["answer"]


def test_worked_example_answer_grades_with_the_exact_integer_public_grader():
    answer = PLACE_VALUE_WORKED_EXAMPLE["answer"]
    spec = AnswerSpec(kind="integer", value=answer)

    result = grade_answer_spec(spec, answer)
    assert result.correct is True
    assert result.parsed == 50
    assert result.expected == 50

    for wrong in ("5", "500", "5000", "0", "5050"):
        assert grade_answer_spec(spec, wrong).correct is False


def test_hints_are_three_increasingly_concrete_method_hints():
    assert type(PLACE_VALUE_HINTS) is list
    assert len(PLACE_VALUE_HINTS) == 3
    assert len(set(PLACE_VALUE_HINTS)) == 3
    for hint in PLACE_VALUE_HINTS:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    # Hint 1: identify the place.
    first = PLACE_VALUE_HINTS[0].lower()
    assert "place" in first and "right" in first
    # Hint 2: work out what the place is worth.
    second = PLACE_VALUE_HINTS[1].lower()
    assert "ten" in second and "left" in second
    # Hint 3: perform the multiplication and handle zero.
    third = PLACE_VALUE_HINTS[2].lower()
    assert "multiply the digit" in third
    assert "zero" in third


def test_hints_do_not_leak_the_example_number_digit_or_answer():
    table = PLACE_VALUE_LESSON["place_value_table"]
    example_number = str(table["number"])
    example_digit = str((table["number"] // PLACE_MULTIPLIERS[table["highlight_place"]]) % 10)
    answer = PLACE_VALUE_WORKED_EXAMPLE["answer"]

    for hint in PLACE_VALUE_HINTS:
        assert example_number not in hint
        assert answer not in hint
        assert re.search(rf"(?<!\d){re.escape(example_digit)}(?!\d)", hint) is None


def test_lesson_data_is_json_serialisable():
    for payload in (
        PLACE_VALUE_LESSON,
        PLACE_VALUE_WORKED_EXAMPLE,
        PLACE_VALUE_HINTS,
    ):
        json.dumps(payload)
