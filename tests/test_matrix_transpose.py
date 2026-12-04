"""Tests for CBSE12-MAT-02B: original deterministic matrix-transpose generator.

Contract under test: ``generate_matrix_transpose(seed)`` returns a frozen
``MatrixTransposeQuestion`` whose ``entries`` are a 2-3 by 2-3 tuple of exact
integer rows in [-9, 9], whose ``expected_transpose`` is the exact row/column
swap, whose ``answer_literal`` serializes that transpose in the matrix-literal
grammar, and whose prompt labels every displayed row and asks for the
transpose without a worked answer. Every generated matrix is rectangular or
nonsymmetric, so copying the input can never be correct.

This original exercise is pinned to one nearby slice of the official CBSE
Class XII Matrices chapter, page 7 (transpose of a matrix). The tests make no
equality, symmetry, mastery or full-coverage claim.
"""
from dataclasses import FrozenInstanceError, fields, is_dataclass
from fractions import Fraction

import pytest

import mathmentor.matrix_transpose as matrix_transpose
from mathmentor.matrix_literal import MAX_RAW_CHARS, parse_matrix_literal
from mathmentor.matrix_transpose import (
    MAX_DIMENSION,
    MAX_ENTRY,
    MAX_SEED_CHARS,
    MIN_DIMENSION,
    MIN_ENTRY,
    SHAPES,
    MatrixTransposeQuestion,
    generate_matrix_transpose,
)


def _matrix_shape(matrix: tuple[tuple[int, ...], ...]) -> tuple[int, int]:
    return len(matrix), len(matrix[0])


def _shape(question: MatrixTransposeQuestion) -> tuple[int, int]:
    return _matrix_shape(question.entries)


def _reference_transpose(
    entries: tuple[tuple[int, ...], ...]
) -> tuple[tuple[int, ...], ...]:
    """Independent row/column swap built by reading source columns."""
    rows = len(entries)
    columns = len(entries[0])
    return tuple(
        tuple(entries[row][column] for row in range(rows))
        for column in range(columns)
    )


def _is_symmetric(entries: tuple[tuple[int, ...], ...]) -> bool:
    rows = len(entries)
    columns = len(entries[0])
    if rows != columns:
        return False
    return all(
        entries[row][column] == entries[column][row]
        for row in range(rows)
        for column in range(columns)
    )


def _serialize(entries: tuple[tuple[int, ...], ...]) -> str:
    return "; ".join(", ".join(str(value) for value in row) for row in entries)


def _find_question(predicate, *, limit: int = 1000) -> MatrixTransposeQuestion:
    for i in range(limit):
        question = generate_matrix_transpose(f"search-{i}")
        if predicate(question):
            return question
    raise AssertionError(f"no matching question found in {limit} deterministic seeds")


