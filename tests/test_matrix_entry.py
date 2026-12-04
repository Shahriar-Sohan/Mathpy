"""Tests for CBSE12-MAT-01A: original deterministic matrix-entry generator.

Contract under test: ``generate_matrix_entry(seed)`` returns a frozen
``MatrixEntryQuestion`` with a 2-3 by 2-3 tuple-of-tuples of exact integer
entries in [-9, 9], a one-based row/column position, the exact entry there as
a canonical integer string, and a self-contained plain-English prompt that
labels every row and explains the one-based convention. Each matrix contains
at least one zero and at least one negative entry, and rectangular shapes are
generated alongside square ones. All seeds are fixed, so pinned regression
values are stable.
"""
from dataclasses import FrozenInstanceError, fields, is_dataclass

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.matrix_entry import (
    MAX_DIMENSION,
    MAX_ENTRY,
    MAX_SEED_CHARS,
    MIN_DIMENSION,
    MIN_ENTRY,
    MatrixEntryQuestion,
    generate_matrix_entry,
)

SHAPES = ((2, 2), (2, 3), (3, 2), (3, 3))


def _shape(question: MatrixEntryQuestion) -> tuple[int, int]:
    return len(question.entries), len(question.entries[0])


def _find_question(predicate, *, limit: int = 500) -> MatrixEntryQuestion:
    for i in range(limit):
        question = generate_matrix_entry(f"search-{i}")
        if predicate(question):
            return question
    raise AssertionError(f"no matching question found in {limit} deterministic seeds")


