"""TDD tests for bounded exact one-variable rational polynomial expression equivalence.

Contract (F3a):
- no sympify/parse_expr of text; built from a strict allowlisted grammar;
- one variable only: ``x``; all inputs bounded;
- exclusions from the ORIGINAL denominators are preserved — a pair is equivalent
  only when both agree as rational functions AND exclude exactly the same points;
- wrong vs unsupported are distinct outcomes and never conflated;
- ``compare_expressions`` never raises.
"""
import pytest

from mathmentor.symbolic import (
    EQUIVALENT,
    WRONG,
    UNSUPPORTED,
    ExpressionError,
    compare_expressions,
    parse_expression,
)


def _compare(expected, answer):
    return compare_expressions(expected, answer)


# --- equivalent pairs ─────────────────────────────────────────────────────────
def test_identity_polynomial():
    r = _compare("x", "x")
    assert r.status == EQUIVALENT and r.correct is True


def test_polynomial_rearrangement():
    r = _compare("x^2 + 2*x + 1", "(x + 1)^2")
    assert r.status == EQUIVALENT


def test_polynomial_factorization():
    r = _compare("x^3 - x", "x*(x + 1)*(x - 1)")
    assert r.status == EQUIVALENT


def test_rational_function_regrouping():
    r = _compare("(x + 1)/(x - 1)", "1 + 2/(x - 1)")
    assert r.status == EQUIVALENT


def test_fraction_sum_equivalence():
    r = _compare("2/(x-1) + 1/(x-1)", "3/(x-1)")
    assert r.status == EQUIVALENT


def test_numerator_denominator_redistribution():
    r = _compare("x - 1/x", "(x^2 - 1)/x")
    assert r.status == EQUIVALENT


def test_equivalent_both_sides_identical():
    assert _compare("1/(x^3 - 2)", "1/(x^3 - 2)").status == EQUIVALENT


# --- exclusion preservation (flagship contract) ──────────────────────────────
def test_cancellable_factor_is_not_equivalent():
    # x^2 - 1 over x - 1 is the same function as x + 1, but the original form
    # excludes x = 1 — that exclusion must be preserved.
    r = _compare("(x^2 - 1)/(x - 1)", "x + 1")
    assert r.status == WRONG
    assert r.correct is False
    assert r.expected_exclusions == ("1",)
    assert r.answer_exclusions == ()


def test_self_division_is_not_equivalent_to_one():
    r = _compare("x/x", "1")
    assert r.status == WRONG
    assert r.expected_exclusions == ("0",)


def test_identical_divisions_are_equivalent():
    r = _compare("(x + 1)/(x + 1)", "(x + 1)/(x + 1)")
    assert r.status == EQUIVALENT


def test_zero_numerator_over_excluded_denominator_not_equivalent_to_zero():
    r = _compare("0/(x - 1)", "0")
    assert r.status == WRONG
    assert r.expected_exclusions == ("1",)


def test_nested_denominator_exclusion_preserved():
    # 1/(1 - 1/x) is x/(x - 1) as a function but excludes 0 and 1 as written.
    r = _compare("x/(x - 1)", "1/(1 - 1/x)")
    assert r.status == WRONG
    assert set(r.answer_exclusions) == {"0", "1"}


def test_cancellable_nested_denominator_exclusion_preserved():
    r = _compare("x/(x/(x - 1))", "x - 1")
    assert r.status == WRONG
    assert set(r.expected_exclusions) == {"0", "1"}


def test_same_function_same_exclusions_different_text_equivalent():
    r = _compare("1/x + 1/x", "2/x")
    assert r.status == EQUIVALENT
    assert r.expected_exclusions == ("0",)


# --- function differences (wrong) ─────────────────────────────────────────────
def test_different_functions_are_wrong():
    r = _compare("x^2 + 1", "x^2")
    assert r.status == WRONG
    assert r.correct is False
    assert "different rational functions" in r.message


def test_sign_difference_is_wrong():
    r = _compare("1/(x - 2)", "1/(2 - x)")
    assert r.status == WRONG


def test_reversed_rational_functions_are_wrong():
    r = _compare("x/(x - 2)", "2/(2 - x)")
    assert r.status == WRONG


def test_unrelated_polynomials_wrong():
    r = _compare("x + 1", "x + 2")
    assert r.status == WRONG


# --- degenerate input is unsupported, never wrong ────────────────────────────
def test_literal_zero_denominator_is_unsupported():
    r = _compare("x/0", "x/0")
    assert r.status == UNSUPPORTED
    assert r.correct is False


def test_structural_zero_denominator_is_unsupported():
    r = _compare("1/(x - x)", "1")
    assert r.status == UNSUPPORTED


def test_nested_zero_denominator_is_unsupported():
    r = _compare("1/(1/(x - x))", "1")
    assert r.status == UNSUPPORTED


