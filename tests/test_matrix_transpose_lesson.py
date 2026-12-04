"""CBSE12-MAT-02D tests: authored rectangular-transpose lesson and example.

Contract under test: the lesson-data module exports fixed, JSON-ready
dictionaries for the lesson, one worked example and three hints. The lesson
transposes the fixed 2 x 3 matrix ``[[2, -1, 4], [0, 3, -2]]`` into the 3 x 2
matrix ``[[2, 0], [-1, 3], [4, -2]]``. It teaches that each row becomes a
column in the same order, that the entry in row i, column j moves to row j,
column i without reversing a row or changing a sign, that transposing twice
returns the original, and that a matrix answer uses commas between columns and
semicolons between rows. The worked example answers exactly
``2, 0; -1, 3; 4, -2``, which the standalone exact matrix grader accepts; the
hints are method-only and contain no digits, worked values, answer or
zero-based indexing assumption.

This module is data only: no app import, mount, graph or database wiring is
exercised here.
"""
import ast
import json
import re
from fractions import Fraction
from pathlib import Path

import mathmentor.matrix_transpose_lesson as lesson_module
from mathmentor.matrix_grading import (
    STATUS_CORRECT,
    STATUS_INCORRECT,
    grade_matrix,
)
from mathmentor.matrix_literal import parse_matrix_literal
from mathmentor.matrix_transpose_lesson import (
    MATRIX_TRANSPOSE_HINTS,
    MATRIX_TRANSPOSE_LESSON,
    MATRIX_TRANSPOSE_WORKED_EXAMPLE,
)

LESSON_KEYS = {"title", "visual", "steps", "why", "transpose_visual"}
TRANSPOSE_VISUAL_KEYS = {"original", "transposed"}
EXAMPLE_KEYS = {"title", "prompt", "steps", "answer"}
ORIGINAL = [[2, -1, 4], [0, 3, -2]]
TRANSPOSED = [[2, 0], [-1, 3], [4, -2]]
WORKED_VALUES = (2, -1, 4, 0, 3, -2)
ANSWER = "2, 0; -1, 3; 4, -2"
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
            MATRIX_TRANSPOSE_LESSON["title"],
            MATRIX_TRANSPOSE_LESSON["visual"],
            *MATRIX_TRANSPOSE_LESSON["steps"],
            MATRIX_TRANSPOSE_LESSON["why"],
            MATRIX_TRANSPOSE_WORKED_EXAMPLE["title"],
            MATRIX_TRANSPOSE_WORKED_EXAMPLE["prompt"],
            *MATRIX_TRANSPOSE_WORKED_EXAMPLE["steps"],
            *MATRIX_TRANSPOSE_HINTS,
        ]
    )


def _independent_transpose(matrix):
    """Read source columns into rows, independent of the authored payload."""
    rows = len(matrix)
    columns = len(matrix[0])
    assert all(len(row) == columns for row in matrix)
    return [
        [matrix[row][column] for row in range(rows)]
        for column in range(columns)
    ]


def test_lesson_has_the_exact_public_dto_shape():
    assert isinstance(MATRIX_TRANSPOSE_LESSON, dict)
    assert set(MATRIX_TRANSPOSE_LESSON) == LESSON_KEYS
    assert MATRIX_TRANSPOSE_LESSON["title"] == "Transposing a matrix"

    visual = MATRIX_TRANSPOSE_LESSON["visual"]
    assert type(visual) is str
    assert visual.strip() == visual and visual

    steps = MATRIX_TRANSPOSE_LESSON["steps"]
    assert type(steps) is list
    assert len(steps) >= 6
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step
        assert step.endswith(".")

    why = MATRIX_TRANSPOSE_LESSON["why"]
    assert type(why) is str
    assert why.strip() == why and why

    transpose_visual = MATRIX_TRANSPOSE_LESSON["transpose_visual"]
    assert isinstance(transpose_visual, dict)
    assert set(transpose_visual) == TRANSPOSE_VISUAL_KEYS
    assert transpose_visual["original"] == ORIGINAL
    assert transpose_visual["transposed"] == TRANSPOSED
    for key in ("original", "transposed"):
        matrix = transpose_visual[key]
        assert type(matrix) is list
        assert all(type(row) is list for row in matrix)
        assert all(type(value) is int for row in matrix for value in row)
        assert len({len(row) for row in matrix}) == 1


