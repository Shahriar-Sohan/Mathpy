"""Original deterministic generation for CBSE12-MAT-01A: matrix entry lookup.

A small matrix is shown with every row explicitly labelled. The learner is
asked for the entry at a stated row and column, using the ordinary one-based
matrix convention: the first row is row 1 (top) and the first column is
column 1 (left). The answer is the exact integer stored at that position.

Every choice comes from its own labelled SHA-256 digest: the row count, the
column count, each entry, the guaranteed zero position, the guaranteed
negative position and value, the selected row and the selected column.
There is no ``random``, no float, no external data and no I/O. Every matrix
is 2-3 rows by 2-3 columns, every entry is in [-9, 9], and each generated
matrix contains at least one zero and at least one negative.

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

_HASH_DOMAIN = "mathmentor.matrix_entry.v1"
_FIELD_SEPARATOR = "\x1f"
_ENTRY_SPAN = MAX_ENTRY - MIN_ENTRY + 1


@dataclass(frozen=True)
class MatrixEntryQuestion:
    """One matrix-entry lookup question.

    ``entries`` is a tuple of equally long row tuples, each holding exact
    integers in [-9, 9]. ``row`` and ``column`` are the requested position,
    one-based and within the matrix dimensions. ``answer_literal`` is the
    exact integer at that position as a canonical decimal string (including
    a leading ``-`` for negatives and ``"0"`` for zero). ``prompt`` shows the
    matrix with labelled rows and explains the one-based convention.
    """

    entries: tuple[tuple[int, ...], ...]
    row: int
    column: int
    answer_literal: str
    prompt: str


def _sha256_int(*fields: object) -> int:
    """Hash domain-separated fields into a non-negative integer."""
    payload = _FIELD_SEPARATOR.join([_HASH_DOMAIN, *(str(field) for field in fields)])
    return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest(), "big")


def _validate_seed(seed: object) -> str:
    # Same bounded UTF-8 policy as the signed-number order generator, stated
    # locally so this module has no private dependency on that module.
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


def _rows_and_columns(seed: str) -> tuple[int, int]:
    """Draw the two dimensions from independent labelled digests."""
    dimension_span = MAX_DIMENSION - MIN_DIMENSION + 1
    rows = MIN_DIMENSION + _sha256_int("rows", seed) % dimension_span
    columns = MIN_DIMENSION + _sha256_int("columns", seed) % dimension_span
    return rows, columns


def _draw_entries(seed: str, rows: int, columns: int) -> tuple[tuple[int, ...], ...]:
    """Draw all entries, then guarantee one zero and one negative cell.

    The zero cell, negative cell and negative magnitude each use their own
    digest, so the special-placement choices do not correlate with the
    per-entry draws. The negative cell is forced away from the zero cell.
    """
    cells = [
        MIN_ENTRY + _sha256_int("entry", seed, row, column) % _ENTRY_SPAN
        for row in range(1, rows + 1)
        for column in range(1, columns + 1)
    ]
    cell_count = rows * columns

    zero_index = _sha256_int("zero_cell", seed, rows, columns) % cell_count
    negative_index = _sha256_int("negative_cell", seed, rows, columns) % (cell_count - 1)
    if negative_index >= zero_index:
        negative_index += 1
    negative_value = -(1 + _sha256_int("negative_value", seed, rows, columns) % 9)

    cells[zero_index] = 0
    cells[negative_index] = negative_value
    return tuple(
        tuple(cells[start:start + columns])
        for start in range(0, cell_count, columns)
    )


def _draw_position(seed: str, rows: int, columns: int) -> tuple[int, int]:
    """Draw one-based row and column from independent labelled digests."""
    row = 1 + _sha256_int("selected_row", seed, rows, columns) % rows
    column = 1 + _sha256_int("selected_column", seed, rows, columns) % columns
    return row, column


def _prompt(entries: tuple[tuple[int, ...], ...], row: int, column: int) -> str:
    rows = len(entries)
    columns = len(entries[0])
    row_labels = " ".join(
        f"Row {index}: [{', '.join(str(value) for value in values)}]."
        for index, values in enumerate(entries, start=1)
    )
    return (
        f"A matrix has {rows} rows and {columns} columns. "
        f"{row_labels} "
        "Rows are numbered from 1 starting at the top, and columns are "
        "numbered from 1 starting at the left. "
        f"What is the entry in row {row}, column {column}? "
        "Give the exact integer."
    )


def generate_matrix_entry(seed: str) -> MatrixEntryQuestion:
    """Generate one deterministic matrix-entry lookup question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
    """
    seed = _validate_seed(seed)

    rows, columns = _rows_and_columns(seed)
    entries = _draw_entries(seed, rows, columns)
    row, column = _draw_position(seed, rows, columns)
    answer = entries[row - 1][column - 1]

    return MatrixEntryQuestion(
        entries=entries,
        row=row,
        column=column,
        answer_literal=str(answer),
        prompt=_prompt(entries, row, column),
    )


__all__ = [
    "MAX_DIMENSION",
    "MAX_ENTRY",
    "MAX_SEED_CHARS",
    "MIN_DIMENSION",
    "MIN_ENTRY",
    "MatrixEntryQuestion",
    "generate_matrix_entry",
]
