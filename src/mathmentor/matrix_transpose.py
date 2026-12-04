"""Original deterministic generation for CBSE12-MAT-02B: transpose of a matrix.

A small matrix is shown with every row explicitly labelled. The learner is
asked for its transpose, written with a comma between columns and a semicolon
between rows, without brackets. The expected transpose is computed exactly by
swapping rows and columns before the prompt is built; the prompt never shows a
worked answer.

Every choice comes from its own labelled SHA-256 digest: the shape, each
entry, the guaranteed zero and negative positions, and any symmetry repair.
There is no ``random``, no float, no external data and no I/O. Shapes are 2x3,
3x2, 2x2 and 3x3, every entry is in [-9, 9], and every generated matrix is
rectangular or nonsymmetric, so copying the displayed matrix can never be a
correct transpose.

This original exercise maps to one nearby slice of the official CBSE Class
XII Matrices chapter, page 7 (transpose of a matrix). It is not official exam
text and makes no equality, symmetry, mastery or full-coverage claim.

This module is intentionally unwired: nothing here is connected to the graph,
content registry or checkpoints.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

MIN_DIMENSION = 2
MAX_DIMENSION = 3
MIN_ENTRY = -9
MAX_ENTRY = 9
MAX_SEED_CHARS = 128

# Rectangular shapes first so both orientations are generated, plus both
# square shapes required for the symmetry guard.
SHAPES = ((2, 3), (3, 2), (2, 2), (3, 3))

_HASH_DOMAIN = "mathmentor.matrix_transpose.v1"
_FIELD_SEPARATOR = "\x1f"
_ENTRY_SPAN = MAX_ENTRY - MIN_ENTRY + 1


@dataclass(frozen=True)
class MatrixTransposeQuestion:
    """One matrix-transpose question.

    ``entries`` is a tuple of equally long row tuples holding the displayed
    matrix, with every entry an exact integer in [-9, 9].
    ``expected_transpose`` is the exact transpose as a tuple of equally long
    row tuples. ``answer_literal`` is that transpose serialized in the
    matrix-literal grammar, using ``, `` between columns and ``; `` between
    rows. ``prompt`` shows the matrix with labelled rows and asks for its
    transpose without giving a worked answer.
    """

    entries: tuple[tuple[int, ...], ...]
    expected_transpose: tuple[tuple[int, ...], ...]
    answer_literal: str
    prompt: str


def _sha256_int(*fields: object) -> int:
    """Hash domain-separated fields into a non-negative integer."""
    payload = _FIELD_SEPARATOR.join([_HASH_DOMAIN, *(str(field) for field in fields)])
    return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest(), "big")


def _validate_seed(seed: object) -> str:
    # Same bounded UTF-8 policy as the matrix-entry generator, stated locally
    # so this module has no private dependency on that module.
    if not isinstance(seed, str):
        raise ValueError(f"seed must be a string, not {type(seed).__name__}")
    if not seed:
        raise ValueError("seed must be a non-empty string")
    if len(seed) > MAX_SEED_CHARS:
        raise ValueError(f"seed must be at most {MAX_SEED_CHARS} characters")
    try:
        seed.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("seed must be a valid UTF-8 string") from exc
    return seed


def _draw_shape(seed: str) -> tuple[int, int]:
    """Draw one of the four allowed shapes from a labelled digest."""
    return SHAPES[_sha256_int("shape", seed) % len(SHAPES)]


def _draw_entries(seed: str, rows: int, columns: int) -> tuple[tuple[int, ...], ...]:
    """Draw all entries, then place one zero and one non-zero negative.

    For square matrices the guaranteed zero and negative positions are both
    on the leading diagonal. Symmetry repair only changes an off-diagonal
    cell, so those two special values survive for both square shapes. For
    rectangular matrices the two positions are drawn independently from
    labelled digests and forced distinct.
    """
    cells = [
        MIN_ENTRY + _sha256_int("entry", seed, row, column) % _ENTRY_SPAN
        for row in range(1, rows + 1)
        for column in range(1, columns + 1)
    ]

    if rows == columns:
        zero_diagonal = _sha256_int("zero_cell", seed, rows, columns) % rows
        negative_diagonal = (
            zero_diagonal
            + 1
            + _sha256_int("negative_cell", seed, rows, columns) % (rows - 1)
        ) % rows
        zero_index = zero_diagonal * (columns + 1)
        negative_index = negative_diagonal * (columns + 1)
    else:
        cell_count = rows * columns
        zero_index = _sha256_int("zero_cell", seed, rows, columns) % cell_count
        negative_index = _sha256_int(
            "negative_cell", seed, rows, columns
        ) % (cell_count - 1)
        if negative_index >= zero_index:
            negative_index += 1

    cells[zero_index] = 0
    cells[negative_index] = -(
        1 + _sha256_int("negative_value", seed, rows, columns) % 9
    )
    return tuple(
        tuple(cells[start:start + columns])
        for start in range(0, rows * columns, columns)
    )


def _is_symmetric(entries: tuple[tuple[int, ...], ...]) -> bool:
    """Return whether a square matrix equals its own transpose."""
    rows = len(entries)
    columns = len(entries[0])
    if rows != columns:
        return False
    return all(
        entries[row][column] == entries[column][row]
        for row in range(rows)
        for column in range(row + 1, columns)
    )


def _ensure_nonsymmetric(
    seed: str, entries: tuple[tuple[int, ...], ...]
) -> tuple[tuple[int, ...], ...]:
    """Make a symmetric square matrix nonsymmetric with one bounded change.

    One off-diagonal cell is selected deterministically, and its replacement
    is drawn from [-9, 9] excluding the old value. Its opposite cell is left
    untouched, so the pair is guaranteed to differ and copying the input can
    never equal the transpose. Rectangular and already-nonsymmetric matrices
    are returned unchanged.
    """
    if not _is_symmetric(entries):
        return entries

    rows = len(entries)
    off_diagonal = [
        (row, column)
        for row in range(rows)
        for column in range(rows)
        if row != column
    ]
    row, column = off_diagonal[
        _sha256_int("symmetry_repair_cell", seed, rows) % len(off_diagonal)
    ]
    original = entries[row][column]
    # Draw from the 18 values other than ``original`` without rejection.
    replacement = MIN_ENTRY + (
        _sha256_int("symmetry_repair_value", seed, row, column)
        % (_ENTRY_SPAN - 1)
    )
    if replacement >= original:
        replacement += 1

    mutable = [list(values) for values in entries]
    mutable[row][column] = replacement
    return tuple(tuple(values) for values in mutable)


def _transpose(entries: tuple[tuple[int, ...], ...]) -> tuple[tuple[int, ...], ...]:
    """Return the exact transpose, swapping rows and columns."""
    return tuple(
        tuple(entries[row][column] for row in range(len(entries)))
        for column in range(len(entries[0]))
    )


def _serialize(entries: tuple[tuple[int, ...], ...]) -> str:
    """Serialize a matrix in the bounded matrix-literal grammar."""
    return "; ".join(
        ", ".join(str(value) for value in row)
        for row in entries
    )


def _prompt(entries: tuple[tuple[int, ...], ...]) -> str:
    rows = len(entries)
    columns = len(entries[0])
    row_labels = " ".join(
        f"Row {index}: {', '.join(str(value) for value in values)}."
        for index, values in enumerate(entries, start=1)
    )
    return (
        f"A matrix has {rows} rows and {columns} columns. "
        f"{row_labels} "
        "What is its transpose? Write the transpose with a comma between "
        "columns, a semicolon between rows, and no brackets."
    )


def generate_matrix_transpose(seed: str) -> MatrixTransposeQuestion:
    """Generate one deterministic matrix-transpose question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
    """
    seed = _validate_seed(seed)

    rows, columns = _draw_shape(seed)
    entries = _ensure_nonsymmetric(
        seed, _draw_entries(seed, rows, columns)
    )
    expected_transpose = _transpose(entries)

    return MatrixTransposeQuestion(
        entries=entries,
        expected_transpose=expected_transpose,
        answer_literal=_serialize(expected_transpose),
        prompt=_prompt(entries),
    )


__all__ = [
    "MAX_DIMENSION",
    "MAX_ENTRY",
    "MAX_SEED_CHARS",
    "MIN_DIMENSION",
    "MIN_ENTRY",
    "SHAPES",
    "MatrixTransposeQuestion",
    "generate_matrix_transpose",
]
