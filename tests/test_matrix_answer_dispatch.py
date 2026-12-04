"""CBSE12-MAT-02G dispatch tests: bounded matrix grading behind the answer dispatcher.

RED expectation: ``grade_answer_spec`` currently rejects ``kind="matrix"``
as an unsupported answer kind.

Contract under test:

* ``grade_answer_spec(AnswerSpec(kind="matrix", value=...), raw)``
  explicitly delegates to the isolated
  :func:`mathmentor.matrix_grading.grade_matrix` with the learner text
  first and the authored value second, and returns a
  :class:`~mathmentor.matrix_grading.MatrixGradingResult`;
* the dispatcher's return annotation is the union of ``GradingResult``,
  ``ExpressionResult`` and ``MatrixGradingResult``, and its docs describe
  the matrix branch;
* grading is exact cell-by-cell equality in the original orientation:
  equivalent rationals match, while a wrong entry, a wrong shape or a
  transpose is ``"incorrect"`` (shape and entry failures stay
  distinguishable by message);
* malformed learner text is ``"unverified"`` and never raises;
* an invalid authored matrix value raises a sanitised ``ValueError`` that
  never echoes the value;
* ``AnswerSpec`` keeps intent expression-only, and numeric, expression
  and unknown-kind dispatch behavior is unchanged.
"""
import typing
from fractions import Fraction

import pytest

import mathmentor.grading as grading
from mathmentor.contracts import AnswerSpec, ExpressionResult, GradingResult
from mathmentor.grading import grade_answer_spec
from mathmentor.matrix_grading import MatrixGradingResult, grade_matrix

EXPECTED = "1, 2; 3, 4"
EXPECTED_MATRIX = (
    (Fraction(1), Fraction(2)),
    (Fraction(3), Fraction(4)),
)


def _matrix_spec(value=EXPECTED):
    return AnswerSpec(kind="matrix", value=value)


# --- explicit delegation and result contract ---------------------------------


def test_matrix_answer_spec_returns_the_isolated_matrix_result():
    result = grade_answer_spec(_matrix_spec(), EXPECTED)
    assert type(result) is MatrixGradingResult
    assert result == grade_matrix(EXPECTED, EXPECTED)
    assert result.correct is True
    assert result.status == "correct"
    assert result.parsed == result.expected == EXPECTED_MATRIX
    assert result.message


def test_matrix_dispatch_calls_grade_matrix_with_learner_text_then_authored_value(
    monkeypatch,
):
    sentinel = MatrixGradingResult(
        correct=False,
        status="unverified",
        parsed=None,
        expected=((Fraction(1),),),
        message="sentinel result",
    )
    calls = []

    def fake_grade_matrix(raw, expected):
        calls.append((raw, expected))
        return sentinel

    monkeypatch.setattr(grading, "grade_matrix", fake_grade_matrix)
    assert grade_answer_spec(_matrix_spec(), "  learner answer  ") is sentinel
    assert calls == [("  learner answer  ", EXPECTED)]


def test_dispatch_return_annotation_is_the_three_result_union():
    return_annotation = typing.get_type_hints(grade_answer_spec)["return"]
    assert set(typing.get_args(return_annotation)) == {
        GradingResult,
        ExpressionResult,
        MatrixGradingResult,
    }


def test_dispatch_and_module_docs_document_the_matrix_contract():
    doc = grade_answer_spec.__doc__ or ""
    assert "matrix" in doc.lower()
    assert "grade_matrix" in doc
    assert "unverified" in doc.lower()
    assert "matrix" in (grading.__doc__ or "").lower()


# --- exact equality in the original orientation ------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        (EXPECTED, EXPECTED),
        (" 1 , -2 ; 3/4 , 0.5 ", "1, -2; 3/4, 0.5"),
        ("0.5, 1.50; 2/4, -0.125", "1/2, 3/2; 0.5, -1/8"),
        ("-0", "0"),
    ],
)
def test_exact_cell_equality_in_the_original_orientation_is_correct(raw, expected):
    result = grade_answer_spec(_matrix_spec(expected), raw)
    assert result.correct is True
    assert result.status == "correct"
    assert result.parsed == result.expected
    assert "Correct" in result.message


def test_dispatch_preserves_exact_fraction_cells_in_original_positions():
    result = grade_answer_spec(
        _matrix_spec("1/2, 3/2; 0.5, -1/8"), "0.5, 1.50; 2/4, -0.125"
    )
    expected = (
        (Fraction(1, 2), Fraction(3, 2)),
        (Fraction(1, 2), Fraction(-1, 8)),
    )
    assert result.parsed == result.expected == expected
    for matrix in (result.parsed, result.expected):
        assert type(matrix) is tuple
        assert all(type(row) is tuple for row in matrix)
        assert all(type(cell) is Fraction for row in matrix for cell in row)


# --- wrong entry, wrong orientation, wrong shape -----------------------------


def test_wrong_entry_is_incorrect_with_the_parsed_matrix():
    result = grade_answer_spec(_matrix_spec(), "1, 2; 3, 9")
    assert result.correct is False
    assert result.status == "incorrect"
    assert result.parsed == (
        (Fraction(1), Fraction(2)),
        (Fraction(3), Fraction(9)),
    )
    assert result.expected == EXPECTED_MATRIX
    assert "entr" in result.message.lower()


