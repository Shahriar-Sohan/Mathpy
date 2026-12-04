"""CBSE12-MAT-02N: register the matrix-transpose lesson behind the inactive skill.

Contract under test:

* the authored ``MATRIX_TRANSPOSE_LESSON``, ``MATRIX_TRANSPOSE_WORKED_EXAMPLE``
  and ``MATRIX_TRANSPOSE_HINTS`` objects are registered — by identity — in the
  existing API registries under the exact (future) graph skill id
  ``sn.unit-ii.matrix-transpose``;
* the authored DTO shapes survive registration, including the fixed
  ``transpose_visual`` matrix pair (original ``[[2, -1, 4], [0, 3, -2]]``,
  transposed ``[[2, 0], [-1, 3], [4, -2]]``), which appears only in the lesson
  registry — never in the worked example, the hints, or the standard generated
  question object;
* the worked example answers exactly ``2, 0; -1, 3; 4, -2``;
* the three-stage hint progression is registered in authored order, so the
  existing hint route maps levels 1..``MAX_HINT_LEVEL`` without falling back,
  and the hints leak none of the worked values or the answer.

The skill stays inactive in this change: this is a pure registry test and
deliberately makes no graph, dispatch, HTTP, checkpoint or database assertion,
so it remains valid while the future graph activation lands separately.
"""
import re

from mathmentor.api import HINTS, LESSONS, WORKED_EXAMPLES
from mathmentor.contracts import ExerciseSpec
from mathmentor.content import generate_question
from mathmentor.matrix_transpose_lesson import (
    MATRIX_TRANSPOSE_HINTS,
    MATRIX_TRANSPOSE_LESSON,
    MATRIX_TRANSPOSE_WORKED_EXAMPLE,
)
from mathmentor.store import MAX_HINT_LEVEL

SKILL_ID = "sn.unit-ii.matrix-transpose"
LESSON_KEYS = {"title", "visual", "steps", "why", "transpose_visual"}
TRANSPOSE_VISUAL_KEYS = {"original", "transposed"}
EXAMPLE_KEYS = {"title", "prompt", "steps", "answer"}
ORIGINAL = [[2, -1, 4], [0, 3, -2]]
TRANSPOSED = [[2, 0], [-1, 3], [4, -2]]
WORKED_VALUES = (2, -1, 4, 0, 3, -2)
ANSWER = "2, 0; -1, 3; 4, -2"


def test_authored_content_is_registered_by_identity_under_the_exact_id():
    assert SKILL_ID in LESSONS
    assert SKILL_ID in WORKED_EXAMPLES
    assert SKILL_ID in HINTS

    # Registration must expose the authored objects unchanged, not copies.
    assert LESSONS[SKILL_ID] is MATRIX_TRANSPOSE_LESSON
    assert WORKED_EXAMPLES[SKILL_ID] is MATRIX_TRANSPOSE_WORKED_EXAMPLE
    assert HINTS[SKILL_ID] is MATRIX_TRANSPOSE_HINTS

    # The exact authored DTO shapes survive registration.
    assert set(LESSONS[SKILL_ID]) == LESSON_KEYS
    assert set(WORKED_EXAMPLES[SKILL_ID]) == EXAMPLE_KEYS
    assert LESSONS[SKILL_ID]["title"] == "Transposing a matrix"
    assert WORKED_EXAMPLES[SKILL_ID]["title"] == (
        "Example: transposing a 2 × 3 matrix"
    )


