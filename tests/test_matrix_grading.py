"""Tests for CBSE12-MAT-02C: exact matrix grading with explicit outcomes.

``grade_matrix`` compares a learner matrix literal against an authored
expected matrix literal through the bounded exact parser. Values are exact
``Fraction`` cells in their original row/column positions; malformed learner
text is explicitly ``unverified``; malformed authored expected text is a
sanitised configuration error. No message may echo either literal.
"""
import ast
import builtins
import inspect
from dataclasses import FrozenInstanceError, fields, is_dataclass
from fractions import Fraction

import pytest

import mathmentor.matrix_grading as matrix_grading
from mathmentor.matrix_grading import (
    MATRIX_STATUSES,
    MatrixGradingResult,
    grade_matrix,
)

EXPECTED = "1, 2; 3, 4"
EXPECTED_MATRIX = (
    (Fraction(1), Fraction(2)),
    (Fraction(3), Fraction(4)),
)


def test_result_is_a_frozen_dataclass_with_the_contract_fields():
    result = grade_matrix(EXPECTED, EXPECTED)
    assert is_dataclass(result)
    assert isinstance(result, MatrixGradingResult)
    assert [field.name for field in fields(result)] == [
        "correct",
        "status",
        "parsed",
        "expected",
        "message",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(result, "status", "incorrect")


def test_grade_matrix_signature_is_raw_and_expected_only():
    signature = inspect.signature(grade_matrix)
    assert list(signature.parameters) == ["raw", "expected"]
    assert all(
        parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
        for parameter in signature.parameters.values()
    )
    assert signature.return_annotation in (
        "MatrixGradingResult",
        MatrixGradingResult,
    )


def test_correct_matrix_is_exact_and_status_is_correct():
    result = grade_matrix(" 1 , -2 ; 3/4 , 0.5 ", "1, -2; 3/4, 0.5")
    assert result.correct is True
    assert result.status == "correct"
    assert result.parsed == (
        (Fraction(1), Fraction(-2)),
        (Fraction(3, 4), Fraction(1, 2)),
    )
    assert result.expected == result.parsed
    assert "Correct" in result.message


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("0.5", "1/2"),
        ("1.0", "1"),
        ("3/2", "1.5"),
        ("4/6", "2/3"),
        ("-0.25", "-1/4"),
        ("0.5, 1.50; 2/4, -0.125", "1/2, 3/2; 0.5, -1/8"),
        ("-0, 2; 3, 4", "0, 2; 3, 4"),
    ],
)
def test_equivalent_exact_rationals_are_correct(raw, expected):
    result = grade_matrix(raw, expected)
    assert result.correct is True
    assert result.status == "correct"
    assert result.parsed == result.expected


def test_wrong_entry_is_incorrect_and_keeps_the_parsed_matrix():
    result = grade_matrix("1, 2; 3, 9", EXPECTED)
    assert result.correct is False
    assert result.status == "incorrect"
    assert result.parsed == (
        (Fraction(1), Fraction(2)),
        (Fraction(3), Fraction(9)),
    )
    assert result.expected == EXPECTED_MATRIX


def test_wrong_shape_is_incorrect_and_uses_a_shape_message():
    result = grade_matrix("1, 2; 3, 4; 5, 6", EXPECTED)
    assert result.correct is False
    assert result.status == "incorrect"
    assert result.parsed is not None
    assert "shape" in result.message.lower()
    assert "rows" in result.message.lower()
    assert "columns" in result.message.lower()


def test_rectangular_transpose_is_a_shape_mismatch_not_correct():
    expected = "1, 2, 3; 4, 5, 6"
    raw = "1, 4; 2, 5; 3, 6"
    result = grade_matrix(raw, expected)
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


def test_square_transpose_is_incorrect_as_wrong_entries():
    result = grade_matrix("1, 3; 2, 4", EXPECTED)
    assert result.correct is False
    assert result.status == "incorrect"
    assert result.parsed == (
        (Fraction(1), Fraction(3)),
        (Fraction(2), Fraction(4)),
    )
    assert "entr" in result.message.lower()


def test_shape_and_entry_failures_are_both_incorrect_but_distinguished():
    shape_result = grade_matrix("1, 2; 3, 4; 5, 6", EXPECTED)
    entry_result = grade_matrix("1, 2; 3, 9", EXPECTED)
    assert shape_result.correct is entry_result.correct is False
    assert shape_result.status == entry_result.status == "incorrect"
    assert shape_result.message != entry_result.message
    assert "shape" in shape_result.message.lower()
    assert "entr" in entry_result.message.lower()
    assert "shape" not in entry_result.message.lower()


@pytest.mark.parametrize(
    "raw",
    [
        None,
        7,
        1.5,
        True,
        b"1, 2",
        ["1", "2"],
        "",
        " ",
        "\t",
        "1, 2; 3",
        "1,2,3,4",
        "1;2;3;4",
        "1/0",
        "1e3",
        "1 + 1",
        "1,,2",
        "1; ;2",
        "1.2.3",
        "1" * 300,
        "S3NT1NEL_MARKER",
    ],
)
def test_malformed_learner_input_is_unverified(raw):
    result = grade_matrix(raw, EXPECTED)
    assert result.correct is False
    assert result.status == "unverified"
    assert result.parsed is None
    assert result.expected == EXPECTED_MATRIX
    assert result.message


def test_oversized_learner_input_is_unverified_without_echo():
    raw = "1," * 200 + "S3NT1NEL_MARKER"
    result = grade_matrix(raw, EXPECTED)
    assert result.correct is False
    assert result.status == "unverified"
    assert result.parsed is None
    assert "S3NT1NEL_MARKER" not in result.message
    assert raw not in result.message