def test_square_transpose_is_incorrect_as_wrong_entries():
    result = grade_answer_spec(_matrix_spec(), "1, 3; 2, 4")
    assert result.correct is False
    assert result.status == "incorrect"
    assert result.parsed == (
        (Fraction(1), Fraction(3)),
        (Fraction(2), Fraction(4)),
    )
    assert "entr" in result.message.lower()


def test_rectangular_transpose_is_incorrect_as_wrong_shape():
    expected = "1, 2, 3; 4, 5, 6"
    result = grade_answer_spec(_matrix_spec(expected), "1, 4; 2, 5; 3, 6")
    assert result.correct is False
    assert result.status == "incorrect"
    assert result.parsed == (
        (Fraction(1), Fraction(4)),
        (Fraction(2), Fraction(5)),
        (Fraction(3), Fraction(6)),
    )
    assert result.expected == (
        (Fraction(1), Fraction(2), Fraction(3)),
        (Fraction(4), Fraction(5), Fraction(6)),
    )
    assert "shape" in result.message.lower()


def test_wrong_shape_and_wrong_entry_stay_distinct_incorrect_outcomes():
    spec = _matrix_spec()
    shape = grade_answer_spec(spec, "1, 2; 3, 4; 5, 6")
    entry = grade_answer_spec(spec, "1, 2; 3, 9")
    assert shape.correct is entry.correct is False
    assert shape.status == entry.status == "incorrect"
    assert shape.parsed is not None
    assert shape.message != entry.message
    assert "shape" in shape.message.lower()
    assert "shape" not in entry.message.lower()


# --- malformed learner input and authored-value failures ---------------------


@pytest.mark.parametrize(
    "raw",
    [
        None,
        7,
        True,
        [("1",)],
        "",
        " ",
        "1, 2; 3",
        "1,2,3,4",
        "1/0",
        "1e3",
        "1 + 1",
        "not a matrix",
        "1, S3NT1NEL_MARKER",
        "S3NT1NEL_MARKER",
        "1" * 300,
    ],
)
def test_malformed_learner_input_stays_unverified_and_never_raises(raw):
    result = grade_answer_spec(_matrix_spec(), raw)
    assert result.correct is False
    assert result.status == "unverified"
    assert result.parsed is None
    assert result.expected == EXPECTED_MATRIX
    assert "S3NT1NEL_MARKER" not in result.message


@pytest.mark.parametrize(
    "value",
    [
        "",
        " ",
        "1, 2; 3",
        "1,2,3,4",
        "1/0",
        "1e3",
        "S3NT1NEL_MARKER",
        "S3NT1NEL_MARKER" * 20,
        "1" * 300,
        None,
        7,
        True,
        [],
        [["1"]],
    ],
)
def test_invalid_authored_matrix_value_raises_a_sanitized_configuration_error(value):
    with pytest.raises(ValueError) as excinfo:
        grade_answer_spec(_matrix_spec(value), EXPECTED)
    message = str(excinfo.value)
    assert message
    assert "expected" in message.lower()
    assert "S3NT1NEL_MARKER" not in message
    assert excinfo.value.__cause__ is None


def test_invalid_authored_value_wins_even_when_learner_input_is_malformed():
    with pytest.raises(ValueError) as excinfo:
        grade_answer_spec(_matrix_spec("not a matrix"), "also not a matrix")
    assert "expected" in str(excinfo.value).lower()


@pytest.mark.parametrize(
    "raw, expected",
    [
        (EXPECTED, EXPECTED),
        ("1, 2; 3, 9", EXPECTED),
        ("1, 2; 3, 4; 5, 6", EXPECTED),
        ("1, 3; 2, 4", EXPECTED),
    ],
)
def test_verdict_messages_never_echo_either_literal(raw, expected):
    result = grade_answer_spec(_matrix_spec(expected), raw)
    assert raw not in result.message
    assert expected not in result.message


# --- unchanged AnswerSpec and dispatcher behavior ----------------------------


@pytest.mark.parametrize(
    "kind, value",
    [("integer", "1"), ("fraction", "1/2"), ("matrix", EXPECTED)],
)
def test_non_expression_answer_specs_still_reject_intent(kind, value):
    with pytest.raises(ValueError, match="intent is only defined for expression answers"):
        AnswerSpec(kind=kind, value=value, intent="expanded")


def test_numeric_and_fraction_dispatch_behavior_is_unchanged():
    integer = grade_answer_spec(AnswerSpec(kind="integer", value="12"), "12")
    assert type(integer) is GradingResult
    assert integer.correct is True
    assert integer.parsed == Fraction(12)

    fraction = grade_answer_spec(AnswerSpec(kind="fraction", value="3/4"), "0.75")
    assert type(fraction) is GradingResult
    assert fraction.correct is True
    assert fraction.parsed == Fraction(3, 4)


def test_expression_dispatch_behavior_is_unchanged():
    result = grade_answer_spec(
        AnswerSpec(kind="expression", value="x^2 + 5*x + 6"),
        "(x + 2)*(x + 3)",
    )
    assert type(result) is ExpressionResult
    assert result.correct is True
    assert result.status == "equivalent"


@pytest.mark.parametrize("kind", ["vector", "set", "matrix_entry", "count_items", ""])
def test_unknown_answer_kind_is_still_rejected(kind):
    with pytest.raises(ValueError, match="unsupported answer kind"):
        grade_answer_spec(AnswerSpec(kind=kind, value="1"), "1")