def test_transpose_visual_is_the_exact_example_and_the_real_transpose():
    visual = MATRIX_TRANSPOSE_LESSON["transpose_visual"]
    original = visual["original"]
    transposed = visual["transposed"]

    assert original == [[2, -1, 4], [0, 3, -2]]
    assert transposed == [[2, 0], [-1, 3], [4, -2]]
    assert (len(original), len(original[0])) == (2, 3)
    assert (len(transposed), len(transposed[0])) == (3, 2)
    assert _independent_transpose(original) == transposed

    # Cell (i, j) lands at (j, i), with the same value and sign.
    for row_index, row in enumerate(original):
        for column_index, value in enumerate(row):
            assert transposed[column_index][row_index] == value

    # Each original row becomes a transpose column in the same order, so the
    # column is neither reversed nor sign-flipped.
    assert [transposed[row][0] for row in range(3)] == original[0]
    assert [transposed[row][1] for row in range(3)] == original[1]
    assert [transposed[row][0] for row in range(3)] != list(reversed(original[0]))
    assert _independent_transpose(transposed) == original


def test_visual_is_plain_text_with_both_matrices_dimensions_and_cells():
    visual = MATRIX_TRANSPOSE_LESSON["visual"]

    assert "[[2, -1, 4], [0, 3, -2]]" in visual
    assert "[[2, 0], [-1, 3], [4, -2]]" in visual
    assert "2 rows by 3 columns" in visual
    assert "3 rows by 2 columns" in visual
    assert "Row 1 is [2, -1, 4]" in visual
    assert "row 2 is [0, 3, -2]" in visual
    assert "Row 1 is [2, 0]" in visual
    assert "row 2 is [-1, 3]" in visual
    assert "row 3 is [4, -2]" in visual
    assert "Original row 1, [2, -1, 4], becomes transposed column 1" in visual
    assert "Original row 2, [0, 3, -2], becomes transposed column 2" in visual
    for value in WORKED_VALUES:
        assert str(value) in visual

    # Screen-readable plain text only: no markup, formula delimiters or
    # colour dependence.
    for marker in ("$", "\\", "<", ">", "{", "}"):
        assert marker not in visual
    lowered = visual.lower()
    for word in COLOR_WORDS:
        assert word not in lowered


def test_steps_teach_each_row_becomes_a_column_in_the_same_order():
    text = _text(MATRIX_TRANSPOSE_LESSON["steps"])

    assert "every row of the original becomes one column" in text
    assert "every column of the original becomes one row" in text
    assert "same left-to-right order" in text
    assert "row 1 [2, -1, 4] becomes column 1 [2, -1, 4]" in text
    assert "row 2 [0, 3, -2] becomes column 2 [0, 3, -2]" in text
    assert "from top to bottom" in text
    assert "2 × 3" in text
    assert "3 × 2" in text


def test_steps_teach_cell_swap_without_row_reversal_or_sign_change():
    text = _text(MATRIX_TRANSPOSE_LESSON["steps"])

    assert "row i, column j moves to row j, column i" in text
    assert "4 in row 1, column 3 moves to row 3, column 1" in text
    assert "0 in row 2, column 1 moves to row 1, column 2" in text
    assert "Do not reverse a row" in text
    assert "do not change any sign" in text
    assert "-1 remains negative" in text
    assert "keeps its value and sign" in text


def test_steps_show_double_transpose_and_explain_the_answer_syntax():
    text = _text(MATRIX_TRANSPOSE_LESSON["steps"])

    assert "Transposing twice returns the original matrix" in text
    assert "[[2, 0], [-1, 3], [4, -2]] gives [[2, -1, 4], [0, 3, -2]]" in text
    assert "comma between" in text
    assert "semicolon between rows" in text
    assert "no brackets" in text
    assert ANSWER in text


def test_why_is_a_short_computing_tie_to_swapping_tabular_axes():
    why = MATRIX_TRANSPOSE_LESSON["why"]
    lowered = why.lower()

    assert why.count(".") == 1
    assert why.endswith(".")
    assert len(why) <= 400
    assert "computing" in lowered
    assert "tabular data" in lowered
    assert "rows and columns" in lowered
    assert "axes" in lowered
    assert "transpose" in lowered
    assert "sensor" in lowered
    assert "day" in lowered
    assert "exchanged row and column positions" in lowered

    for word in ("exam", "syllabus", "board", "cbse", "chapter", "official", "complete"):
        assert word not in lowered


def test_all_learner_facing_text_avoids_official_provenance_claims():
    text = _lesson_text().lower()

    for word in PROVENANCE_WORDS:
        assert re.search(rf"\b{re.escape(word)}\b", text) is None


def test_worked_example_has_the_exact_public_dto_shape_and_prompt():
    example = MATRIX_TRANSPOSE_WORKED_EXAMPLE

    assert isinstance(example, dict)
    assert set(example) == EXAMPLE_KEYS
    assert example["title"] == "Example: transposing a 2 × 3 matrix"

    for key in ("title", "prompt", "answer"):
        assert type(example[key]) is str
        assert example[key].strip() == example[key] and example[key]

    steps = example["steps"]
    assert type(steps) is list
    assert len(steps) >= 4
    for step in steps:
        assert type(step) is str
        assert step.strip() == step and step
        assert step.endswith(".")

    prompt = example["prompt"]
    assert "[[2, -1, 4], [0, 3, -2]]" in prompt
    assert "2 rows and 3 columns" in prompt
    assert "What is its transpose?" in prompt
    assert "comma between columns" in prompt
    assert "semicolon between rows" in prompt
    assert "no brackets" in prompt

    assert example["answer"] == ANSWER
    assert example["answer"].count(";") == 2
    assert example["answer"].count(",") == 3
    assert "[" not in example["answer"] and "]" not in example["answer"]


