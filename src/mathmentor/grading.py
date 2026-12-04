"""Constrained exact grading.

Deterministic, exact-arithmetic grading. Three graders share one
``grade_answer_spec`` dispatch: strict numeric grading for "integer"/"fraction"
answer kinds (never ``eval``/``float``/``__import__``), bounded one-variable
rational polynomial grading for the "expression" answer kind (backed by
``symbolic``), and bounded exact matrix grading for the "matrix" answer kind
(backed by ``matrix_grading``).

Rules:
* Input is parsed with a strict grammar — never ``eval``, never ``float``,
  never ``__import__``, never ``os.system``.
* The numeric grammar is: ``[-]digits``, ``[-]digits.digits``, or
  ``[-]digits/digits``. Expressions and matrices use their own bounded
  grammars (``symbolic`` and ``matrix_literal`` respectively).
* Answers are compared exactly. Numeric values use ``Fraction`` (with an
  optional exact ``tolerance``: ``abs(a-b) <= tol``); expressions compare
  algebraically; matrix cells compare as exact ``Fraction`` values in their
  original row and column positions.
* Numeric inputs over 64 chars are rejected before parsing; the expression
  and matrix grammars enforce their own bounds.
* This module never raises for user input — an unparseable answer is a
  structured result (``GradingResult``, ``ExpressionResult`` or
  ``MatrixGradingResult``). Expected-value misconfiguration (an invalid
  expected literal in a graph) raises ``ValueError`` at grading time
  instead of degrading into a learner verdict.
"""
from __future__ import annotations

import re
from fractions import Fraction
from typing import Optional, Union

from .contracts import EXPANDED_INTENT, AnswerSpec, ExpressionResult, GradingResult
from .matrix_grading import MatrixGradingResult, grade_matrix
from .symbolic import compare_expressions, compare_expanded_expressions

_MAX_INPUT_CHARS = 64

_GRAMMAR = re.compile(
    r"^[-]?(?:[0-9]+|[0-9]+\.[0-9]+|[0-9]+/[0-9]+)$",
    re.IGNORECASE,
)


def parse_numeric(value: object, *, what: str = "value") -> Fraction:
    """Parse a strict numeric literal into an exact ``Fraction``.

    Returns the parsed ``Fraction`` or raises ``ValueError``.
    """
    if not isinstance(value, str):
        # allow ints/Fractions (config-time), but reject complex values
        if isinstance(value, (int, Fraction)):
            return Fraction(value)
        raise ValueError(f"{what} must be a string or number, got {type(value).__name__}")
    text = value.strip()
    if not text or len(text) > _MAX_INPUT_CHARS:
        raise ValueError(f"{what} must be a non-empty string of at most {_MAX_INPUT_CHARS} chars")
    if not _GRAMMAR.fullmatch(text):
        raise ValueError(f"{what} '{value}' is not a strict numeric literal")
    try:
        if "/" in text:
            numerator, denominator = text.split("/")
            d = int(denominator)
            if d == 0:
                raise ValueError("denominator must not be zero")
            return Fraction(int(numerator), d)
        if "." in text:
            return Fraction(text)
        return Fraction(int(text))
    except (ValueError, ZeroDivisionError, TypeError) as exc:
        raise ValueError(f"{what} '{value}' could not be parsed as an exact fraction") from exc


def grade_numeric(
    raw: str,
    expected: str,
    tolerance: Optional[str] = None,
) -> GradingResult:
    """Grade one answer against an exact expected literal.

    Defined to never raise for the *learner* input. A malformed expected
    literal or tolerance is a programming error and raises ``ValueError``.
    """
    expected_f = parse_numeric(expected, what="expected")
    tol_f = parse_numeric(tolerance, what="tolerance") if tolerance is not None else None
    if tol_f is not None and tol_f < 0:
        raise ValueError("tolerance must be non-negative")

    try:
        parsed = parse_numeric(raw, what="raw")
    except ValueError:
        return GradingResult(
            correct=False,
            parsed=None,
            expected=expected_f,
            message="Unrecognised answer format.",
        )

    if tol_f is None:
        correct = parsed == expected_f
    else:
        correct = abs(parsed - expected_f) <= tol_f

    message = "Correct." if correct else "Not quite — check your working."
    return GradingResult(correct=correct, parsed=parsed, expected=expected_f, message=message)


