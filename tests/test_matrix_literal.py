"""Tests for the bounded exact matrix-answer parser (CBSE12-MAT-02A).

``parse_matrix_literal`` turns a small ASCII matrix literal into exact
``Fraction`` cells. Commas separate columns, semicolons separate rows, and
only ASCII spaces/tabs may surround tokens. The parser is deliberately
independent of the grader and of any dynamic or symbolic evaluation.
"""
import ast
import builtins
import inspect
from fractions import Fraction

import pytest

import mathmentor.matrix_literal as matrix_literal
from mathmentor.matrix_literal import parse_matrix_literal


def _exc_message(raw):
    with pytest.raises(ValueError) as excinfo:
        parse_matrix_literal(raw)
    return str(excinfo.value)


def test_parses_exact_fraction_matrix():
    result = parse_matrix_literal("1, -2; 3/4, 0.5")
    assert result == (
        (Fraction(1), Fraction(-2)),
        (Fraction(3, 4), Fraction(1, 2)),
    )
    assert type(result) is tuple
    assert all(type(row) is tuple for row in result)
    assert all(type(cell) is Fraction for row in result for cell in row)


def test_parses_one_row_one_column_and_single_cell():
    assert parse_matrix_literal("1, -2, 3/4") == (
        (Fraction(1), Fraction(-2), Fraction(3, 4)),
    )
    assert parse_matrix_literal("1; -2; 3/4") == (
        (Fraction(1),),
        (Fraction(-2),),
        (Fraction(3, 4),),
    )
    assert parse_matrix_literal("0.5") == ((Fraction(1, 2),),)


def test_rectangular_shapes_preserve_rows_and_columns():
    wide = parse_matrix_literal("1, 2, 3; 4, 5, 6")
    tall = parse_matrix_literal("1, 4; 2, 5; 3, 6")
    assert wide == (
        (Fraction(1), Fraction(2), Fraction(3)),
        (Fraction(4), Fraction(5), Fraction(6)),
    )
    assert tall == (
        (Fraction(1), Fraction(4)),
        (Fraction(2), Fraction(5)),
        (Fraction(3), Fraction(6)),
    )
    # Transposing the parsed wide matrix must reproduce the tall matrix:
    # the parser must not silently swap rows and columns.
    assert tuple(zip(*wide)) == tall
    assert tuple(zip(*tall)) == wide


def test_rows_and_columns_are_not_transposed():
    result = parse_matrix_literal("1, 2; 3, 4")
    assert result[0] == (Fraction(1), Fraction(2))
    assert result[1] == (Fraction(3), Fraction(4))
    assert result[0][1] == Fraction(2)
    assert result[1][0] == Fraction(3)


def test_decimals_and_fractions_are_exact_rationals():
    result = parse_matrix_literal("0.1, -0.25; 1/3, -7/3")
    assert result == (
        (Fraction(1, 10), Fraction(-1, 4)),
        (Fraction(1, 3), Fraction(-7, 3)),
    )
    assert result[0][0] * 10 == 1
    assert result[1][0] * 3 == 1
    assert parse_matrix_literal("1.0") == ((Fraction(1),),)
    assert parse_matrix_literal("-0.5") == ((Fraction(-1, 2),),)
    assert parse_matrix_literal("7/3") == ((Fraction(7, 3),),)
    assert parse_matrix_literal("-7/3") == ((Fraction(-7, 3),),)


def test_only_ascii_spaces_and_tabs_may_surround_tokens():
    result = parse_matrix_literal(" \t1\t ,\t-2 ;\t3/4 , 0.5\t ")
    assert result == (
        (Fraction(1), Fraction(-2)),
        (Fraction(3, 4), Fraction(1, 2)),
    )
    assert parse_matrix_literal("1\t;\t2") == (
        (Fraction(1),),
        (Fraction(2),),
    )


def test_limits_are_declared_and_bounded():
    assert matrix_literal.MAX_RAW_CHARS == 256
    assert matrix_literal.MAX_ROWS == 3
    assert matrix_literal.MAX_COLUMNS == 3
    assert matrix_literal.MAX_CELLS == 9
    assert matrix_literal.MAX_DIGIT_RUN == 8


def test_three_by_three_with_nine_cells_is_accepted():
    result = parse_matrix_literal("1,2,3;4,5,6;7,8,9")
    assert len(result) == 3
    assert all(len(row) == 3 for row in result)
    assert result[2][2] == Fraction(9)


@pytest.mark.parametrize(
    "raw",
    [
        None,
        1,
        1.5,
        True,
        False,
        b"1",
        bytearray(b"1"),
        ["1"],
        ("1",),
        object(),
    ],
)
def test_non_string_and_bool_inputs_are_rejected(raw):
    _exc_message(raw)


@pytest.mark.parametrize("raw", ["", " ", "\t", " \t "])
def test_empty_or_blank_input_is_rejected(raw):
    _exc_message(raw)


def test_raw_length_is_capped_at_256_characters_up_front():
    message = _exc_message("0" * (matrix_literal.MAX_RAW_CHARS + 1))
    assert "too long" in message
    # At the cap the literal is still rejected, but by the token grammar
    # rather than the up-front length guard.
    assert "too long" not in _exc_message("0" * matrix_literal.MAX_RAW_CHARS)


