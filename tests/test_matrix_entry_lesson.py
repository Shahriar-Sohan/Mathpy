"""CBSE12-MAT-01B tests: authored matrix-entry lesson, example and hints.

Contract under test: the lesson-data module exports fixed, JSON-ready
dictionaries for the lesson, one worked example and three hints. The lesson
teaches a matrix as a rectangular array of rows and columns, dimensions as
rows x columns, row-first-then-column addressing that starts at 1 in
mathematics while many programming languages start at 0, and never swapping
the two positions. The fixed 2 x 3 table is [[4, -2, 7], [0, 5, -3]] and the
target cell row 2, column 3 is -3, written a₂₃ = -3. The worked example asks
for that cell and answers exactly "-3", which the public exact integer grader
accepts. The hints are method-only and contain no digits or worked values.

This module is data only: no app import, mount, graph or database wiring is
exercised here.
"""
import ast
import json
import re
from pathlib import Path

import mathmentor.matrix_entry_lesson as lesson_module
from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.matrix_entry_lesson import (
    MATRIX_ENTRY_HINTS,
    MATRIX_ENTRY_LESSON,
    MATRIX_ENTRY_WORKED_EXAMPLE,
)

LESSON_KEYS = {"title", "visual", "steps", "why", "matrix_table"}
TABLE_KEYS = {"entries", "target_row", "target_column"}
EXAMPLE_KEYS = {"title", "prompt", "steps", "answer"}
WORKED_ENTRIES = [[4, -2, 7], [0, 5, -3]]
WORKED_VALUES = (4, -2, 7, 0, 5, -3)
WORKED_ANSWER = "-3"
COLOR_WORDS = (
    "color", "colour", "red", "blue", "green", "yellow", "purple", "orange",
    "gray", "grey", "black", "white",
)
PROVENANCE_WORDS = (
    "cbse", "ncert", "syllabus", "exam", "board", "chapter", "textbook",
    "official", "page 7", "p7", "complete", "assess",
)


def _text(parts):
    return " ".join(parts)


def _lesson_text():
    """Every learner-facing string in the lesson, example and hints."""
    return _text(
        [
            MATRIX_ENTRY_LESSON["title"],
            MATRIX_ENTRY_LESSON["visual"],
            *MATRIX_ENTRY_LESSON["steps"],
            MATRIX_ENTRY_LESSON["why"],
            MATRIX_ENTRY_WORKED_EXAMPLE["title"],
            MATRIX_ENTRY_WORKED_EXAMPLE["prompt"],
            *MATRIX_ENTRY_WORKED_EXAMPLE["steps"],
            *MATRIX_ENTRY_HINTS,
        ]
    )


def test_lesson_has_the_exact_public_dto_shape():
    assert isinstance(MATRIX_ENTRY_LESSON, dict)
    assert set(MATRIX_ENTRY_LESSON) == LESSON_KEYS
    assert MATRIX_ENTRY_LESSON["title"] == "Reading matrix entries"

    visual = MATRIX_ENTRY_LESSON["visual"]
    assert type(visual) is str
    assert visual.strip() == visual and visual

    steps = MATRIX_ENTRY_LESSON["steps"]
    assert type(steps) is list
    assert len(steps) >= 5
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step

    why = MATRIX_ENTRY_LESSON["why"]
    assert type(why) is str
    assert why.strip() == why and why

    table = MATRIX_ENTRY_LESSON["matrix_table"]
    assert isinstance(table, dict)
    assert set(table) == TABLE_KEYS
    assert table["entries"] == WORKED_ENTRIES
    assert type(table["entries"]) is list
    assert all(type(row) is list for row in table["entries"])
    assert all(type(value) is int for row in table["entries"] for value in row)
    assert type(table["target_row"]) is int
    assert type(table["target_column"]) is int
    assert table["target_row"] == 2
    assert table["target_column"] == 3