def grade_expression(
    expected: str,
    raw: str,
    intent: Optional[str] = None,
) -> ExpressionResult:
    """Grade ``raw`` against ``expected`` with the bounded exact symbolic engine.

    Never raises for learner input. A non-string or empty ``expected`` is a
    misconfiguration and raises :class:`ValueError`, mirroring
    :func:`grade_numeric`.

    ``intent`` encodes the authored answer-form contract for the expected
    value:

    * ``None`` — the generic equivalence rule (any equivalent form is fine);
    * ``"expanded"`` — the answer must be fully expanded (a sum of monomial
      terms). The expected value itself must be fully expanded; a non-expanded
      expected value is a misconfiguration and raises ``ValueError``.

    ``parsed`` holds the answer literal only when the comparison completed
    (equivalent or wrong); it is ``None`` when the answer is unparseable or
    the comparison is unsupported, so ``parsed is not None`` means "graded".
    Wrong vs unsupported stay distinct and are never conflated.
    """
    if not isinstance(expected, str) or not expected.strip():
        raise ValueError("expected expression must be a non-empty string")
    try:
        if intent == EXPANDED_INTENT:
            result = compare_expanded_expressions(expected, raw)
        elif intent is None:
            result = compare_expressions(expected, raw)
        else:
            raise ValueError(f"unsupported expression intent {intent!r}")
    except ValueError:
        raise
    except Exception:
        return ExpressionResult(
            correct=False,
            status="unsupported",
            parsed=None,
            expected=expected,
            message="Unsupported input: the comparison could not be completed honestly.",
            expected_exclusions=(),
            answer_exclusions=(),
        )
    status = result.status
    parsed = result.answer if status in ("equivalent", "wrong") else None
    return ExpressionResult(
        correct=result.correct,
        status=status,
        parsed=parsed,
        expected=result.expected,
        message=result.message,
        expected_exclusions=result.expected_exclusions,
        answer_exclusions=result.answer_exclusions,
    )


def grade_answer_spec(
    question_answer: AnswerSpec, raw: str
) -> Union[GradingResult, ExpressionResult, MatrixGradingResult]:
    """Grade ``raw`` against an authored ``AnswerSpec`` via explicit dispatch.

    Dispatch is by answer kind; nothing falls through to a different grader:

    * ``"expression"`` delegates to :func:`grade_expression` and returns an
      :class:`ExpressionResult` (generic equivalence, or the authored
      ``"expanded"`` intent).
    * ``"matrix"`` delegates to
      :func:`mathmentor.matrix_grading.grade_matrix` and returns a
      :class:`MatrixGradingResult`: cells must match exactly in their
      original row and column positions, so a transposed, reshaped or
      near-miss matrix is ``"incorrect"``. Malformed learner text is
      ``"unverified"`` and never raises; an invalid authored matrix value
      raises a sanitised ``ValueError``.
    * ``"integer"`` / ``"fraction"`` delegate to :func:`grade_numeric` and
      return a :class:`GradingResult`.

    Any other kind raises ``ValueError``. ``AnswerSpec`` itself still
    rejects an intent on any non-expression kind.
    """
    if question_answer.kind == "expression":
        return grade_expression(question_answer.value, raw, intent=question_answer.intent)
    if question_answer.kind == "matrix":
        return grade_matrix(raw, question_answer.value)
    if question_answer.kind not in ("integer", "fraction"):
        raise ValueError(f"unsupported answer kind {question_answer.kind!r}")
    return grade_numeric(raw, question_answer.value)


def format_parsed_answer(
    result: Union[GradingResult, ExpressionResult, MatrixGradingResult],
) -> Optional[str]:
    """Serialize a grading result's parsed answer for persistence.

    Returns ``None`` exactly when the result is unverified (``result.parsed
    is None``) — the same signal the public ``graded``/``verified`` flags
    derive from. Numeric and expression results keep the previous persisted
    form, ``str(result.parsed)``. A matrix result is serialized as a
    canonical matrix literal with exact ``str(Fraction)`` cells, ``, ``
    between columns and ``; `` between rows, so it parses again through
    :func:`mathmentor.matrix_literal.parse_matrix_literal`.
    """
    if isinstance(result, MatrixGradingResult):
        matrix = result.parsed
        if matrix is None:
            return None
        return "; ".join(", ".join(str(cell) for cell in row) for row in matrix)
    parsed = result.parsed
    if parsed is None:
        return None
    return str(parsed)


# Exposed for tests/callers that want the shared grammar without a result.
STRICT_NUMERIC_GRAMMAR = _GRAMMAR
STRICT_NUMERIC_MAX_CHARS = _MAX_INPUT_CHARS
