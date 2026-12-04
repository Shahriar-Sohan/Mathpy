"""Exact grading for matrix-answer literals (CBSE12-MAT-02C).

Both the learner's matrix and the authored expected matrix are parsed by the
bounded exact parser in :mod:`mathmentor.matrix_literal`; no other grammar is
accepted. Cells are compared as exact :class:`fractions.Fraction` values in
their original row and column positions, so ``0.5`` equals ``1/2``, but a
transposed, reshaped or near-miss matrix never does.

Outcomes are explicit:

``correct``
    Both matrices parsed and every cell matches exactly.
``incorrect``
    The learner matrix parsed but has the wrong shape or a wrong entry.
``unverified``
    The learner text could not be parsed; no correctness claim is made.

Invalid authored ``expected`` text is a configuration error and raises a
sanitised :class:`ValueError`; it is never reported as a learner verdict.
Learner-facing messages are fixed strings and never echo the learner's input
or the expected answer. There is no tolerance, no symbolic evaluation, no
scoring policy and no I/O. This module is intentionally unwired from the
graph, API and checkpoints.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Optional

from .matrix_literal import parse_matrix_literal

Matrix = tuple[tuple[Fraction, ...], ...]

STATUS_CORRECT = "correct"
STATUS_INCORRECT = "incorrect"
STATUS_UNVERIFIED = "unverified"
MATRIX_STATUSES = frozenset(
    {STATUS_CORRECT, STATUS_INCORRECT, STATUS_UNVERIFIED}
)

_MESSAGE_CORRECT = "Correct. The matrix matches exactly."
_MESSAGE_WRONG_SHAPE = (
    "Not quite. The matrix has the wrong shape; check the number of rows "
    "and columns."
)
_MESSAGE_WRONG_ENTRY = (
    "Not quite. The dimensions are correct, but one or more entries do not "
    "match; check each entry."
)
_MESSAGE_UNVERIFIED = (
    "Unverified. I could not read that matrix. Write it with a comma "
    "between columns and a semicolon between rows."
)
_ERROR_INVALID_EXPECTED = "expected matrix answer is not a valid matrix literal"


@dataclass(frozen=True)
class MatrixGradingResult:
    """Structured, deterministic grading output for one matrix answer.

    ``parsed`` is the learner's exact matrix when it parsed, and ``None``
    exactly when ``status`` is ``"unverified"``. ``expected`` is the parsed
    exact authored answer, retained for internal checks and diagnostics.
    ``message`` is learner-facing and never contains either literal.
    """

    correct: bool
    status: str
    parsed: Optional[Matrix]
    expected: Matrix
    message: str


def _shape(matrix: Matrix) -> tuple[int, int]:
    """Return ``(rows, columns)`` for a parser-produced rectangular matrix."""
    return len(matrix), len(matrix[0])


def grade_matrix(raw: str, expected: str) -> MatrixGradingResult:
    """Grade a learner matrix literal against an authored expected literal.

    Both arguments use the bounded exact grammar documented in
    :func:`mathmentor.matrix_literal.parse_matrix_literal`: commas separate
    columns, semicolons separate rows, and the matrix is at most 3 by 3.

    Args:
        raw: The learner's answer text.
        expected: The authored expected answer. It must be a valid matrix
            literal; invalid authored text is a configuration error.

    Returns:
        A frozen :class:`MatrixGradingResult`. Malformed learner text yields
        ``status == "unverified"`` with ``parsed is None``, while a parsed
        but non-matching matrix yields ``status == "incorrect"``. Only an
        exact cell-by-cell match in the same orientation is ``"correct"``.

    Raises:
        ValueError: If ``expected`` is not a valid matrix literal. The
            message is fixed and sanitised; it never echoes the value.
    """
    try:
        expected_matrix = parse_matrix_literal(expected)
    except ValueError:
        # Authored-answer failure is a configuration problem, never a learner
        # verdict. Suppress the parser detail so nothing can echo the value.
        raise ValueError(_ERROR_INVALID_EXPECTED) from None

    try:
        parsed_matrix = parse_matrix_literal(raw)
    except ValueError:
        return MatrixGradingResult(
            correct=False,
            status=STATUS_UNVERIFIED,
            parsed=None,
            expected=expected_matrix,
            message=_MESSAGE_UNVERIFIED,
        )

    if _shape(parsed_matrix) != _shape(expected_matrix):
        return MatrixGradingResult(
            correct=False,
            status=STATUS_INCORRECT,
            parsed=parsed_matrix,
            expected=expected_matrix,
            message=_MESSAGE_WRONG_SHAPE,
        )

    if parsed_matrix != expected_matrix:
        return MatrixGradingResult(
            correct=False,
            status=STATUS_INCORRECT,
            parsed=parsed_matrix,
            expected=expected_matrix,
            message=_MESSAGE_WRONG_ENTRY,
        )

    return MatrixGradingResult(
        correct=True,
        status=STATUS_CORRECT,
        parsed=parsed_matrix,
        expected=expected_matrix,
        message=_MESSAGE_CORRECT,
    )


__all__ = [
    "MATRIX_STATUSES",
    "Matrix",
    "MatrixGradingResult",
    "STATUS_CORRECT",
    "STATUS_INCORRECT",
    "STATUS_UNVERIFIED",
    "grade_matrix",
]
