"""FOUND-03B tests: authored signed-number order lesson, example and hints.

Contract under test: the lesson-data module exports fixed, JSON-ready
dictionaries for the lesson, one worked example and three hints. The lesson
teaches zero as the reference point, moving right as an increase, negative <
zero < positive, minus sign as below zero (Celsius thresholds and counter
offsets), and ordering by position rather than absolute size — the worked pair
is -7 and -2, so -7 is smaller even though |-7| > |-2|. The visual is a
screen-readable plain fallback that never relies on colour. The worked example
asks which of -7 and -2 is smaller, shows the full position-vs-size comparison
and answers exactly "-7", which the public exact integer grader accepts. The
hints are method-only and leak neither the worked values nor the answer.

This module is data only: no app import or mount is exercised here.
"""
import json
import re

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.signed_number_order_lesson import (
    SIGNED_NUMBER_ORDER_HINTS,
    SIGNED_NUMBER_ORDER_LESSON,
    SIGNED_NUMBER_ORDER_WORKED_EXAMPLE,
)

LESSON_KEYS = {"title", "visual", "steps", "why", "number_line"}
LINE_KEYS = {"minimum", "maximum", "points"}
EXAMPLE_KEYS = {"title", "prompt", "steps", "answer"}
WORKED_VALUES = (-7, -2)
WORKED_MIN, WORKED_MAX = WORKED_VALUES
COLOR_WORDS = (
    "color", "colour", "red", "blue", "green", "yellow", "purple", "orange",
    "gray", "grey", "black", "white",
)


def _text(parts):
    return " ".join(parts)


def test_lesson_has_the_exact_public_dto_shape():
    assert isinstance(SIGNED_NUMBER_ORDER_LESSON, dict)
    assert set(SIGNED_NUMBER_ORDER_LESSON) == LESSON_KEYS
    assert SIGNED_NUMBER_ORDER_LESSON["title"] == "Ordering signed numbers"

    visual = SIGNED_NUMBER_ORDER_LESSON["visual"]
    assert type(visual) is str
    assert visual.strip() == visual and visual

    steps = SIGNED_NUMBER_ORDER_LESSON["steps"]
    assert type(steps) is list
    assert len(steps) >= 4
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step

    why = SIGNED_NUMBER_ORDER_LESSON["why"]
    assert type(why) is str
    assert why.strip() == why and why


def test_number_line_carries_the_fixed_bounds_and_worked_points():
    line = SIGNED_NUMBER_ORDER_LESSON["number_line"]

    assert isinstance(line, dict)
    assert set(line) == LINE_KEYS
    assert line["minimum"] == -8
    assert line["maximum"] == 2
    assert line["points"] == [-7, -2]
    assert line["points"] == sorted(line["points"])
    assert len(set(line["points"])) == len(line["points"])
    assert line["minimum"] < min(line["points"])
    assert max(line["points"]) < line["maximum"]


def test_visual_is_screen_readable_and_never_relies_on_color():
    visual = SIGNED_NUMBER_ORDER_LESSON["visual"]

    assert "-7" in visual
    assert "-2" in visual
    assert "-8" in visual
    assert "2" in visual
    assert "0" in visual
    # Plain numeric narration, not a colour-coded render.
    lowered = visual.lower()
    for word in COLOR_WORDS:
        assert word not in lowered


def test_steps_teach_every_required_signed_number_rule():
    steps = SIGNED_NUMBER_ORDER_LESSON["steps"]
    text = _text(steps)

    # Zero as the reference point.
    assert "zero as the reference" in text
    # The minus sign means below zero, with Celsius and counter-offset examples.
    assert "minus sign means below zero" in text
    assert "Celsius" in text
    assert "counter offset" in text
    # Moving right increases.
    assert "moving right" in text.lower()
    assert "increases" in text.lower()
    # Negative < zero < positive.
    assert "negative < zero < positive" in text
    # Position beats size: -7 left of -2 despite |−7| > |−2|.
    assert "-7 sits to the left of -2" in text
    assert "|-7| = 7" in text
    assert "|-2| = 2" in text
    assert "smaller" in text.lower()