def test_question_is_a_frozen_dataclass_with_exact_fields():
    question = generate_matrix_entry("frozen")
    assert is_dataclass(question)
    assert isinstance(question, MatrixEntryQuestion)
    assert [field.name for field in fields(question)] == [
        "entries",
        "row",
        "column",
        "answer_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "row", 1)


def test_same_seed_is_deterministic():
    first = generate_matrix_entry("stable-seed")
    second = generate_matrix_entry("stable-seed")
    assert first == second
    assert first.prompt == second.prompt


def test_dimensions_are_two_or_three_with_consistent_row_lengths():
    for i in range(200):
        question = generate_matrix_entry(f"dimensions-{i}")
        assert isinstance(question.entries, tuple)
        assert MIN_DIMENSION <= len(question.entries) <= MAX_DIMENSION
        row_lengths = {len(row) for row in question.entries}
        assert len(row_lengths) == 1
        columns = row_lengths.pop()
        assert MIN_DIMENSION <= columns <= MAX_DIMENSION
        for row in question.entries:
            assert isinstance(row, tuple)
            for value in row:
                assert type(value) is int


def test_entries_fit_the_closed_integer_bounds():
    assert MIN_ENTRY == -9
    assert MAX_ENTRY == 9
    for i in range(200):
        question = generate_matrix_entry(f"bounds-{i}")
        for row in question.entries:
            for value in row:
                assert MIN_ENTRY <= value <= MAX_ENTRY


def test_every_matrix_contains_a_zero_and_a_negative_entry():
    for i in range(200):
        question = generate_matrix_entry(f"special-values-{i}")
        values = [value for row in question.entries for value in row]
        assert 0 in values
        assert any(value < 0 for value in values)


def test_selection_is_one_based_and_row_major_not_row_column_swapped():
    for i in range(300):
        question = generate_matrix_entry(f"selection-{i}")
        assert 1 <= question.row <= len(question.entries)
        assert 1 <= question.column <= len(question.entries[0])
        assert question.answer_literal == str(
            question.entries[question.row - 1][question.column - 1]
        )
        assert question.answer_literal == str(int(question.answer_literal))

    # A rectangular, non-diagonal case where the transposed lookup is also
    # in bounds but holds a different value proves the two indices are not
    # swapped.
    def transposed_is_valid_and_different(candidate: MatrixEntryQuestion) -> bool:
        rows, columns = _shape(candidate)
        if rows == columns or candidate.row == candidate.column:
            return False
        if candidate.column > rows or candidate.row > columns:
            return False
        row_major = candidate.entries[candidate.row - 1][candidate.column - 1]
        transposed = candidate.entries[candidate.column - 1][candidate.row - 1]
        return row_major != transposed

    question = _find_question(transposed_is_valid_and_different)
    row_major = question.entries[question.row - 1][question.column - 1]
    transposed = question.entries[question.column - 1][question.row - 1]
    assert row_major != transposed
    assert int(question.answer_literal) == row_major
    assert int(question.answer_literal) != transposed


def test_all_allowed_shapes_are_reached_across_seeds():
    shapes = {
        _shape(generate_matrix_entry(f"coverage-{i}"))
        for i in range(200)
    }
    assert shapes == set(SHAPES)


@pytest.mark.parametrize("shape", [(2, 3), (3, 2)])
def test_rectangular_matrices_are_generated(shape):
    question = _find_question(lambda candidate: _shape(candidate) == shape)
    assert len(question.entries) != len(question.entries[0])
    assert _shape(question) == shape
    assert 1 <= question.row <= shape[0]
    assert 1 <= question.column <= shape[1]
    assert question.answer_literal == str(
        question.entries[question.row - 1][question.column - 1]
    )


def test_prompt_labels_every_row_and_explains_the_one_based_convention():
    for i in range(100):
        question = generate_matrix_entry(f"prompt-{i}")
        rows, columns = _shape(question)
        prompt = question.prompt
        assert f"A matrix has {rows} rows and {columns} columns." in prompt
        for index, values in enumerate(question.entries, start=1):
            rendered = ", ".join(str(value) for value in values)
            assert f"Row {index}: [{rendered}]" in prompt
        assert "Rows are numbered from 1 starting at the top" in prompt
        assert "columns are numbered from 1 starting at the left" in prompt
        assert f"What is the entry in row {question.row}, column {question.column}?" in prompt
        assert "Give the exact integer." in prompt
        assert prompt.strip() == prompt
        # Plain text only: no KaTeX/LaTeX delimiters or markup assumptions.
        assert "$" not in prompt
        assert "\\" not in prompt


def test_zero_answer_grades_exactly():
    question = _find_question(lambda candidate: candidate.answer_literal == "0")
    assert question.entries[question.row - 1][question.column - 1] == 0
    answer = AnswerSpec(kind="integer", value=question.answer_literal)
    result = grade_answer_spec(answer, "0")
    assert result.correct is True
    assert result.parsed == 0
    assert result.expected == 0
    for wrong in ("-1", "1"):
        assert grade_answer_spec(answer, wrong).correct is False


def test_negative_answer_grades_exactly():
    question = _find_question(lambda candidate: candidate.answer_literal.startswith("-"))
    expected = int(question.answer_literal)
    assert expected < 0
    assert question.answer_literal == str(
        question.entries[question.row - 1][question.column - 1]
    )
    answer = AnswerSpec(kind="integer", value=question.answer_literal)
    result = grade_answer_spec(answer, question.answer_literal)
    assert result.correct is True
    assert result.parsed == expected
    assert result.expected == expected
    for wrong in (str(expected + 1), str(-expected)):
        assert grade_answer_spec(answer, wrong).correct is False


def test_different_seeds_vary():
    questions = [generate_matrix_entry(f"vary-{i}") for i in range(80)]
    assert len({question.entries for question in questions}) > 1
    assert len({question.answer_literal for question in questions}) > 1


def test_pinned_regression_values():
    # Pinned end-to-end for all four shapes, so a silent drift in the
    # dimension, entry, position or prompt digests fails loudly.
    assert generate_matrix_entry("pin-shape-1") == MatrixEntryQuestion(
        entries=((-9, -9, -4), (-9, 0, -9)),
        row=1,
        column=3,
        answer_literal="-4",
        prompt=(
            "A matrix has 2 rows and 3 columns. "
            "Row 1: [-9, -9, -4]. Row 2: [-9, 0, -9]. "
            "Rows are numbered from 1 starting at the top, and columns are "
            "numbered from 1 starting at the left. "
            "What is the entry in row 1, column 3? Give the exact integer."
        ),
    )
    assert generate_matrix_entry("pin-shape-4") == MatrixEntryQuestion(
        entries=((-1, -6), (0, 0), (8, -6)),
        row=3,
        column=2,
        answer_literal="-6",
        prompt=(
            "A matrix has 3 rows and 2 columns. "
            "Row 1: [-1, -6]. Row 2: [0, 0]. Row 3: [8, -6]. "
            "Rows are numbered from 1 starting at the top, and columns are "
            "numbered from 1 starting at the left. "
            "What is the entry in row 3, column 2? Give the exact integer."
        ),
    )
    assert generate_matrix_entry("pin-shape-0") == MatrixEntryQuestion(
        entries=((-4, -5, -4), (-1, -6, -8), (9, 0, 8)),
        row=2,
        column=1,
        answer_literal="-1",
        prompt=(
            "A matrix has 3 rows and 3 columns. "
            "Row 1: [-4, -5, -4]. Row 2: [-1, -6, -8]. Row 3: [9, 0, 8]. "
            "Rows are numbered from 1 starting at the top, and columns are "
            "numbered from 1 starting at the left. "
            "What is the entry in row 2, column 1? Give the exact integer."
        ),
    )
    assert generate_matrix_entry("pin-shape-2") == MatrixEntryQuestion(
        entries=((0, -3), (-7, -2)),
        row=2,
        column=1,
        answer_literal="-7",
        prompt=(
            "A matrix has 2 rows and 2 columns. "
            "Row 1: [0, -3]. Row 2: [-7, -2]. "
            "Rows are numbered from 1 starting at the top, and columns are "
            "numbered from 1 starting at the left. "
            "What is the entry in row 2, column 1? Give the exact integer."
        ),
    )


def test_malformed_seed_is_rejected():
    for seed in (None, 7, b"bytes", True, ["seed"], 1.5):
        with pytest.raises(ValueError):
            generate_matrix_entry(seed)


def test_empty_or_overlong_seed_is_rejected():
    for seed in ("", "x" * (MAX_SEED_CHARS + 1)):
        with pytest.raises(ValueError):
            generate_matrix_entry(seed)


def test_seed_must_be_valid_utf8():
    for seed in ("\ud800", "ok\udfff"):
        with pytest.raises(ValueError):
            generate_matrix_entry(seed)


def test_seed_of_exactly_128_characters_is_accepted():
    seed = "seed-" + "x" * (MAX_SEED_CHARS - 5)
    assert len(seed) == MAX_SEED_CHARS
    first = generate_matrix_entry(seed)
    second = generate_matrix_entry(seed)
    assert first == second


def test_non_ascii_utf8_seed_is_accepted_and_deterministic():
    seed = "café-数学-π"
    first = generate_matrix_entry(seed)
    second = generate_matrix_entry(seed)
    assert first == second
    assert MIN_DIMENSION <= len(first.entries) <= MAX_DIMENSION
    assert all(
        MIN_ENTRY <= value <= MAX_ENTRY
        for row in first.entries
        for value in row
    )