@pytest.mark.parametrize(
    "raw",
    [
        "S3NT1NEL_MARKER",
        "1, S3NT1NEL_MARKER",
        "S3NT1NEL_MARKER; 2",
        "S3NT1NEL_MARKER" * 20,
    ],
)
def test_unverified_message_never_echoes_the_input(raw):
    result = grade_matrix(raw, EXPECTED)
    assert "S3NT1NEL_MARKER" not in result.message
    assert raw not in result.message
    assert result.message.strip() == result.message


@pytest.mark.parametrize(
    "expected",
    [
        None,
        7,
        True,
        b"1",
        [],
        "",
        "1, 2; 3",
        "1,2,3,4",
        "1/0",
        "1e3",
        "+1",
        "1.2.3",
        "S3NT1NEL_MARKER",
        "S3NT1NEL_MARKER" * 20,
        "1" * 300,
    ],
)
def test_invalid_expected_is_a_sanitized_configuration_error(expected):
    with pytest.raises(ValueError) as excinfo:
        grade_matrix(EXPECTED, expected)
    message = str(excinfo.value)
    assert message
    assert "S3NT1NEL_MARKER" not in message
    assert "expected" in message.lower()
    assert excinfo.value.__cause__ is None


def test_invalid_expected_wins_even_when_the_learner_input_is_invalid():
    with pytest.raises(ValueError):
        grade_matrix("not a matrix", "not a matrix either")


def test_valid_expected_with_spacing_and_rationals_is_accepted():
    result = grade_matrix("0.5, 2; 3, 4", " 1/2 , 2 ; 3 , 4 ")
    assert result.correct is True
    assert result.status == "correct"


@pytest.mark.parametrize(
    "raw, expected",
    [
        (EXPECTED, EXPECTED),
        ("1, 2; 3, 9", EXPECTED),
        ("1, 2; 3, 4; 5, 6", EXPECTED),
        ("1, 2, 3; 4, 5, 6", EXPECTED),
    ],
)
def test_verdict_messages_never_echo_either_literal(raw, expected):
    result = grade_matrix(raw, expected)
    assert raw not in result.message
    assert expected not in result.message


def test_parsed_and_expected_are_tuples_of_exact_fractions():
    result = grade_matrix("0.5, 1.50; 2/4, -0.125", "1/2, 3/2; 0.5, -1/8")
    assert result.parsed is not None
    assert result.parsed == result.expected == (
        (Fraction(1, 2), Fraction(3, 2)),
        (Fraction(1, 2), Fraction(-1, 8)),
    )
    for matrix in (result.parsed, result.expected):
        assert type(matrix) is tuple
        assert all(type(row) is tuple for row in matrix)
        assert all(
            type(cell) is Fraction
            for row in matrix
            for cell in row
        )


def test_data_transformations_preserve_exact_tuple_equality():
    result = grade_matrix("1, 2, 3; 4, 5, 6", "1, 2, 3; 4, 5, 6")
    expected = (
        (Fraction(1), Fraction(2), Fraction(3)),
        (Fraction(4), Fraction(5), Fraction(6)),
    )
    assert result.parsed is not None
    parsed = result.parsed
    assert parsed == expected
    assert result.expected == expected
    # Rebuilding the row tuples must compare exactly equal.
    assert tuple(tuple(row) for row in parsed) == expected
    # Transposing is a real data transformation of the same cells.
    assert tuple(zip(*parsed)) == (
        (Fraction(1), Fraction(4)),
        (Fraction(2), Fraction(5)),
        (Fraction(3), Fraction(6)),
    )
    # The transformed matrix is not equal to the expected matrix.
    assert tuple(zip(*parsed)) != expected


def test_no_tolerance_near_miss_is_incorrect():
    result = grade_matrix("0.50000001", "0.5")
    assert result.correct is False
    assert result.status == "incorrect"
    assert result.parsed == ((Fraction(50000001, 100000000),),)
    assert result.parsed != result.expected

    result = grade_matrix("0.33333333", "1/3")
    assert result.correct is False
    assert result.status == "incorrect"


def test_status_values_are_declared_and_internally_consistent():
    assert MATRIX_STATUSES == frozenset(
        {"correct", "incorrect", "unverified"}
    )
    cases = (
        ("1", "1", "correct"),
        ("2", "1", "incorrect"),
        ("x", "1", "unverified"),
    )
    for raw, expected, expected_status in cases:
        result = grade_matrix(raw, expected)
        assert result.status in MATRIX_STATUSES
        assert result.status == expected_status
        assert result.correct is (result.status == "correct")
        assert (result.parsed is None) is (result.status == "unverified")


def test_module_has_no_shared_grading_or_symbolic_dependencies():
    tree = ast.parse(inspect.getsource(matrix_grading))
    imported = set()
    imported_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
            imported_names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported_names.update(alias.name for alias in node.names)
    assert imported.isdisjoint(
        {
            "mathmentor.grading",
            "mathmentor.contracts",
            "mathmentor.symbolic",
            "sympy",
        }
    )
    assert not any(
        name == "sympy" or name.startswith("sympy.") for name in imported
    )
    assert imported_names <= {
        "annotations",
        "dataclass",
        "Fraction",
        "Optional",
        "parse_matrix_literal",
    }
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert names.isdisjoint({"eval", "exec", "compile", "__import__", "float"})


def test_grading_never_executes_dynamic_code(monkeypatch):
    calls = []

    def forbid(*args, **kwargs):
        calls.append(args)
        raise AssertionError("dynamic evaluation must not run")

    monkeypatch.setattr(builtins, "eval", forbid)
    monkeypatch.setattr(builtins, "exec", forbid)

    assert grade_matrix(EXPECTED, EXPECTED).correct is True
    assert grade_matrix("eval('1')", EXPECTED).status == "unverified"
    assert calls == []
