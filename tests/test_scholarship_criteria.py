"""TDD tests for the pure scholarship minimum-percentage criterion (AWARD01).

Contract under test:
* one generic *exact minimum percentage* criterion for a single marks-based
  measure: measured ``earned`` marks out of ``possible`` marks compared with a
  ``threshold`` percentage;
* all arithmetic is exact ``Fraction``; floats and bools are rejected, and an
  invalid range (non-positive possible marks, earned outside ``0..possible``,
  threshold outside ``0..100``) is rejected rather than coerced or clamped;
* the result is a comparison for **one** criterion only — never overall
  readiness, eligibility or award probability;
* a ``source_backed_award_requirement`` must carry a caller-supplied source
  reference and version and the result never claims external verification;
  a ``personal_goal`` carries no source and rejects one;
* missing evidence yields ``not_assessed`` — never zero and never ``failed``;
* synthetic fixtures only; no learner data.
"""
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest

from mathmentor.scholarship_criteria import (
    ASSESSED,
    KINDS,
    NOT_ASSESSED,
    MinimumPercentageCriterion,
    ScholarshipCriteriaError,
    SourceReference,
    evaluate_minimum_percentage,
)


# --- fixtures / helpers -----------------------------------------------------

SOURCE = SourceReference(
    reference="Synthetic Award Handbook (test fixture)",
    version="2026.1-fixture",
)


def _award(threshold="50"):
    return MinimumPercentageCriterion.award_requirement(
        criterion_id="min-marks",
        threshold_percentage=threshold,
        source_reference=SOURCE.reference,
        source_version=SOURCE.version,
    )


def _goal(threshold="80"):
    return MinimumPercentageCriterion.personal_goal(
        criterion_id="min-marks",
        threshold_percentage=threshold,
    )


# --- equality at the exact threshold ----------------------------------------

def test_exactly_at_threshold_is_met():
    result = evaluate_minimum_percentage(_goal("90"), earned_marks="90", possible_marks="100")
    assert result.outcome == ASSESSED
    assert result.meets_threshold is True
    assert result.achieved_percentage == Fraction(90)
    assert result.threshold_percentage == Fraction(90)


def test_equality_at_a_fractional_percentage_is_met_exactly():
    # 2/3 of the marks is exactly 200/3 percent; no rounding anywhere.
    result = evaluate_minimum_percentage(
        _goal("200/3"), earned_marks="2", possible_marks="3"
    )
    assert result.achieved_percentage == Fraction(200, 3)
    assert result.meets_threshold is True


def test_fractional_marks_stay_exact():
    result = evaluate_minimum_percentage(
        _goal("50"), earned_marks="1/3", possible_marks="2/3"
    )
    assert result.achieved_percentage == Fraction(50)
    assert result.meets_threshold is True
    assert isinstance(result.achieved_percentage, Fraction)


def test_exact_comparison_rejects_float_rounding_traps():
    # 66.666...% is below 66.67% but above 66.66%.
    below = evaluate_minimum_percentage(
        _goal("66.67"), earned_marks="2", possible_marks="3"
    )
    above = evaluate_minimum_percentage(
        _goal("66.66"), earned_marks="2", possible_marks="3"
    )
    assert below.meets_threshold is False
    assert above.meets_threshold is True
    assert below.achieved_percentage == above.achieved_percentage


# --- below threshold --------------------------------------------------------

def test_below_threshold_is_assessed_and_not_met():
    result = evaluate_minimum_percentage(
        _award("50"), earned_marks="49", possible_marks="100"
    )
    assert result.outcome == ASSESSED
    assert result.meets_threshold is False
    assert result.achieved_percentage == Fraction(49)


def test_one_mark_below_a_hundred_percent_is_not_met():
    result = evaluate_minimum_percentage(
        _goal("100"), earned_marks="99", possible_marks="100"
    )
    assert result.outcome == ASSESSED
    assert result.meets_threshold is False


def test_zero_percent_threshold_is_met_by_zero_marks():
    result = evaluate_minimum_percentage(
        _goal("0"), earned_marks="0", possible_marks="100"
    )
    assert result.achieved_percentage == Fraction(0)
    assert result.meets_threshold is True


# --- missing evidence -------------------------------------------------------

@pytest.mark.parametrize(
    "earned, possible",
    [(None, "100"), ("80", None), (None, None)],
)
def test_missing_evidence_is_not_assessed_never_zero_or_failed(earned, possible):
    result = evaluate_minimum_percentage(
        _award("50"), earned_marks=earned, possible_marks=possible
    )
    assert result.outcome == NOT_ASSESSED
    assert result.meets_threshold is None
    assert result.achieved_percentage is None
    assert result.earned_marks is None
    assert result.possible_marks is None
    # never zero, never a failure verdict
    assert result.outcome != "failed"
    assert result.achieved_percentage != Fraction(0)


