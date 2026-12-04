"""FOUND-02K: register the authored place-value lesson under the inactive id.

Contract under test:

* the authored ``PLACE_VALUE_LESSON``, ``PLACE_VALUE_WORKED_EXAMPLE`` and
  ``PLACE_VALUE_HINTS`` objects are registered — by identity — in the
  existing API registries under the exact, still-inactive skill id
  ``sn.place_value``;
* the lesson-only ``place_value_table`` is never carried by an ordinary
  generated place-value question or its public practice view;
* the three-stage hint progression is registered in authored order, so the
  existing hint route maps levels 1..MAX_HINT_LEVEL without falling back.

No graph activation, HTTP journey or live database is exercised here.
"""
import dataclasses

from mathmentor.api import (
    HINTS,
    LESSONS,
    WORKED_EXAMPLES,
    _public_attempt,
)
from mathmentor.content import generate_question
from mathmentor.contracts import ExerciseSpec
from mathmentor.place_value_lesson import (
    PLACE_VALUE_HINTS,
    PLACE_VALUE_LESSON,
    PLACE_VALUE_WORKED_EXAMPLE,
)
from mathmentor.store import MAX_HINT_LEVEL

SKILL_ID = "sn.place_value"


def test_authored_content_is_registered_under_the_exact_inactive_id():
    assert SKILL_ID in LESSONS
    assert SKILL_ID in WORKED_EXAMPLES
    assert SKILL_ID in HINTS

    # Registration must expose the authored objects unchanged, not copies.
    assert LESSONS[SKILL_ID] is PLACE_VALUE_LESSON
    assert WORKED_EXAMPLES[SKILL_ID] is PLACE_VALUE_WORKED_EXAMPLE
    assert HINTS[SKILL_ID] is PLACE_VALUE_HINTS

    # The authored metadata, including the lesson-only table, survives.
    assert LESSONS[SKILL_ID]["title"] == "Place value"
    assert LESSONS[SKILL_ID]["place_value_table"] == {
        "number": 5050,
        "highlight_place": "tens",
    }
    assert WORKED_EXAMPLES[SKILL_ID]["answer"] == "50"


def _generated_place_value_question(seed=7):
    spec = ExerciseSpec(
        family="place_value",
        context="place value chart",
        min_value=2,
        max_value=4,
    )
    return generate_question(spec, seed)


def test_ordinary_generated_place_value_question_carries_no_lesson_table():
    question = _generated_place_value_question()

    assert question.kind == "place_value"
    # The ordinary question contract is unchanged: no table field exists.
    assert [field.name for field in dataclasses.fields(question)] == [
        "id",
        "skill_id",
        "kind",
        "prompt",
        "answer",
        "seed",
    ]
    assert "place_value_table" not in vars(question)
    assert "place_value_table" not in dataclasses.asdict(question)

    # The public practice view of that same ordinary attempt is table-free.
    # _public_attempt is exactly the projection the practice route returns;
    # this checks it without activating the still-inactive skill over HTTP.
    attempt = {
        "id": "att_place_value_contract",
        "skill_id": SKILL_ID,
        "kind": question.kind,
        "attempt_kind": "practice",
        "prompt": question.prompt,
        "status": "in_progress",
        "hint_level": 0,
        "assistance": "none",
        "created_at": "2026-12-04T00:00:00Z",
        "submitted_at": None,
    }
    public = _public_attempt(attempt)
    assert public["prompt"] == question.prompt
    assert "place_value_table" not in public
    assert set(public) == {
        "attempt_id",
        "skill_id",
        "kind",
        "attempt_kind",
        "prompt",
        "status",
        "hint_level",
        "assistance",
        "created_at",
        "submitted_at",
    }

    # The fixed table remains a lesson visual, never a generated-question key.
    assert "place_value_table" in PLACE_VALUE_LESSON


def test_hint_progression_is_registered_in_authored_order():
    registered = HINTS[SKILL_ID]

    assert registered is PLACE_VALUE_HINTS
    assert len(registered) == MAX_HINT_LEVEL == 3
    assert len(set(registered)) == 3

    # The route selects hints[level - 1]; every level maps to its authored
    # stage with no generic fallback text.
    assert [registered[level - 1] for level in range(1, MAX_HINT_LEVEL + 1)] == list(
        PLACE_VALUE_HINTS
    )
    assert "place" in registered[0].lower() and "right" in registered[0].lower()
    assert "ten" in registered[1].lower() and "left" in registered[1].lower()
    assert "multiply the digit" in registered[2].lower()
