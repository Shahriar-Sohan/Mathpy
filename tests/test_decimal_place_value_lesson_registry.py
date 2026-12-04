"""FOUND-04G: register the authored decimal-place-value lesson behind the inactive skill.

Contract under test:

* the authored ``DECIMAL_PLACE_VALUE_LESSON``,
  ``DECIMAL_PLACE_VALUE_WORKED_EXAMPLE`` and ``DECIMAL_PLACE_VALUE_HINTS``
  objects are registered — by identity — in the existing API registries under
  the exact skill id ``sn.decimal_place_value``;
* the authored DTO shapes survive registration, including the optional future
  ``decimal_grid`` fixed at ``{"numerator": 7, "denominator": 100}``;
* the worked example answers exactly ``0.07`` for 7/100 — never the
  predictable wrong reading ``0.7`` nor the equivalent trailing-zero reading
  ``0.70``;
* the three-stage hint progression is registered in authored order, so the
  existing hint route maps levels 1..``MAX_HINT_LEVEL`` without falling back,
  and the hints leak none of the worked values or the answer.

The skill stays inactive in this change: this is a pure registry test and
deliberately makes no graph, dispatch, HTTP or database assertion, so it
remains valid when content/graph activation lands separately.
"""
import re
from fractions import Fraction

from mathmentor.api import HINTS, LESSONS, WORKED_EXAMPLES
from mathmentor.decimal_place_value_lesson import (
    DECIMAL_PLACE_VALUE_HINTS,
    DECIMAL_PLACE_VALUE_LESSON,
    DECIMAL_PLACE_VALUE_WORKED_EXAMPLE,
)
from mathmentor.store import MAX_HINT_LEVEL

SKILL_ID = "sn.decimal_place_value"
LESSON_KEYS = {"title", "visual", "steps", "why", "decimal_grid"}
EXAMPLE_KEYS = {"title", "prompt", "steps", "answer"}
DECIMAL_GRID = {"numerator": 7, "denominator": 100}
WORKED_NUMERATOR = 7
WORKED_DENOMINATOR = 100
ANSWER = "0.07"


def test_authored_content_is_registered_by_identity_under_the_exact_inactive_id():
    assert SKILL_ID in LESSONS
    assert SKILL_ID in WORKED_EXAMPLES
    assert SKILL_ID in HINTS

    # Registration must expose the authored objects unchanged, not copies.
    assert LESSONS[SKILL_ID] is DECIMAL_PLACE_VALUE_LESSON
    assert WORKED_EXAMPLES[SKILL_ID] is DECIMAL_PLACE_VALUE_WORKED_EXAMPLE
    assert HINTS[SKILL_ID] is DECIMAL_PLACE_VALUE_HINTS

    # The exact authored DTO shapes survive registration.
    assert set(LESSONS[SKILL_ID]) == LESSON_KEYS
    assert set(WORKED_EXAMPLES[SKILL_ID]) == EXAMPLE_KEYS
    assert LESSONS[SKILL_ID]["title"] == "Tenths and hundredths"
    assert WORKED_EXAMPLES[SKILL_ID]["title"] == (
        "Example: writing 7/100 as an exact decimal"
    )


def test_lesson_carries_the_optional_decimal_grid_at_seven_hundredths():
    lesson = LESSONS[SKILL_ID]
    grid = lesson["decimal_grid"]

    assert grid == DECIMAL_GRID
    assert set(grid) == {"numerator", "denominator"}
    assert type(grid["numerator"]) is int
    assert type(grid["denominator"]) is int
    # The grid names the fixed worked context, not a generated variant's value.
    assert Fraction(grid["numerator"], grid["denominator"]) == Fraction(
        WORKED_NUMERATOR, WORKED_DENOMINATOR
    )


def test_worked_example_answers_exactly_zero_point_zero_seven():
    example = WORKED_EXAMPLES[SKILL_ID]
    answer = example["answer"]

    assert answer == ANSWER
    assert type(answer) is str
    assert Fraction(answer) == Fraction(WORKED_NUMERATOR, WORKED_DENOMINATOR)
    # The answer is not the predictable wrong reading 0.7 or either equivalent
    # trailing-zero spelling of the same wrong value.
    assert answer not in ("0.7", "0.70", "0.700")
    # The prompt and steps stay pinned to the authored 7/100 context.
    assert "7/100" in example["prompt"]
    assert "exact decimal" in example["prompt"].lower()


def test_hint_progression_is_registered_in_authored_order():
    registered = HINTS[SKILL_ID]

    assert registered is DECIMAL_PLACE_VALUE_HINTS
    assert len(registered) == MAX_HINT_LEVEL == 3
    assert len(set(registered)) == 3
    for hint in registered:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    # The route selects hints[level - 1]; every level maps to its authored
    # stage with no generic fallback text.
    assert [registered[level - 1] for level in range(1, MAX_HINT_LEVEL + 1)] == list(
        DECIMAL_PLACE_VALUE_HINTS
    )

    # Stage 1: one whole as a ten-by-ten grid.
    first = registered[0].lower()
    assert "whole" in first
    assert "grid" in first
    assert "hundredth" in first
    # Stage 2: name the tenths and hundredths places.
    second = registered[1].lower()
    assert "tenths" in second
    assert "hundredths" in second
    assert "place" in second
    # Stage 3: write the explicit zero and check the trailing zero.
    third = registered[2].lower()
    assert "explicit zero" in third
    assert "trailing zero" in third


def test_registered_hints_leak_no_sample_answer_or_worked_values():
    for hint in HINTS[SKILL_ID]:
        # Method-only: no digit of any kind, so no worked value or answer.
        assert re.search(r"[0-9]", hint) is None
        for literal in ("7/100", "7/10", "0.07", "0.70", "70/100", "0.7"):
            assert literal not in hint
        assert ANSWER not in hint

    # The lesson carries teaching text, never a separate answer field.
    assert "answer" not in LESSONS[SKILL_ID]