def test_missing_evidence_still_reports_the_supplied_threshold():
    result = evaluate_minimum_percentage(_goal("70"), earned_marks=None, possible_marks=None)
    assert result.outcome == NOT_ASSESSED
    assert result.threshold_percentage == Fraction(70)


# --- invalid totals ---------------------------------------------------------

@pytest.mark.parametrize(
    "earned, possible",
    [
        ("10", "0"),          # possible must be positive
        ("10", "-5"),
        ("-1", "100"),        # earned must be non-negative
        ("101", "100"),       # earned may not exceed possible
        (80.0, "100"),        # floats are not exact
        ("80", 100.0),
        (True, "100"),        # bools are not exact numbers
        ("80", False),
        ("abc", "100"),       # malformed literals
        ("80", "1/0"),
        ("80", ""),
    ],
)
def test_invalid_totals_are_rejected(earned, possible):
    with pytest.raises(ScholarshipCriteriaError):
        evaluate_minimum_percentage(_goal(), earned_marks=earned, possible_marks=possible)


@pytest.mark.parametrize("threshold", ["-1", "101", "abc", 50.0, True, None])
def test_threshold_outside_percentage_range_is_rejected(threshold):
    with pytest.raises(ScholarshipCriteriaError):
        MinimumPercentageCriterion.personal_goal(
            criterion_id="min-marks", threshold_percentage=threshold
        )


def test_hundred_percent_threshold_is_valid_at_the_boundary():
    criterion = _goal("100")
    assert criterion.threshold_percentage == Fraction(100)
    result = evaluate_minimum_percentage(
        criterion, earned_marks="100", possible_marks="100"
    )
    assert result.meets_threshold is True


# --- provenance -------------------------------------------------------------

def test_source_backed_requirement_requires_a_source():
    with pytest.raises(ScholarshipCriteriaError):
        MinimumPercentageCriterion.award_requirement(
            criterion_id="min-marks",
            threshold_percentage="50",
            source_reference=None,
            source_version=None,
        )


@pytest.mark.parametrize(
    "reference, version",
    [
        (None, "v1"),
        ("Handbook", None),
        ("   ", "v1"),
        ("Handbook", "   "),
        ("", ""),
    ],
)
def test_source_backed_requirement_requires_reference_and_version(reference, version):
    with pytest.raises(ScholarshipCriteriaError):
        MinimumPercentageCriterion.award_requirement(
            criterion_id="min-marks",
            threshold_percentage="50",
            source_reference=reference,
            source_version=version,
        )


def test_award_requirement_reports_supplied_source_without_verifying_it():
    result = evaluate_minimum_percentage(_award("50"), earned_marks="80", possible_marks="100")
    assert result.kind == "source_backed_award_requirement"
    assert result.source == SOURCE
    assert result.externally_verified is False


def test_personal_goal_carries_no_source():
    result = evaluate_minimum_percentage(_goal(), earned_marks="80", possible_marks="100")
    assert result.kind == "personal_goal"
    assert result.source is None
    assert result.externally_verified is False


def test_personal_goal_rejects_a_source():
    with pytest.raises(ScholarshipCriteriaError):
        MinimumPercentageCriterion(
            criterion_id="min-marks",
            kind="personal_goal",
            threshold_percentage="50",
            source=SOURCE,
        )


def test_unknown_kind_is_rejected():
    with pytest.raises(ScholarshipCriteriaError):
        MinimumPercentageCriterion(
            criterion_id="min-marks",
            kind="mystery",
            threshold_percentage="50",
        )


def test_known_kinds_are_declared():
    assert set(KINDS) == {"source_backed_award_requirement", "personal_goal"}


# --- single-criterion shape -------------------------------------------------

def test_result_reports_only_one_criterion_comparison():
    result = evaluate_minimum_percentage(_goal("75"), earned_marks="80", possible_marks="100")
    assert result.criterion_id == "min-marks"
    assert result.meets_threshold is True
    for forbidden in ("overall_ready", "eligible", "award_probability", "readiness"):
        assert not hasattr(result, forbidden)


def test_result_is_frozen():
    result = evaluate_minimum_percentage(_goal(), earned_marks="80", possible_marks="100")
    with pytest.raises(FrozenInstanceError):
        result.meets_threshold = False  # type: ignore[misc]


def test_evaluation_is_deterministic():
    criterion = _award("60")
    first = evaluate_minimum_percentage(criterion, earned_marks="3/5", possible_marks="1")
    second = evaluate_minimum_percentage(criterion, earned_marks="3/5", possible_marks="1")
    assert first == second
