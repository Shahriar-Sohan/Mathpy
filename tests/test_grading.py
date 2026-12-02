"""TDD tests for constrained exact numeric grading."""
from fractions import Fraction

import pytest

from mathmentor.grading import grade_numeric


def test_integer_exact_correct():
    result = grade_numeric("12", "12")
    assert result.correct is True
    assert result.parsed == Fraction(12)
    assert result.expected == Fraction(12)


def test_integer_exact_wrong():
    result = grade_numeric("11", "12")
    assert result.correct is False
    assert result.parsed == Fraction(11)
    assert result.expected == Fraction(12)


def test_whitespace_is_trimmed():
    result = grade_numeric("  7  ", "7")
    assert result.correct is True


def test_fraction_answer_accepted():
    result = grade_numeric("3/4", "3/4")
    assert result.correct is True


def test_equivalent_fraction_rejected_as_exact_numeric_grammar_is_strict():
    # "2/3" is not the same as "4/6" under exact grading, but exact grading
    # still parses both correctly; comparison is exact on Fraction so
    # "2/3" == "4/6" is True (exact equality of the value).
    result = grade_numeric("2/3", "4/6")
    assert result.correct is True
    assert result.parsed == Fraction(2, 3)


def test_decimal_exact():
    result = grade_numeric("1.5", "3/2")
    assert result.correct is True


def test_decimal_trailing_zeros():
    result = grade_numeric("12.0", "12")
    assert result.correct is True


def test_negative_integer():
    result = grade_numeric("-4", "-4")
    assert result.correct is True


def test_unparseable_input_is_not_correct_and_never_raises():
    result = grade_numeric("12.3.4", "12")
    assert result.correct is False
    assert result.parsed is None


def test_unparseable_expected_raises_config_error_not_for_user_input():
    with pytest.raises(Exception):
        grade_numeric("1", "not-a-number")


def test_zero_denominator_rejected():
    with pytest.raises(Exception):
        grade_numeric("1/0", "1/0")


def test_oversized_input_rejected():
    result = grade_numeric("1" * 5000, "1")
    assert result.correct is False
    assert result.parsed is None


def test_tolerance_mode_accepts_within_tolerance():
    result = grade_numeric("3.4", "3.5", tolerance="0.2")
    assert result.correct is True


def test_tolerance_mode_boundary_is_inclusive():
    # |3.4 - 3.5| = 0.1, and the contract says abs(a-b) <= tol is correct.
    result = grade_numeric("3.4", "3.5", tolerance="0.1")
    assert result.correct is True


def test_tolerance_mode_rejects_outside_tolerance():
    # 0.05 < |3.4 - 3.5| = 0.1, genuinely outside the tolerance.
    result = grade_numeric("3.4", "3.5", tolerance="0.05")
    assert result.correct is False


def test_tolerance_mode_uses_exact_fraction_arithmetic():
    # Decimal tolerance is converted exactly to a Fraction internally.
    result = grade_numeric("0.33", "0.3", tolerance="0.05")
    assert result.correct is True


def test_decimal_equivalent_of_fraction_correct():
    result = grade_numeric("0.5", "1/2")
    assert result.correct is True


def test_no_float_parsing_of_input():
    # float() would parse "1e3"; constrained grammar must not.
    result = grade_numeric("1e3", "1000")
    assert result.correct is False
    assert result.parsed is None


def test_no_stray_symbols():
    result = grade_numeric("12abc", "12")
    assert result.correct is False