def test_worked_answer_parses_to_the_independently_computed_transpose():
    expected = tuple(
        tuple(Fraction(value) for value in row)
        for row in _independent_transpose(ORIGINAL)
    )
    parsed = parse_matrix_literal(MATRIX_TRANSPOSE_WORKED_EXAMPLE["answer"])

    assert parsed == expected
    assert parsed == (
        (Fraction(2), Fraction(0)),
        (Fraction(-1), Fraction(3)),
        (Fraction(4), Fraction(-2)),
    )
    assert len(parsed) == 3
    assert {len(row) for row in parsed} == {2}
    # No entry silently changed sign during the row-to-column move.
    assert parsed[1][0] == -1
    assert parsed[2][1] == -2


def test_worked_answer_passes_standalone_grade_matrix_in_exact_orientation():
    result = grade_matrix(
        MATRIX_TRANSPOSE_WORKED_EXAMPLE["answer"],
        MATRIX_TRANSPOSE_WORKED_EXAMPLE["answer"],
    )

    assert result.status == STATUS_CORRECT
    assert result.correct is True
    assert result.parsed == result.expected
    assert result.parsed is not None
    assert tuple(len(row) for row in result.parsed) == (2, 2, 2)


def test_wrong_orientation_is_rejected_by_standalone_grade_matrix():
    expected = MATRIX_TRANSPOSE_WORKED_EXAMPLE["answer"]

    # Copying the displayed input keeps its 2 x 3 shape and is never the
    # transpose.
    copied = grade_matrix("2, -1, 4; 0, 3, -2", expected)
    assert copied.status == STATUS_INCORRECT
    assert copied.correct is False
    assert copied.parsed is not None
    assert tuple(len(row) for row in copied.parsed) == (3, 3)

    # Reversing each row also has the wrong shape and the wrong order.
    reversed_rows = grade_matrix("4, -1, 2; -2, 3, 0", expected)
    assert reversed_rows.status == STATUS_INCORRECT
    assert reversed_rows.correct is False


def test_equivalent_fraction_cells_are_accepted_by_standalone_grade_matrix():
    result = grade_matrix(
        "2/1, 0/5; -1/1, 3/1; 4/1, -2/1",
        MATRIX_TRANSPOSE_WORKED_EXAMPLE["answer"],
    )

    assert result.status == STATUS_CORRECT
    assert result.correct is True
    assert result.parsed == (
        (Fraction(2), Fraction(0)),
        (Fraction(-1), Fraction(3)),
        (Fraction(4), Fraction(-2)),
    )


def test_hints_are_three_increasingly_specific_method_hints():
    assert type(MATRIX_TRANSPOSE_HINTS) is list
    assert len(MATRIX_TRANSPOSE_HINTS) == 3
    assert len(set(MATRIX_TRANSPOSE_HINTS)) == 3
    for hint in MATRIX_TRANSPOSE_HINTS:
        assert type(hint) is str
        assert hint.strip() == hint and hint

    first = MATRIX_TRANSPOSE_HINTS[0].lower()
    assert "transpose swaps the rows and columns" in first
    assert "row count" in first
    assert "column count" in first

    second = MATRIX_TRANSPOSE_HINTS[1].lower()
    assert "original rows from top to bottom" in second
    assert "left-to-right order" in second
    assert "one column of the transpose" in second

    third = MATRIX_TRANSPOSE_HINTS[2].lower()
    assert "labels are exchanged" in third
    assert "value and sign stay the same" in third
    assert "transposing twice returns the original" in third
    assert "commas between columns" in third
    assert "semicolon between rows" in third


def test_hints_contain_no_digits_worked_values_or_zero_based_assumption():
    for hint in MATRIX_TRANSPOSE_HINTS:
        lowered = hint.lower()
        assert re.search(r"[0-9]", hint) is None
        assert "zero" not in lowered
        assert "index" not in lowered
        assert "row 1" not in lowered
        assert "column 1" not in lowered
        for value in WORKED_VALUES:
            assert str(value) not in hint
        assert ANSWER not in hint


def test_lesson_data_is_json_serialisable_and_round_trips_exactly():
    for payload in (
        MATRIX_TRANSPOSE_LESSON,
        MATRIX_TRANSPOSE_WORKED_EXAMPLE,
        MATRIX_TRANSPOSE_HINTS,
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
