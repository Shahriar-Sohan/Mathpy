"""FOUND-03H: register the authored signed-number order lesson under the active skill id.

Contract under test:

* the authored ``SIGNED_NUMBER_ORDER_LESSON``,
  ``SIGNED_NUMBER_ORDER_WORKED_EXAMPLE`` and ``SIGNED_NUMBER_ORDER_HINTS``
  objects are registered — by identity — in the existing API registries under
  the exact skill id ``sn.signed_number_order``;
* the lesson DTO keeps its exact authored shape, including the fixed
  ``number_line`` metadata (bounds ``-8``..``2`` and points ``[-7, -2]``);
* the worked example answers exactly ``-7``;
* the three-stage hint progression is registered in authored order, so the
  existing hint route maps levels 1..MAX_HINT_LEVEL without falling back, and
  the hints leak none of the worked values or the answer.

The active manifest contract is exercised through the default graph only; no HTTP journey or live database is used.
"""
import re

from mathmentor.api import HINTS, LESSONS, WORKED_EXAMPLES
from mathmentor.manifest import load_default_graph
from mathmentor.signed_number_order_lesson import (
    SIGNED_NUMBER_ORDER_HINTS,
    SIGNED_NUMBER_ORDER_LESSON,
    SIGNED_NUMBER_ORDER_WORKED_EXAMPLE,
)
from mathmentor.store import MAX_HINT_LEVEL

SKILL_ID = "sn.signed_number_order"
LESSON_KEYS = {"title", "visual", "steps", "why", "number_line"}
LINE_KEYS = {"minimum", "maximum", "points"}
EXAMPLE_KEYS = {"title", "prompt", "steps", "answer"}
WORKED_VALUES = (-7, -2)


def test_authored_content_is_registered_under_the_exact_inactive_id():
    assert SKILL_ID in LESSONS
    assert SKILL_ID in WORKED_EXAMPLES
    assert SKILL_ID in HINTS

    # Registration must expose the authored objects unchanged, not copies.
    assert LESSONS[SKILL_ID] is SIGNED_NUMBER_ORDER_LESSON
    assert WORKED_EXAMPLES[SKILL_ID] is SIGNED_NUMBER_ORDER_WORKED_EXAMPLE
    assert HINTS[SKILL_ID] is SIGNED_NUMBER_ORDER_HINTS

    # The exact authored DTO shapes survive registration.
    assert set(LESSONS[SKILL_ID]) == LESSON_KEYS
    assert set(WORKED_EXAMPLES[SKILL_ID]) == EXAMPLE_KEYS
    assert LESSONS[SKILL_ID]["title"] == "Ordering signed numbers"
    assert WORKED_EXAMPLES[SKILL_ID]["title"] == "Example: ordering -7 and -2"


def test_number_line_carries_the_fixed_authored_metadata():
    line = LESSONS[SKILL_ID]["number_line"]

    assert line == {"minimum": -8, "maximum": 2, "points": [-7, -2]}
    assert set(line) == LINE_KEYS
    assert type(line["minimum"]) is int
    assert type(line["maximum"]) is int
    assert type(line["points"]) is list
    assert all(type(point) is int for point in line["points"])
    assert line["minimum"] < min(line["points"])
    assert max(line["points"]) < line["maximum"]
    assert line["points"] == sorted(line["points"])


def test_worked_example_answers_exactly_minus_seven():
    answer = WORKED_EXAMPLES[SKILL_ID]["answer"]

    assert answer == "-7"
    assert type(answer) is str
    assert str(int(answer)) == answer
    # The answer is exactly the smaller of the two authored number-line points.
    assert answer == str(min(LESSONS[SKILL_ID]["number_line"]["points"]))
    assert tuple(LESSONS[SKILL_ID]["number_line"]["points"]) == WORKED_VALUES


def test_hint_progression_is_registered_in_authored_order():
    registered = HINTS[SKILL_ID]

    assert registered is SIGNED_NUMBER_ORDER_HINTS
    assert len(registered) == MAX_HINT_LEVEL == 3
    assert len(set(registered)) == 3
    for hint in registered:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    # The route selects hints[level - 1]; every level maps to its authored
    # stage with no generic fallback text.
    assert [registered[level - 1] for level in range(1, MAX_HINT_LEVEL + 1)] == list(
        SIGNED_NUMBER_ORDER_HINTS
    )

    # Stage 1: zero as the reference point.
    assert "zero" in registered[0].lower() and "reference" in registered[0].lower()
    # Stage 2: compare positions along the line.
    assert "position" in registered[1].lower()
    assert "right" in registered[1].lower() and "left" in registered[1].lower()
    assert "smaller" in registered[1].lower()
    # Stage 3: do not compare absolute sizes.
    assert "absolute" in registered[2].lower()
    assert "left" in registered[2].lower()


def test_hints_do_not_leak_the_worked_values_or_the_answer():
    answer = WORKED_EXAMPLES[SKILL_ID]["answer"]

    for hint in HINTS[SKILL_ID]:
        # Method-only: no digit of any kind, so no worked value or answer.
        assert re.search(r"[0-9]", hint) is None
        for value in WORKED_VALUES:
            assert str(value) not in hint
        assert answer not in hint


def test_skill_id_is_active_in_the_graph():
    graph = load_default_graph()

    # The authored lesson is live: the graph is the source of truth and the
    # skill is playable — registered content does not need a separate opt-in.
    skill = graph.skills.get(SKILL_ID)
    assert skill is not None, "sn.signed_number_order missing from active graph"
    assert skill.status == "playable"
    assert list(skill.prerequisites) == ["sn.place_value"]
    assert skill.strand == "number-foundations"
    assert skill.title == "Ordering signed numbers"
    assert skill.source is None

    spec = skill.exercise_spec
    assert spec is not None
    assert spec.family == "signed_number_order"
    assert spec.min_value == 1
    assert spec.max_value == 20
    assert spec.min_groups is None
    assert spec.max_groups is None

    # The matching checkpoint is playable evidence: 10 questions, min 8/10.
    checkpoint = graph.checkpoints.get("ckpt.signed_number_order")
    assert checkpoint is not None
    assert checkpoint.skill_id == SKILL_ID
    assert len(checkpoint.question_ids) == 10
    assert checkpoint.min_correct == 8
    assert checkpoint.total == 10
    for qid in checkpoint.question_ids:
        question = graph.questions.get(qid)
        assert question is not None
        assert question.skill_id == SKILL_ID
        assert question.kind == "signed_number_order"
        assert question.answer.kind == "integer"