def test_transpose_visual_is_exact_and_present_only_in_the_lesson_registry():
    lesson = LESSONS[SKILL_ID]
    visual = lesson["transpose_visual"]

    assert isinstance(visual, dict)
    assert set(visual) == TRANSPOSE_VISUAL_KEYS
    assert visual == {
        "original": ORIGINAL,
        "transposed": TRANSPOSED,
    }
    assert type(visual["original"]) is list
    assert all(type(row) is list for row in visual["original"])
    assert type(visual["original"][0]) is list
    assert all(type(value) is int for row in visual["original"] for value in row)
    assert type(visual["transposed"]) is list
    assert all(type(row) is list for row in visual["transposed"])
    assert all(type(value) is int for row in visual["transposed"] for value in row)

    # The raw matrix pair appears only in the lesson registry entry: the
    # worked example carries no pair metadata, and the hints are plain
    # strings with no matrix payload on them at all.
    assert "transpose_visual" not in WORKED_EXAMPLES[SKILL_ID]
    assert "transpose_visual" not in EXAMPLE_KEYS
    assert all(type(hint) is str for hint in HINTS[SKILL_ID])

    # The fixed worked context is self-consistent: transposing the authored
    # original pair returns the authored transposed pair.
    original = visual["original"]
    transposed = visual["transposed"]
    rows, columns = len(original), len(original[0])
    assert (len(transposed), len(transposed[0])) == (columns, rows)
    for row_index, row in enumerate(original):
        for column_index, value in enumerate(row):
            assert transposed[column_index][row_index] == value


def test_worked_example_answers_exactly_the_transposed_pair():
    example = WORKED_EXAMPLES[SKILL_ID]
    answer = example["answer"]

    assert answer == ANSWER
    assert type(answer) is str
    assert answer.count(";") == 2
    assert answer.count(",") == 3
    assert "[" not in answer and "]" not in answer
    assert "[[2, -1, 4], [0, 3, -2]]" in example["prompt"]
    assert "2 rows and 3 columns" in example["prompt"]
    assert "comma between columns" in example["prompt"]
    assert "semicolon between rows" in example["prompt"]


def test_hint_progression_is_registered_in_authored_order():
    registered = HINTS[SKILL_ID]

    assert registered is MATRIX_TRANSPOSE_HINTS
    assert len(registered) == MAX_HINT_LEVEL == 3
    assert len(set(registered)) == 3
    for hint in registered:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    # The route selects hints[level - 1]; every level maps to its authored
    # stage with no generic fallback text.
    assert [registered[level - 1] for level in range(1, MAX_HINT_LEVEL + 1)] == list(
        MATRIX_TRANSPOSE_HINTS
    )

    # Stage 1: the shape swap.
    first = registered[0].lower()
    assert "transpose swaps the rows and columns" in first
    assert "row count" in first
    assert "column count" in first
    # Stage 2: rows become columns in the same left-to-right order.
    second = registered[1].lower()
    assert "original rows from top to bottom" in second
    assert "left-to-right order" in second
    assert "one column of the transpose" in second
    # Stage 3: position check without reversal or sign change.
    third = registered[2].lower()
    assert "labels are exchanged" in third
    assert "value and sign stay the same" in third
    assert "transposing twice returns the original" in third
    assert "commas between columns" in third
    assert "semicolon between rows" in third


def test_registered_hints_leak_no_worked_values_or_answer():
    for hint in HINTS[SKILL_ID]:
        lowered = hint.lower()
        # Method-only: no digit of any kind, so no worked value or answer.
        assert re.search(r"[0-9]", hint) is None
        for value in WORKED_VALUES:
            assert str(value) not in hint
        assert ANSWER not in hint
        assert "zero" not in lowered
        assert "index" not in lowered
        assert "row 1" not in lowered
        assert "column 1" not in lowered


def test_standard_generated_object_carries_no_raw_matrix_pair_metadata():
    spec = ExerciseSpec(
        family="matrix_transpose",
        context="matrix transpose",
        min_value=2,
        max_value=3,
    )

    question = generate_question(spec, 42)

    # The standard generated object keeps the standard Question shape: the
    # transpose pair metadata lives only in the lesson registry entry, never
    # on the ordinary generated practice question.
    assert set(question.__dataclass_fields__) == {
        "id", "skill_id", "kind", "prompt", "answer", "seed",
    }
    assert not hasattr(question, "transpose_visual")
    assert not hasattr(question, "original")
    assert not hasattr(question, "transposed")
    assert not hasattr(question, "visual")
    assert question.id == "q.matrix_transpose.42"
    assert question.skill_id == ""
    assert question.kind == "matrix_transpose"
    assert type(question.prompt) is str
    assert question.answer.kind == "matrix"
    assert type(question.answer.value) is str
    assert question.answer.intent is None
    assert question.seed == 42
