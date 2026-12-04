"""Bounded exact parser for matrix-answer literals (CBSE12-MAT-02A).

The accepted grammar is deliberately small::

    matrix  := row (";" row)*
    row     := scalar ("," scalar)*
    scalar  := "-"? digit{1,8}
             | "-"? digit{1,8} "." digit{1,8}
             | "-"? digit{1,8} "/" digit{1,8}

Commas separate columns and semicolons separate rows. Only ASCII spaces and
tabs may surround tokens; a sign, decimal point or slash may not be separated
from its digits. There are 1..3 non-empty rows and 1..3 non-empty columns,
every row has the same width, and a matrix holds at most 9 cells. Fractions
have a strictly positive denominator. Decimals are converted exactly through
integer arithmetic, so no binary floating point is involved.

Input is capped at 256 characters before parsing, each scalar digit run is
capped at 8 digits, and only a fixed allowlist of characters is accepted.
The parser never evaluates text, never imports the grader or a symbolic
engine, and reports only fixed sanitised error messages that do not echo the
offending input.
"""
from __future__ import annotations

import re
from fractions import Fraction

MAX_RAW_CHARS = 256
MAX_ROWS = 3
MAX_COLUMNS = 3
MAX_CELLS = 9
MAX_DIGIT_RUN = 8

_ERROR_NOT_STRING = "matrix literal must be a string"
_ERROR_TOO_LONG = "matrix literal is too long"
_ERROR_EMPTY = "matrix literal must not be empty"
_ERROR_CHARACTERS = "matrix literal contains unsupported characters"
_ERROR_ROWS = "matrix literal must have 1 to 3 rows"
_ERROR_COLUMNS = "matrix literal must have 1 to 3 columns"
_ERROR_EMPTY_CELL = "matrix literal contains an empty row or cell"
_ERROR_RAGGED = "matrix literal rows must have the same number of columns"
_ERROR_CELLS = "matrix literal must have at most 9 cells"
_ERROR_ENTRY = "matrix literal contains an invalid entry"

# Fixed character allowlist: no control characters other than tab, no
# Unicode digits/signs/separators, no operators, brackets or letters.
_ALLOWED_CHARACTERS = frozenset("0123456789-/,.; \t")

_DIGITS = rf"[0-9]{{1,{MAX_DIGIT_RUN}}}"
_SCALAR_PATTERN = re.compile(
    rf"-?(?:{_DIGITS}/{_DIGITS}|{_DIGITS}(?:\.{_DIGITS})?)"
)


def _parse_scalar(token: str) -> Fraction:
    """Convert one already stripped token to an exact rational."""
    if _SCALAR_PATTERN.fullmatch(token) is None:
        raise ValueError(_ERROR_ENTRY)

    negative = token.startswith("-")
    body = token[1:] if negative else token
    sign = -1 if negative else 1

    if "/" in body:
        numerator_text, denominator_text = body.split("/", 1)
        denominator = int(denominator_text)
        if denominator == 0:
            raise ValueError(_ERROR_ENTRY)
        return Fraction(sign * int(numerator_text), denominator)

    if "." in body:
        whole_text, fractional_text = body.split(".", 1)
        scale = 10 ** len(fractional_text)
        numerator = int(whole_text) * scale + int(fractional_text)
        return Fraction(sign * numerator, scale)

    return Fraction(sign * int(body))


def parse_matrix_literal(raw: str) -> tuple[tuple[Fraction, ...], ...]:
    """Parse a bounded matrix literal into exact rational cells.

    Args:
        raw: A string such as ``"1, -2; 3/4, 0.5"``. Commas separate
            columns, semicolons separate rows, and ASCII spaces/tabs may
            surround tokens.

    Returns:
        A tuple of equally long row tuples holding exact ``Fraction`` values.

    Raises:
        ValueError: If ``raw`` is not a string, is empty or overlong, has
            unsupported characters, violates the row/column shape bounds,
            or contains a scalar outside the bounded exact grammar. Error
            messages are fixed descriptions and never echo the input.
    """
    if isinstance(raw, bool) or not isinstance(raw, str):
        raise ValueError(_ERROR_NOT_STRING)
    # Cap the input before any splitting, scanning or conversion.
    if len(raw) > MAX_RAW_CHARS:
        raise ValueError(_ERROR_TOO_LONG)
    if not raw:
        raise ValueError(_ERROR_EMPTY)
    if any(character not in _ALLOWED_CHARACTERS for character in raw):
        raise ValueError(_ERROR_CHARACTERS)

    row_texts = raw.split(";")
    if len(row_texts) > MAX_ROWS:
        raise ValueError(_ERROR_ROWS)

    cell_text_matrix: list[tuple[str, ...]] = []
    for row_text in row_texts:
        cell_texts = row_text.split(",")
        if len(cell_texts) > MAX_COLUMNS:
            raise ValueError(_ERROR_COLUMNS)
        stripped = tuple(cell_text.strip(" \t") for cell_text in cell_texts)
        if any(not cell_text for cell_text in stripped):
            raise ValueError(_ERROR_EMPTY_CELL)
        cell_text_matrix.append(stripped)

    widths = {len(row) for row in cell_text_matrix}
    if len(widths) != 1:
        raise ValueError(_ERROR_RAGGED)
    rows = len(cell_text_matrix)
    columns = widths.pop()
    if rows * columns > MAX_CELLS:
        raise ValueError(_ERROR_CELLS)

    return tuple(
        tuple(_parse_scalar(cell_text) for cell_text in row)
        for row in cell_text_matrix
    )


__all__ = [
    "MAX_CELLS",
    "MAX_COLUMNS",
    "MAX_DIGIT_RUN",
    "MAX_RAW_CHARS",
    "MAX_ROWS",
    "parse_matrix_literal",
]