def test_matrix_table_dimensions_target_and_answer_are_consistent():
    table = MATRIX_ENTRY_LESSON["matrix_table"]
    entries = table["entries"]
    row_count = len(entries)
    column_count = len(entries[0])

    assert row_count == 2
    assert column_count == 3
    assert all(len(row) == column_count for row in entries)
    assert entries[1] == [0, 5, -3]
    assert [row[2] for row in entries] == [7, -3]

    assert 1 <= table["target_row"] <= row_count
    assert 1 <= table["target_column"] <= column_count
    target = entries[table["target_row"] - 1][table["target_column"] - 1]
    assert target == -3
    assert str(target) == MATRIX_ENTRY_WORKED_EXAMPLE["answer"]


def test_visual_is_plain_text_with_every_entry_and_coordinate_readable():
    visual = MATRIX_ENTRY_LESSON["visual"]

    assert "Row 1: [4, -2, 7]" in visual
    assert "Row 2: [0, 5, -3]" in visual
    assert "Column 1" in visual
    assert "Column 2" in visual
    assert "Column 3" in visual
    assert "row 2, column 3" in visual
    assert "a₂₃ = -3" in visual
    for value in WORKED_VALUES:
        assert str(value) in visual

    # Screen-readable plain text only: no markup, formula delimiters or
    # colour dependence.
    for marker in ("$", "\\", "<", ">", "{"):
        assert marker not in visual
    lowered = visual.lower()
    for word in COLOR_WORDS:
        assert word not in lowered


def test_steps_teach_rows_columns_and_dimensions():
    text = _text(MATRIX_ENTRY_LESSON["steps"])

    assert "rectangular array" in text
    assert "horizontal line of entries is a row" in text
    assert "vertical line of entries is a column" in text
    assert "rows × columns" in text
    assert "dimensions 2 × 3" in text
    assert "two rows and three columns" in text
    # The lesson states the convention without claiming anything is assessed.
    assert "assess" not in text.lower()


def test_steps_teach_row_first_one_based_and_zero_based_contrast():
    text = _text(MATRIX_ENTRY_LESSON["steps"])

    assert "row first and its column second" in text
    assert "first subscript is the row number" in text
    assert "second subscript is the column number" in text
    assert "start at 1" in text
    assert "top row is row 1" in text
    assert "leftmost column is column 1" in text
    assert "programming languages start at 0" in text
    assert "index 0" in text
    assert "1-based" in text


def test_steps_forbid_swapping_and_show_the_worked_cell():
    text = _text(MATRIX_ENTRY_LESSON["steps"])

    assert "Never swap the two positions" in text
    assert "a₂₃ means row 2, column 3, not row 3, column 2" in text
    assert "row 3 does not exist" in text
    assert "row 2 is [0, 5, -3]" in text
    assert "its third entry is -3" in text
    assert "a₂₃ = -3" in text


def test_why_is_a_short_computing_tie_to_grid_indexing_and_orientation():
    why = MATRIX_ENTRY_LESSON["why"]
    lowered = why.lower()

    assert why.count(".") == 1
    assert why.endswith(".")
    assert len(why) <= 400
    assert "computing" in lowered
    assert "image" in lowered
    assert "robot" in lowered
    assert "grid" in lowered
    assert "indexed" in lowered
    assert "row" in lowered and "column" in lowered
    assert "swapping" in lowered
    assert "orientation" in lowered

    for word in ("exam", "syllabus", "board", "cbse", "chapter", "official", "complete"):
        assert word not in lowered


def test_all_learner_facing_text_avoids_official_provenance_and_completion_claims():
    text = _lesson_text().lower()

    for word in PROVENANCE_WORDS:
        assert re.search(rf"\b{re.escape(word)}\b", text) is None