def test_lesson_why_is_one_factual_computing_analogy():
    why = SIGNED_NUMBER_ORDER_LESSON["why"]
    lowered = why.lower()
    assert why.count(".") == 1
    assert why.endswith(".")
    assert "computing" in lowered
    assert "signed elevations" in lowered
    assert "robot moves" in lowered
    assert "relative to zero" in lowered
    # No external or exam provenance claim.
    assert "exam" not in lowered
    assert "syllabus" not in lowered
    assert "board" not in lowered


def test_worked_example_has_the_exact_public_dto_shape():
    example = SIGNED_NUMBER_ORDER_WORKED_EXAMPLE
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

    # The answer is an exact canonical signed integer literal.
    assert example["answer"] == "-7"
    assert str(int(example["answer"])) == example["answer"]


def test_worked_example_asks_about_the_fixed_pair_and_shows_position_vs_size():
    example = SIGNED_NUMBER_ORDER_WORKED_EXAMPLE

    assert "-7" in example["prompt"]
    assert "-2" in example["prompt"]
    assert "Which" in example["prompt"]
    assert "smaller" in example["prompt"].lower()

    text = _text(example["steps"])
    assert "|-7| = 7" in text
    assert "|-2| = 2" in text
    assert "-7" in text
    assert "smaller" in text.lower()


def test_worked_example_answer_matches_the_number_line_points():
    line = SIGNED_NUMBER_ORDER_LESSON["number_line"]
    worked_values = tuple(line["points"])
    assert worked_values == WORKED_VALUES
    assert str(min(worked_values)) == SIGNED_NUMBER_ORDER_WORKED_EXAMPLE["answer"]


def test_worked_example_answer_grades_with_the_exact_integer_public_grader():
    answer = SIGNED_NUMBER_ORDER_WORKED_EXAMPLE["answer"]
    spec = AnswerSpec(kind="integer", value=answer)

    result = grade_answer_spec(spec, answer)
    assert result.correct is True
    assert result.parsed == -7
    assert result.expected == -7

    for wrong in ("-2", "2", "7", "0", "-8", "-12"):
        assert grade_answer_spec(spec, wrong).correct is False


def test_hints_are_three_increasingly_concrete_method_hints():
    assert type(SIGNED_NUMBER_ORDER_HINTS) is list
    assert len(SIGNED_NUMBER_ORDER_HINTS) == 3
    assert len(set(SIGNED_NUMBER_ORDER_HINTS)) == 3
    for hint in SIGNED_NUMBER_ORDER_HINTS:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    # Hint 1: zero as the reference.
    first = SIGNED_NUMBER_ORDER_HINTS[0].lower()
    assert "zero" in first and "reference" in first
    # Hint 2: compare by position on the line.
    second = SIGNED_NUMBER_ORDER_HINTS[1].lower()
    assert "right" in second and "left" in second
    assert "smaller" in second
    # Hint 3: do not compare absolute sizes.
    third = SIGNED_NUMBER_ORDER_HINTS[2].lower()
    assert "absolute" in third
    assert "left" in third or "smaller" in third


def test_hints_do_not_leak_the_worked_values_or_the_answer():
    for hint in SIGNED_NUMBER_ORDER_HINTS:
        # Method-only: no digit of any kind, so no worked value or answer.
        assert re.search(r"[0-9]", hint) is None
        for value in WORKED_VALUES:
            assert str(value) not in hint
        assert SIGNED_NUMBER_ORDER_WORKED_EXAMPLE["answer"] not in hint


def test_lesson_data_is_json_serialisable():
    for payload in (
        SIGNED_NUMBER_ORDER_LESSON,
        SIGNED_NUMBER_ORDER_WORKED_EXAMPLE,
        SIGNED_NUMBER_ORDER_HINTS,
    ):
        json.dumps(payload)
