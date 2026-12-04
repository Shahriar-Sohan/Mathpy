"""FOUND-04B tests: authored tenths-and-hundredths lesson, example and hints.

Contract under test: the lesson-data module exports fixed, JSON-ready
dictionaries for the lesson, one worked example and three hints. The lesson
teaches the two decimal places of this scale — tenths and hundredths — over
a one-whole context subdivided into ten rows and ten columns of equal cells
(7/100 = 0.07, not 0.7; 7/10 = 70/100 = 0.70 = 0.7; an internal zero changes
the place, while a trailing zero never changes the value). The worked example
is fixed at 7/100 and answers exactly "0.07", which the public exact
fraction grader accepts. The hints are method-only and leak neither the worked
fraction nor the answer.

This module is data only: no app import or mount is exercised here.
"""
import json
import re
from decimal import Decimal
from fractions import Fraction

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.decimal_place_value_lesson import (
    DECIMAL_PLACE_VALUE_HINTS,
    DECIMAL_PLACE_VALUE_LESSON,
    DECIMAL_PLACE_VALUE_WORKED_EXAMPLE,
)

REQUIRED_LESSON_KEYS = {"title", "visual", "steps", "why"}
ALLOWED_LESSON_KEYS = REQUIRED_LESSON_KEYS | {"decimal_grid"}
EXAMPLE_KEYS = {"title", "prompt", "steps", "answer"}
ANSWER = "0.07"
WORKED_NUMERATOR = 7
WORKED_DENOMINATOR = 100
COLOR_WORDS = (
    "color", "colour", "red", "blue", "green", "yellow", "purple", "orange",
    "gray", "grey", "black", "white",
)


def _text(parts):
    return " ".join(parts)


def test_lesson_has_the_exact_public_dto_shape():
    assert isinstance(DECIMAL_PLACE_VALUE_LESSON, dict)
    keys = set(DECIMAL_PLACE_VALUE_LESSON)
    # Required core: title/visual/steps/why. The decimal_grid key is optional future.
    assert REQUIRED_LESSON_KEYS <= keys <= ALLOWED_LESSON_KEYS
    assert DECIMAL_PLACE_VALUE_LESSON["title"] == "Tenths and hundredths"

    visual = DECIMAL_PLACE_VALUE_LESSON["visual"]
    assert type(visual) is str
    assert visual.strip() == visual and visual

    steps = DECIMAL_PLACE_VALUE_LESSON["steps"]
    assert type(steps) is list
    assert len(steps) >= 4
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step

    why = DECIMAL_PLACE_VALUE_LESSON["why"]
    assert type(why) is str
    assert why.strip() == why and why


def test_decimal_grid_matches_the_worked_context_when_present():
    grid = DECIMAL_PLACE_VALUE_LESSON.get("decimal_grid")
    # The lesson ships the optional-future fixed context (7/100); if a future
    # reader omits the key, the core shape test still passes.
    assert grid is not None
    assert isinstance(grid, dict)
    assert set(grid) == {"numerator", "denominator"}
    assert type(grid["numerator"]) is int
    assert type(grid["denominator"]) is int
    assert grid == {"numerator": 7, "denominator": 100}


def test_visual_is_plain_text_and_never_relies_on_color():
    visual = DECIMAL_PLACE_VALUE_LESSON["visual"]

    assert "ten rows and ten columns" in visual
    assert "one hundred equal cells" in visual
    assert "asterisk" in visual
    lowered = visual.lower()
    assert "plain-text alternative" in lowered
    # Plain numeric narration, not a colour-coded render.
    color_pattern = re.compile(r"(?:" + "|".join(COLOR_WORDS) + r")")
    assert color_pattern.search(lowered) is None


def test_lesson_steps_teach_every_required_tenths_and_hundredths_rule():
    text = _text(DECIMAL_PLACE_VALUE_LESSON["steps"])

    # One whole subdivided 10 x 10.
    assert "ten rows and ten columns" in text
    assert "ten-by-ten grid" in text
    assert "one hundred cells" in text
    # 7/100 = 0.07, not 0.7.
    assert "7/100" in text
    assert "0.07" in text
    assert "not 0.7" in text
    # 7/10 = 70/100 and 0.70 = 0.7.
    assert "7/10" in text
    assert "70/100" in text
    assert "0.70" in text
    assert "0.70 = 0.7" in text
    # Internal zero changes place; trailing zero does not.
    assert "internal zero" in text
    assert "trailing zero" in text


def test_lesson_why_is_one_factual_fixed_unit_computing_analogy():
    why = DECIMAL_PLACE_VALUE_LESSON["why"]
    lowered = why.lower()

    assert why.count(".") == 1
    assert why.endswith(".")
    assert "computing" in lowered
    assert "fixed-unit storage" in lowered
    assert "integer ticks" in lowered
    assert "rounding" in lowered
    # No external or exam provenance claim.
    assert "exam" not in lowered
    assert "syllabus" not in lowered
    assert "board" not in lowered


def test_worked_example_has_the_exact_public_dto_shape():
    example = DECIMAL_PLACE_VALUE_WORKED_EXAMPLE
    assert isinstance(example, dict)
    assert set(example) == EXAMPLE_KEYS

    for key in ("title", "prompt", "answer"):
        assert type(example[key]) is str
        assert example[key].strip() == example[key] and example[key]

    steps = example["steps"]
    assert type(steps) is list
    assert len(steps) >= 3
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step

    # The answer is an exact canonical two-place decimal literal.
    assert example["answer"] == "0.07"