def test_worked_example_has_the_exact_public_dto_shape():
    example = MATRIX_ENTRY_WORKED_EXAMPLE

    assert isinstance(example, dict)
    assert set(example) == EXAMPLE_KEYS
    assert example["title"] == "Example: reading a₂₃ from the table"

    for key in ("title", "prompt", "answer"):
        assert type(example[key]) is str
        assert example[key].strip() == example[key] and example[key]

    steps = example["steps"]
    assert type(steps) is list
    assert len(steps) >= 3
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step

    # Exact canonical signed integer literal.
    assert example["answer"] == WORKED_ANSWER
    assert str(int(example["answer"])) == example["answer"]


def test_worked_example_asks_for_row_2_column_3_and_shows_the_reading():
    example = MATRIX_ENTRY_WORKED_EXAMPLE

    assert "2 × 3" in example["prompt"]
    assert "row 2, column 3" in example["prompt"]
    assert "exact integer" in example["prompt"]

    text = _text(example["steps"])
    assert "[0, 5, -3]" in text
    assert "third entry of row 2 is -3" in text
    assert "a₂₃" in text
    assert "swapping" in text.lower()
    assert "row-then-column" in text


def test_worked_example_answer_matches_the_lesson_table():
    table = MATRIX_ENTRY_LESSON["matrix_table"]
    target = table["entries"][table["target_row"] - 1][table["target_column"] - 1]
    assert str(target) == MATRIX_ENTRY_WORKED_EXAMPLE["answer"]


def test_worked_example_answer_grades_with_the_exact_integer_public_grader():
    answer = MATRIX_ENTRY_WORKED_EXAMPLE["answer"]
    spec = AnswerSpec(kind="integer", value=answer)

    result = grade_answer_spec(spec, answer)
    assert result.correct is True
    assert result.parsed == -3
    assert result.expected == -3

    # "7" is the entry directly above the target in column 3, and "5" is the
    # neighbouring cell in the same row; both are realistic wrong answers.
    table = MATRIX_ENTRY_LESSON["matrix_table"]
    above = str(table["entries"][0][table["target_column"] - 1])
    beside = str(table["entries"][table["target_row"] - 1][table["target_column"] - 2])
    assert above == "7"
    assert beside == "5"
    for wrong in (above, beside, "0", "3"):
        assert grade_answer_spec(spec, wrong).correct is False


def test_hints_are_three_increasingly_specific_method_hints():
    assert type(MATRIX_ENTRY_HINTS) is list
    assert len(MATRIX_ENTRY_HINTS) == 3
    assert len(set(MATRIX_ENTRY_HINTS)) == 3
    for hint in MATRIX_ENTRY_HINTS:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    first = MATRIX_ENTRY_HINTS[0].lower()
    assert "rows run across" in first
    assert "columns run down" in first

    second = MATRIX_ENTRY_HINTS[1].lower()
    assert "first number names the row" in second
    assert "second number names the column" in second

    third = MATRIX_ENTRY_HINTS[2].lower()
    assert "count both rows and columns from one" in third
    assert "swap" in third
    assert "zero-based" in third
    assert "programming languages" in third


def test_hints_contain_no_digits_worked_values_or_target_position():
    for hint in MATRIX_ENTRY_HINTS:
        assert re.search(r"[0-9]", hint) is None
        for value in WORKED_VALUES:
            assert str(value) not in hint
        assert WORKED_ANSWER not in hint
        assert "a₂₃" not in hint
        assert "row 2" not in hint.lower()
        assert "column 3" not in hint.lower()


def test_lesson_data_is_json_serialisable_and_round_trips_exactly():
    for payload in (
        MATRIX_ENTRY_LESSON,
        MATRIX_ENTRY_WORKED_EXAMPLE,
        MATRIX_ENTRY_HINTS,
    ):
        assert json.loads(json.dumps(payload)) == payload


def test_lesson_module_is_pure_authored_data_with_no_imports():
    source = Path(lesson_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    assert imports == []
    # No activation path, service, database or frontend hook is referenced.
    for forbidden in ("fastapi", "sqlite", "sqlalchemy", "subprocess", "requests"):
        assert forbidden not in source.lower()
