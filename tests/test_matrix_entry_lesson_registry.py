"""CBSE12-MAT-01H: register the matrix-entry lesson behind the inactive skill.

Contract under test:

* the authored ``MATRIX_ENTRY_LESSON``, ``MATRIX_ENTRY_WORKED_EXAMPLE`` and
  ``MATRIX_ENTRY_HINTS`` objects are registered — by identity — in the
  existing API registries under the exact skill id ``sn.unit-ii.matrix-entry``;
* the authored DTO shapes survive registration, including the fixed
  ``matrix_table`` (entries ``[[4, -2, 7], [0, 5, -3]]``, target row 2,
  target column 3), and the raw ``matrix_table`` appears only in the lesson
  registry — never in the worked example, the hints, or the standard
  generated question object;
* the worked example answers exactly ``-3``;
* the three-stage hint progression is registered in authored order, so the
  existing hint route maps levels 1..``MAX_HINT_LEVEL`` without falling back,
  and the hints leak none of the worked values or the answer.

The skill stays inactive in this change: this is a pure registry test and
deliberately makes no graph, dispatch, HTTP, checkpoint or database assertion,
so it remains valid while the future graph v6 activation lands separately.
"""
import re

from mathmentor.api import HINTS, LESSONS, WORKED_EXAMPLES
from mathmentor.contracts import ExerciseSpec
from mathmentor.content import generate_question
from mathmentor.matrix_entry_lesson import (
    MATRIX_ENTRY_HINTS,
    MATRIX_ENTRY_LESSON,
    MATRIX_ENTRY_WORKED_EXAMPLE,
)
from mathmentor.store import MAX_HINT_LEVEL

SKILL_ID = "sn.unit-ii.matrix-entry"
LESSON_KEYS = {"title", "visual", "steps", "why", "matrix_table"}
TABLE_KEYS = {"entries", "target_row", "target_column"}
EXAMPLE_KEYS = {"title", "prompt", "steps", "answer"}
WORKED_ENTRIES = [[4, -2, 7], [0, 5, -3]]
WORKED_VALUES = (4, -2, 7, 0, 5, -3)
ANSWER = "-3"


def test_authored_content_is_registered_by_identity_under_the_exact_id():
    assert SKILL_ID in LESSONS
    assert SKILL_ID in WORKED_EXAMPLES
    assert SKILL_ID in HINTS

    # Registration must expose the authored objects unchanged, not copies.
    assert LESSONS[SKILL_ID] is MATRIX_ENTRY_LESSON
    assert WORKED_EXAMPLES[SKILL_ID] is MATRIX_ENTRY_WORKED_EXAMPLE
    assert HINTS[SKILL_ID] is MATRIX_ENTRY_HINTS

    # The exact authored DTO shapes survive registration.
    assert set(LESSONS[SKILL_ID]) == LESSON_KEYS
    assert set(WORKED_EXAMPLES[SKILL_ID]) == EXAMPLE_KEYS
    assert LESSONS[SKILL_ID]["title"] == "Reading matrix entries"
    assert WORKED_EXAMPLES[SKILL_ID]["title"] == (
        "Example: reading a₂₃ from the table"
    )


def test_matrix_table_is_exact_and_present_only_in_the_lesson_registry():
    lesson = LESSONS[SKILL_ID]
    table = lesson["matrix_table"]

    assert isinstance(table, dict)
    assert set(table) == TABLE_KEYS
    assert table == {
        "entries": WORKED_ENTRIES,
        "target_row": 2,
        "target_column": 3,
    }
    assert type(table["entries"]) is list
    assert all(type(row) is list for row in table["entries"])
    assert all(type(value) is int for row in table["entries"] for value in row)
    assert type(table["target_row"]) is int
    assert type(table["target_column"]) is int

    # The raw table metadata appears only in the lesson registry entry:
    # the worked example carries no table metadata, and the hints are plain
    # strings with no table payload on them at all.
    assert "matrix_table" not in WORKED_EXAMPLES[SKILL_ID]
    assert "matrix_table" not in EXAMPLE_KEYS
    assert all(type(hint) is str for hint in HINTS[SKILL_ID])

    # The fixed worked context is self-consistent: one-based target within
    # the fixed table lands on the authored worked answer.
    entries = table["entries"]
    target = entries[table["target_row"] - 1][table["target_column"] - 1]
    assert target == -3
    assert str(target) == ANSWER


def test_worked_example_answers_exactly_minus_three():
    example = WORKED_EXAMPLES[SKILL_ID]
    answer = example["answer"]

    assert answer == ANSWER
    assert type(answer) is str
    assert str(int(answer)) == answer
    assert "2 × 3" in example["prompt"]
    assert "row 2, column 3" in example["prompt"]


def test_hint_progression_is_registered_in_authored_order():
    registered = HINTS[SKILL_ID]

    assert registered is MATRIX_ENTRY_HINTS
    assert len(registered) == MAX_HINT_LEVEL == 3
    assert len(set(registered)) == 3
    for hint in registered:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    # The route selects hints[level - 1]; every level maps to its authored
    # stage with no generic fallback text.
    assert [registered[level - 1] for level in range(1, MAX_HINT_LEVEL + 1)] == list(
        MATRIX_ENTRY_HINTS
    )

    # Stage 1: rows run across, columns run down.
    first = registered[0].lower()
    assert "rows run across" in first
    assert "columns run down" in first
    # Stage 2: read the position in row-then-column order.
    second = registered[1].lower()
    assert "first number names the row" in second
    assert "second number names the column" in second
    # Stage 3: count from one, keep row first, stay one-based.
    third = registered[2].lower()
    assert "count both rows and columns from one" in third
    assert "swap" in third
    assert "zero-based" in third
    assert "programming languages" in third


def test_registered_hints_leak_no_worked_values_or_answer():
    for hint in HINTS[SKILL_ID]:
        # Method-only: no digit of any kind, so no worked value or answer.
        assert re.search(r"[0-9]", hint) is None
        for value in WORKED_VALUES:
            assert str(value) not in hint
        assert ANSWER not in hint
        assert "a₂₃" not in hint
        assert "row 2" not in hint.lower()
        assert "column 3" not in hint.lower()


def test_standard_generated_object_carries_no_raw_table_metadata():
    spec = ExerciseSpec(
        family="matrix_entry",
        context="matrix entry lookup",
        min_value=2,
        max_value=3,
    )

    question = generate_question(spec, 42)

    # The standard generated object keeps the standard Question shape: no
    # raw table metadata may ride along on it.
    assert set(question.__dataclass_fields__) == {
        "id", "skill_id", "kind", "prompt", "answer", "seed",
    }
    assert not hasattr(question, "matrix_table")
    assert not hasattr(question, "visual")
    assert question.id == "q.matrix_entry.42"
    assert question.skill_id == ""
    assert question.kind == "matrix_entry"
    assert type(question.prompt) is str
    assert question.answer.kind == "integer"
    assert type(question.answer.value) is str
    assert question.answer.intent is None
    assert question.seed == 42