def test_question_is_a_frozen_dataclass_with_exact_fields():
    question = generate_matrix_transpose("frozen")
    assert is_dataclass(question)
    assert isinstance(question, MatrixTransposeQuestion)
    assert [field.name for field in fields(question)] == [
        "entries",
        "expected_transpose",
        "answer_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "entries", ())
    assert isinstance(question.entries, tuple)
    assert all(isinstance(row, tuple) for row in question.entries)
    assert all(type(value) is int for row in question.entries for value in row)
    assert isinstance(question.expected_transpose, tuple)
    assert all(isinstance(row, tuple) for row in question.expected_transpose)
    assert all(
        type(value) is int
        for row in question.expected_transpose
        for value in row
    )


def test_same_seed_is_deterministic():
    first = generate_matrix_transpose("stable-seed")
    second = generate_matrix_transpose("stable-seed")
    assert first == second
    assert first.prompt == second.prompt


def test_different_seeds_vary():
    questions = [generate_matrix_transpose(f"vary-{i}") for i in range(80)]
    assert len({question.entries for question in questions}) > 1
    assert len({question.expected_transpose for question in questions}) > 1
    assert len({question.answer_literal for question in questions}) > 1
    assert len({question.prompt for question in questions}) > 1


def test_all_four_shapes_are_reached_and_dimensions_stay_bounded():
    assert MIN_DIMENSION == 2
    assert MAX_DIMENSION == 3
    assert SHAPES == ((2, 3), (3, 2), (2, 2), (3, 3))
    seen = set()
    for i in range(400):
        question = generate_matrix_transpose(f"shapes-{i}")
        rows, columns = _shape(question)
        assert MIN_DIMENSION <= rows <= MAX_DIMENSION
        assert MIN_DIMENSION <= columns <= MAX_DIMENSION
        assert (rows, columns) in SHAPES
        assert len({len(row) for row in question.entries}) == 1
        seen.add((rows, columns))
    assert seen == set(SHAPES)


def test_entries_and_expected_transpose_are_exact_bounded_integers():
    assert MIN_ENTRY == -9
    assert MAX_ENTRY == 9
    for i in range(300):
        question = generate_matrix_transpose(f"bounds-{i}")
        for row in question.entries:
            for value in row:
                assert type(value) is int
                assert MIN_ENTRY <= value <= MAX_ENTRY
        for row in question.expected_transpose:
            for value in row:
                assert type(value) is int
                assert MIN_ENTRY <= value <= MAX_ENTRY


def test_every_matrix_has_a_zero_and_a_negative_entry():
    for i in range(200):
        question = generate_matrix_transpose(f"special-values-{i}")
        values = [value for row in question.entries for value in row]
        assert 0 in values
        assert any(value < 0 for value in values)


def test_square_outputs_are_never_symmetric_and_copying_input_never_passes():
    for i in range(500):
        question = generate_matrix_transpose(f"symmetry-guard-{i}")
        rows, columns = _shape(question)
        assert _matrix_shape(question.expected_transpose) == (columns, rows)
        if rows == columns:
            assert not _is_symmetric(question.entries)
        assert question.expected_transpose != question.entries
        assert question.answer_literal != _serialize(question.entries)


def test_symmetric_square_input_is_repaired_by_one_bounded_off_diagonal_value():
    cases = (
        ("edge-negative", ((5, -9), (-9, 3))),
        ("edge-positive", ((-4, 9), (9, -8))),
        ("three-by-three", ((0, 4, -4), (4, -2, 9), (-4, 9, -5))),
    )
    for seed, symmetric in cases:
        assert _is_symmetric(symmetric)
        repaired = matrix_transpose._ensure_nonsymmetric(seed, symmetric)
        assert _is_symmetric(repaired) is False
        differences = [
            (row, column, symmetric[row][column], repaired[row][column])
            for row in range(len(symmetric))
            for column in range(len(symmetric))
            if symmetric[row][column] != repaired[row][column]
        ]
        assert len(differences) == 1
        row, column, old, new = differences[0]
        assert row != column
        assert MIN_ENTRY <= new <= MAX_ENTRY
        assert new != old
        assert repaired[column][row] == symmetric[column][row] == old
        assert repaired[row][column] != repaired[column][row]
        for other_row in range(len(symmetric)):
            for other_column in range(len(symmetric)):
                if (other_row, other_column) != (row, column):
                    assert (
                        repaired[other_row][other_column]
                        == symmetric[other_row][other_column]
                    )
        assert matrix_transpose._ensure_nonsymmetric(seed, symmetric) == repaired


def test_rectangular_and_nonsymmetric_inputs_are_left_unchanged():
    rectangular = ((1, 2, 3), (4, 5, 6))
    nonsymmetric = ((1, 2), (3, 4))
    assert matrix_transpose._ensure_nonsymmetric("rect", rectangular) is rectangular
    assert matrix_transpose._ensure_nonsymmetric("square", nonsymmetric) is nonsymmetric


def test_generator_repairs_a_real_symmetric_draw_instead_of_returning_it():
    for i in range(3000):
        seed = f"real-symmetric-{i}"
        rows, columns = matrix_transpose._draw_shape(seed)
        raw = matrix_transpose._draw_entries(seed, rows, columns)
        if rows != columns or not _is_symmetric(raw):
            continue
        question = generate_matrix_transpose(seed)
        assert question.entries != raw
        assert not _is_symmetric(question.entries)
        assert question.expected_transpose != question.entries
        return
    pytest.fail("no square symmetric raw draw found in 3000 deterministic seeds")


@pytest.mark.parametrize("shape", [(2, 2), (3, 3)])
def test_square_shapes_are_generated_and_remain_nonsymmetric(shape):
    question = _find_question(lambda candidate: _shape(candidate) == shape)
    assert _shape(question) == shape
    assert not _is_symmetric(question.entries)
    assert question.expected_transpose != question.entries
    assert _matrix_shape(question.expected_transpose) == shape


@pytest.mark.parametrize("shape", [(2, 3), (3, 2)])
def test_rectangular_shapes_transpose_to_reversed_dimensions(shape):
    question = _find_question(lambda candidate: _shape(candidate) == shape)
    assert _shape(question) == shape
    assert _matrix_shape(question.expected_transpose) == (shape[1], shape[0])
    assert question.expected_transpose != question.entries


def test_transpose_orientation_is_exact_and_independent():
    for i in range(400):
        question = generate_matrix_transpose(f"orientation-{i}")
        rows, columns = _shape(question)
        assert _matrix_shape(question.expected_transpose) == (columns, rows)
        for row in range(rows):
            for column in range(columns):
                assert question.expected_transpose[column][row] == question.entries[row][column]
        assert question.expected_transpose == _reference_transpose(question.entries)


def test_negative_and_zero_entries_transpose_to_the_swapped_position():
    for i in range(200):
        question = generate_matrix_transpose(f"special-orientation-{i}")
        source_values = [
            value for row in question.entries for value in row
        ]
        target_values = [
            value for row in question.expected_transpose for value in row
        ]
        assert sorted(source_values) == sorted(target_values)
        for row_index, row in enumerate(question.entries):
            for column_index, value in enumerate(row):
                if value == 0 or value < 0:
                    assert (
                        question.expected_transpose[column_index][row_index]
                        == value
                    )


def test_answer_literal_roundtrips_through_the_exact_matrix_parser():
    for i in range(300):
        question = generate_matrix_transpose(f"literal-{i}")
        assert question.answer_literal == _serialize(question.expected_transpose)
        assert len(question.answer_literal) <= MAX_RAW_CHARS
        parsed = parse_matrix_literal(question.answer_literal)
        assert parsed == tuple(
            tuple(Fraction(value) for value in row)
            for row in question.expected_transpose
        )
        assert len(parsed) == len(question.expected_transpose)
        assert {len(row) for row in parsed} == {
            len(question.expected_transpose[0])
        }
        # The literal grammar is exact and copy-resistant: parsing the
        # transpose must differ from parsing the displayed input.
        assert parsed != parse_matrix_literal(_serialize(question.entries))
        if any(value < 0 for row in question.expected_transpose for value in row):
            assert "-" in question.answer_literal
        if any(value == 0 for row in question.expected_transpose for value in row):
            assert "0" in question.answer_literal


def test_prompt_labels_every_row_and_asks_for_plain_bracket_free_transpose():
    for i in range(150):
        question = generate_matrix_transpose(f"prompt-{i}")
        rows, columns = _shape(question)
        prompt = question.prompt
        assert f"A matrix has {rows} rows and {columns} columns." in prompt
        for index, values in enumerate(question.entries, start=1):
            rendered = ", ".join(str(value) for value in values)
            assert f"Row {index}: {rendered}." in prompt
        assert "What is its transpose?" in prompt
        assert "a comma between columns" in prompt
        assert "a semicolon between rows" in prompt
        assert "no brackets" in prompt
        assert "[" not in prompt
        assert "]" not in prompt
        assert ";" not in prompt
        assert "\\" not in prompt
        assert prompt.strip() == prompt
        # No worked answer: the serialized transpose requires semicolons, and
        # the prompt contains no semicolon character at all.
        assert question.answer_literal not in prompt


@pytest.mark.parametrize(
    "seed",
    [None, 7, b"bytes", True, ["seed"], ("seed",), 1.5, object()],
)
def test_malformed_seed_is_rejected(seed):
    with pytest.raises(ValueError):
        generate_matrix_transpose(seed)


def test_empty_or_overlong_seed_is_rejected():
    for seed in ("", "x" * (MAX_SEED_CHARS + 1)):
        with pytest.raises(ValueError):
            generate_matrix_transpose(seed)


def test_seed_must_be_valid_utf8():
    for seed in ("\ud800", "ok\udfff"):
        with pytest.raises(ValueError):
            generate_matrix_transpose(seed)


def test_seed_of_exactly_128_characters_is_accepted():
    seed = "seed-" + "x" * (MAX_SEED_CHARS - 5)
    assert len(seed) == MAX_SEED_CHARS
    first = generate_matrix_transpose(seed)
    second = generate_matrix_transpose(seed)
    assert first == second
    assert _shape(first) in SHAPES


def test_non_ascii_utf8_seed_is_accepted_and_deterministic():
    seed = "café-数学-π"
    first = generate_matrix_transpose(seed)
    second = generate_matrix_transpose(seed)
    assert first == second
    assert _shape(first) in SHAPES


def test_pinned_regression_values():
    # Pinned end-to-end for all four shapes, so a silent drift in shape,
    # entry, repair, transpose, serialization or prompt digests fails loudly.
    assert generate_matrix_transpose("pin-2x3-0") == MatrixTransposeQuestion(
        entries=((1, -2, -4), (0, -1, 3)),
        expected_transpose=((1, 0), (-2, -1), (-4, 3)),
        answer_literal="1, 0; -2, -1; -4, 3",
        prompt=(
            "A matrix has 2 rows and 3 columns. "
            "Row 1: 1, -2, -4. Row 2: 0, -1, 3. "
            "What is its transpose? Write the transpose with a comma between "
            "columns, a semicolon between rows, and no brackets."
        ),
    )
    assert generate_matrix_transpose("pin-3x2-7") == MatrixTransposeQuestion(
        entries=((-4, 3), (4, 9), (2, 0)),
        expected_transpose=((-4, 4, 2), (3, 9, 0)),
        answer_literal="-4, 4, 2; 3, 9, 0",
        prompt=(
            "A matrix has 3 rows and 2 columns. "
            "Row 1: -4, 3. Row 2: 4, 9. Row 3: 2, 0. "
            "What is its transpose? Write the transpose with a comma between "
            "columns, a semicolon between rows, and no brackets."
        ),
    )
    assert generate_matrix_transpose("pin-square-4") == MatrixTransposeQuestion(
        entries=((-1, 5), (8, 0)),
        expected_transpose=((-1, 8), (5, 0)),
        answer_literal="-1, 8; 5, 0",
        prompt=(
            "A matrix has 2 rows and 2 columns. "
            "Row 1: -1, 5. Row 2: 8, 0. "
            "What is its transpose? Write the transpose with a comma between "
            "columns, a semicolon between rows, and no brackets."
        ),
    )
    assert generate_matrix_transpose("pin-square-1") == MatrixTransposeQuestion(
        entries=((0, 9, -8), (6, -5, -6), (9, -3, -8)),
        expected_transpose=((0, 6, 9), (9, -5, -3), (-8, -6, -8)),
        answer_literal="0, 6, 9; 9, -5, -3; -8, -6, -8",
        prompt=(
            "A matrix has 3 rows and 3 columns. "
            "Row 1: 0, 9, -8. Row 2: 6, -5, -6. Row 3: 9, -3, -8. "
            "What is its transpose? Write the transpose with a comma between "
            "columns, a semicolon between rows, and no brackets."
        ),
    )