@pytest.mark.parametrize(
    "raw",
    [
        "1, 2; 3",
        "1; 2, 3",
        "1, 2, 3; 4, 5; 6, 7, 8",
    ],
)
def test_ragged_rows_are_rejected(raw):
    _exc_message(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "1;",
        ";1",
        ";",
        "1,,2",
        "1, ; 2",
        "1; ;2",
        "1,2;",
        ",1",
        "1,",
        "1;2;",
    ],
)
def test_empty_rows_and_cells_are_rejected(raw):
    _exc_message(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "1,2,3,4",
        "1;2;3;4",
        "1,2;3,4;5,6;7,8",
        "1,2,3,4;5,6,7,8",
    ],
)
def test_more_than_three_rows_or_columns_are_rejected(raw):
    _exc_message(raw)


@pytest.mark.parametrize(
    "scalar",
    [
        "+1",
        "1.",
        ".5",
        "1/2/3",
        "1.2.3",
        "1e3",
        "1E3",
        "2**3",
        "1 2",
        "- 1",
        "1 / 2",
        "0x10",
        "--1",
        "-",
        "/",
        "1/",
        "/2",
        "1..2",
        "1.-2",
        "1/-2",
        "1/+2",
    ],
)
def test_scalar_grammar_is_strict(scalar):
    _exc_message(scalar)


@pytest.mark.parametrize(
    "raw",
    [
        "1/0",
        "-3/0",
        "0/00",
        "1, 2; 3/0, 4",
        "1; 1/000",
    ],
)
def test_zero_denominator_is_rejected(raw):
    _exc_message(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "123456789",
        "-123456789",
        "0.123456789",
        "123456789.1",
        "123456789/1",
        "1/123456789",
        "1/2;3/4;1234567890",
    ],
)
def test_digit_runs_longer_than_eight_are_rejected(raw):
    _exc_message(raw)


def test_eight_digit_runs_are_accepted():
    result = parse_matrix_literal("12345678, -0.12345678; 12345678/12345678, 1")
    assert result == (
        (Fraction(12345678), Fraction(-12345678, 10**8)),
        (Fraction(1), Fraction(1)),
    )
    assert parse_matrix_literal("12345678.12345678") == (
        (
            Fraction(1234567812345678, 10**8),
        ),
    )


@pytest.mark.parametrize(
    "raw",
    [
        "\uff11",  # fullwidth digit one
        "\u22121",  # Unicode minus sign
        "\u00bd",  # vulgar fraction one half
        "1\u00a02",  # no-break space
        "1\uff0c2",  # fullwidth comma
        "\U0001f600",  # emoji
        "1\u200b2",  # zero-width space
        "\u0661",  # Arabic-Indic digit one
    ],
)
def test_unicode_literals_are_rejected(raw):
    _exc_message(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "1\n",
        "1\r",
        "1\x00",
        "1\x0b2",
        "1\x7f",
        "1\u0085",
        "1\f",
        "1\u20282",
    ],
)
def test_control_characters_other_than_tab_are_rejected(raw):
    _exc_message(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "__import__('os')",
        "eval('1')",
        "exec('x=1')",
        "1; import os",
        "1 + 1",
        "Fraction(1, 2)",
        "[1, 2]",
        "1 if 2 else 3",
        "`1`",
    ],
)
def test_code_like_literals_are_rejected(raw):
    _exc_message(raw)


def test_parser_has_no_dynamic_or_symbolic_dependencies():
    tree = ast.parse(inspect.getsource(matrix_literal))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert "mathmentor.grading" not in imported
    assert not any(
        name == "sympy" or name.startswith("sympy.") for name in imported
    )
    assert "ast" not in imported
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert names.isdisjoint({"eval", "exec", "compile", "__import__", "float"})


def test_parsing_never_executes_code_or_calls_dynamic_evaluation(monkeypatch):
    calls = []

    def forbid(*args, **kwargs):
        calls.append(args)
        raise AssertionError("dynamic evaluation must not run")

    monkeypatch.setattr(builtins, "eval", forbid)
    monkeypatch.setattr(builtins, "exec", forbid)

    assert parse_matrix_literal("1, -2; 3/4, 0.5") == (
        (Fraction(1), Fraction(-2)),
        (Fraction(3, 4), Fraction(1, 2)),
    )
    for raw in (
        "__import__('os').system('echo hacked')",
        "eval('1')",
        "1; exec('x=1')",
    ):
        _exc_message(raw)
    assert calls == []


@pytest.mark.parametrize(
    "raw",
    [
        "S3NT1NEL_MARKER",
        "1, S3NT1NEL_MARKER",
        "S3NT1NEL_MARKER; 2",
        "S3NT1NEL_MARKER" * 20,
    ],
)
def test_error_reasons_are_generic_and_never_echo_the_input(raw):
    message = _exc_message(raw)
    assert message
    assert "S3NT1NEL_MARKER" not in message
    assert repr(raw) not in message