def test_worked_example_asks_for_the_exact_decimal_and_shows_the_writing():
    example = DECIMAL_PLACE_VALUE_WORKED_EXAMPLE

    assert "7/100" in example["prompt"]
    lowered_prompt = example["prompt"].lower()
    assert "exact decimal" in lowered_prompt

    text = _text(example["steps"])
    assert "tenths place" in text
    assert "hundredths" in text
    assert "explicit zero" in text
    assert "0.07" in text
    # The wrong reading is named and rejected explicitly.
    assert "not 0.7" in text
    # The answer is stated, unambiguously, as 7 hundredths.
    assert "7 hundredths" in text
    assert "7/100" in text


def test_worked_example_answer_is_the_exact_solution_for_seven_hundredths():
    # The answer is the exact decimal of 7/100, so it can never be the
    # predictable wrong reading 0.7 or the equivalent-trailing-zero reading 0.70.
    example = DECIMAL_PLACE_VALUE_WORKED_EXAMPLE
    assert Fraction(example["answer"]) == Fraction(WORKED_NUMERATOR, WORKED_DENOMINATOR)
    assert example["answer"] not in ("0.7", "0.70", "0.700")
    # The predictable wrong reading 0.7 is seven tenths, not seven hundredths.
    assert Fraction("0.7") != Fraction(WORKED_NUMERATOR, WORKED_DENOMINATOR)
    assert Fraction("0.70") != Fraction(WORKED_NUMERATOR, WORKED_DENOMINATOR)


def test_lesson_answer_grades_with_the_public_exact_fraction_grader():
    answer = DECIMAL_PLACE_VALUE_WORKED_EXAMPLE["answer"]
    spec = AnswerSpec(kind="fraction", value=answer)

    result = grade_answer_spec(spec, answer)
    assert result.correct is True
    assert result.parsed == Fraction(7, 100)
    assert result.expected == Fraction(7, 100)

    # The equivalent fraction reading is accepted, exactly as the public grader does.
    assert grade_answer_spec(spec, "7/100").correct is True
    assert grade_answer_spec(spec, "14/200").correct is True
    # The predictable wrong reading 0.7 is seven tenths, not seven hundredths.
    assert grade_answer_spec(spec, "0.7").correct is False
    for wrong in ("0.70", "7/10", "0.007", "0.077", "1", "0.008"):
        assert grade_answer_spec(spec, wrong).correct is False


def test_exact_fraction_and_decimal_equivalence():
    # The worked fraction and its decimal render the same exact value.
    assert Fraction("0.07") == Fraction(7, 100)
    assert Fraction(Decimal("0.07")) == Fraction(7, 100)
    assert Decimal("0.07") == Decimal(7) / Decimal(100)
    # Trailing zeros never change the value; internal zeros change the place.
    assert Fraction("0.70") == Fraction(Decimal("0.70")) == Fraction("0.7") == Fraction(7, 10)
    assert Decimal("0.70") == Decimal("0.7")
    assert Fraction("0.07") != Fraction("0.7")
    assert Fraction("0.07") != Fraction(Decimal("0.7"))
    # The two scales differ by ten: an internal zero is not interchangeable.
    assert Decimal("0.7") != Decimal("0.07")
    assert Fraction("0.70") == Fraction("0.7")


def test_hints_are_three_increasingly_concrete_method_hints():
    assert type(DECIMAL_PLACE_VALUE_HINTS) is list
    assert len(DECIMAL_PLACE_VALUE_HINTS) == 3
    assert len(set(DECIMAL_PLACE_VALUE_HINTS)) == 3
    for hint in DECIMAL_PLACE_VALUE_HINTS:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    # Hint 1: conceptual — one whole as a grid.
    first = DECIMAL_PLACE_VALUE_HINTS[0].lower()
    assert "whole" in first
    assert "grid" in first
    assert "hundredth" in first
    # Hint 2: specific place — tenths vs hundredths.
    second = DECIMAL_PLACE_VALUE_HINTS[1].lower()
    assert "tenths" in second
    assert "hundredths" in second
    assert "place" in second
    # Hint 3: next step — explicit zero and trailing-zero check.
    third = DECIMAL_PLACE_VALUE_HINTS[2].lower()
    assert "explicit zero" in third
    assert "trailing zero" in third


def test_hints_do_not_leak_the_worked_values_or_the_answer():
    for hint in DECIMAL_PLACE_VALUE_HINTS:
        # Method-only: no digit of any kind, so no worked value or answer.
        assert re.search(r"[0-9]", hint) is None
        for literal in ("7/100", "7/10", "0.07", "0.70", "70/100", "0.7"):
            assert literal not in hint
        assert ANSWER not in hint


def test_lesson_data_is_json_serialisable():
    for payload in (
        DECIMAL_PLACE_VALUE_LESSON,
        DECIMAL_PLACE_VALUE_WORKED_EXAMPLE,
        DECIMAL_PLACE_VALUE_HINTS,
    ):
        json.dumps(payload)