def test_unsupported_either_side_is_unsupported():
    assert _compare("x/0", "x").status == UNSUPPORTED
    assert _compare("x", "x/0").status == UNSUPPORTED


# --- bounds ──────────────────────────────────────────────────────────────────
def test_overlong_input_is_unsupported():
    r = _compare("x" * 300, "x")
    assert r.status == UNSUPPORTED
    assert "too long" in r.message


def test_exponent_too_large_is_unsupported():
    r = _compare("x^21", "x^21")
    assert r.status == UNSUPPORTED
    assert "exponent" in r.message


def test_degree_too_large_is_unsupported():
    r = _compare("x^20*x^20", "1")
    assert r.status == UNSUPPORTED
    assert "degree" in r.message


def test_too_many_nodes_is_unsupported():
    r = _compare("x+" * 40 + "x", "x")  # 41 terms -> 81 AST nodes (> 64)
    assert r.status == UNSUPPORTED
    assert "complex" in r.message


def test_integer_literal_too_large_is_unsupported():
    r = _compare("10000000000000", "1")
    assert r.status == UNSUPPORTED
    assert "integer" in r.message


def test_decimal_literal_too_large_is_unsupported():
    r = _compare("0." + "1" * 13, "1")
    assert r.status == UNSUPPORTED
    assert "decimal" in r.message


def test_decimal_exponent_is_unsupported():
    r = _compare("x^1.5", "x")
    assert r.status == UNSUPPORTED


def test_negative_exponent_is_unsupported():
    r = _compare("x^-1", "1/x")
    assert r.status == UNSUPPORTED


def test_chained_exponent_is_unsupported():
    r = _compare("x^2^3", "x")
    assert r.status == UNSUPPORTED


# --- grammar strictness (no sympify, one variable, no implicit multiplication)
def test_unknown_symbol_is_unsupported():
    assert _compare("y", "x").status == UNSUPPORTED


def test_function_call_is_unsupported():
    assert _compare("sin(x)", "x").status == UNSUPPORTED


def test_unsupported_operators_are_unsupported():
    assert _compare("x**2", "x^2").status == UNSUPPORTED
    assert _compare("x.5", "x").status == UNSUPPORTED
    assert _compare("1.5.2", "1").status == UNSUPPORTED


def test_implicit_multiplication_is_unsupported():
    assert _compare("2x", "x").status == UNSUPPORTED
    assert _compare("(x+1)(x+2)", "x^2").status == UNSUPPORTED


def test_unmatched_parens_are_unsupported():
    assert _compare("(x+1", "x").status == UNSUPPORTED
    assert _compare("x+1)", "x").status == UNSUPPORTED


def test_trailing_input_is_unsupported():
    assert _compare("x x", "x").status == UNSUPPORTED
    assert _compare("x + 1 2", "x").status == UNSUPPORTED


def test_empty_input_is_unsupported():
    assert _compare("", "x").status == UNSUPPORTED
    assert _compare("   ", "x").status == UNSUPPORTED


def test_non_string_input_is_unsupported():
    assert _compare(None, "x").status == UNSUPPORTED
    assert _compare("x", 123).status == UNSUPPORTED


# --- whitespace and numeric literals ─────────────────────────────────────────
def test_whitespace_is_ignored():
    r = _compare("  x^2 + 2*x + 1  ", "(x + 1)^2")
    assert r.status == EQUIVALENT


def test_decimal_literals_are_exact():
    r = _compare("0.1 + 0.2", "0.3")
    assert r.status == EQUIVALENT


def test_negative_unary_expressions():
    r = _compare("-x^2", "-(x^2)")
    assert r.status == EQUIVALENT


def test_unary_minus_binds_looser_than_exponent():
    r = _compare("-x^2", "(-x)^2")
    assert r.status == WRONG


def test_subtraction_associates_left():
    r = _compare("x - x", "0")
    assert r.status == EQUIVALENT


# --- symmetry and never-raising ──────────────────────────────────────────────
def test_compare_is_symmetric_and_never_raises():
    a = _compare("x", "2*x")
    b = _compare("2*x", "x")
    assert a.status == b.status == WRONG
    assert a.correct == b.correct == False


def test_unsupported_is_not_conflated_with_wrong():
    # the same shape, one valid vs one invalid
    assert _compare("x", "garbage").status == UNSUPPORTED
    assert _compare("garbage", "garbage").status == UNSUPPORTED
    assert _compare("x", "1").status == WRONG


def test_parse_expression_is_strict_and_never_returns_partial():
    with pytest.raises(ExpressionError):
        parse_expression("(x+1")
    with pytest.raises(ExpressionError):
        parse_expression("")
    with pytest.raises(ExpressionError):
        parse_expression("x+")


def test_parse_expression_accepts_valid_input():
    assert parse_expression("(x + 1)/(x - 1)") is not None
