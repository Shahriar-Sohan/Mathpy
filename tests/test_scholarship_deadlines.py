"""TDD tests for sourced calendar-date comparison of scholarship deadlines.

Contract under test:
* one deadline at a time, compared as a **calendar date only** against a
  caller-supplied ``local_today`` already expressed in the award's timezone;
* the caller's ``source`` (:class:`SourceReference`) is recorded verbatim when
  a date is known; a known date without a source is rejected;
* status is exactly ``upcoming``, ``on_date`` or ``past_date``; a missing
  deadline is ``unknown`` and never substitutes today's date;
* strict ``datetime.date`` values only — ``datetime``, strings and other
  types are rejected; there is no clock, timezone lookup or time-of-day;
* synthetic fixtures only; no learner data.
"""
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timedelta

import pytest

from mathmentor.scholarship_criteria import ScholarshipCriteriaError, SourceReference
from mathmentor.scholarship_deadlines import (
    ON_DATE,
    PAST_DATE,
    UNKNOWN,
    UPCOMING,
    CalendarDeadlineComparison,
    compare_calendar_deadline,
)

SOURCE = SourceReference(
    reference="Synthetic Award Handbook (test fixture)",
    version="2026.1-fixture",
)


# --- calendar comparison ----------------------------------------------------

@pytest.mark.parametrize(
    ("deadline", "today", "expected"),
    [
        (date(2026, 12, 3), date(2026, 12, 3), ON_DATE),
        (date(2026, 12, 4), date(2026, 12, 3), UPCOMING),
        (date(2026, 12, 2), date(2026, 12, 3), PAST_DATE),
        (date(2027, 1, 1), date(2026, 12, 31), UPCOMING),
        (date(2026, 12, 31), date(2027, 1, 1), PAST_DATE),
        (date(2028, 2, 29), date(2028, 3, 1), PAST_DATE),
        (date(2028, 2, 29), date(2028, 2, 28), UPCOMING),
    ],
)
def test_status_is_calendar_comparison(deadline, today, expected):
    result = compare_calendar_deadline(deadline, local_today=today, source=SOURCE)
    assert result.status == expected


def test_result_records_inputs_verbatim():
    deadline = date(2027, 5, 17)
    today = date(2026, 12, 3)
    result = compare_calendar_deadline(deadline, local_today=today, source=SOURCE)
    assert isinstance(result, CalendarDeadlineComparison)
    assert result.deadline == deadline
    assert result.source is SOURCE
    assert result.status == UPCOMING


def test_missing_deadline_is_unknown():
    result = compare_calendar_deadline(None, local_today=date(2026, 12, 3), source=None)
    assert result.status == UNKNOWN
    assert result.deadline is None
    assert result.source is None


def test_missing_deadline_source_must_still_be_a_source_reference():
    with pytest.raises(ValueError):
        compare_calendar_deadline(
            None,
            local_today=date(2026, 12, 3),
            source="Synthetic Award Handbook (test fixture)",  # type: ignore[arg-type]
        )
    result = compare_calendar_deadline(
        None, local_today=date(2026, 12, 3), source=SOURCE
    )
    assert result.status == UNKNOWN
    assert result.deadline is None
    assert result.source is SOURCE


def test_result_is_frozen():
    result = compare_calendar_deadline(
        date(2027, 5, 17), local_today=date(2026, 12, 3), source=SOURCE
    )
    with pytest.raises(FrozenInstanceError):
        result.status = PAST_DATE  # type: ignore[misc]


# --- validation -------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_deadline",
    [
        datetime(2027, 5, 17, 9, 30),
        "2027-05-17",
        "2027-05-17T09:30:00",
        20270517,
        True,
    ],
)
def test_deadline_must_be_a_plain_date(bad_deadline):
    with pytest.raises(ValueError):
        compare_calendar_deadline(
            bad_deadline, local_today=date(2026, 12, 3), source=SOURCE
        )


@pytest.mark.parametrize(
    "bad_today",
    [
        datetime(2026, 12, 3, 0, 0),
        "2026-12-03",
        20261203,
        None,
    ],
)
def test_local_today_must_be_a_plain_date(bad_today):
    with pytest.raises(ValueError):
        compare_calendar_deadline(
            date(2027, 5, 17), local_today=bad_today, source=SOURCE
        )


def test_known_date_requires_source_reference():
    with pytest.raises(ValueError):
        compare_calendar_deadline(
            date(2027, 5, 17), local_today=date(2026, 12, 3), source=None
        )


@pytest.mark.parametrize("bad_source", [("ref", "v1"), object(), "source"])
def test_known_date_rejects_non_source_reference(bad_source):
    with pytest.raises(ValueError):
        compare_calendar_deadline(
            date(2027, 5, 17), local_today=date(2026, 12, 3), source=bad_source
        )


def test_one_day_apart_is_not_treated_as_same_instant():
    today = date(2026, 12, 3)
    assert (
        compare_calendar_deadline(
            today + timedelta(days=1), local_today=today, source=SOURCE
        ).status
        == UPCOMING
    )
    assert (
        compare_calendar_deadline(
            today - timedelta(days=1), local_today=today, source=SOURCE
        ).status
        == PAST_DATE
    )


# --- direct-constructor invariant --------------------------------------------

@pytest.mark.parametrize(
    ("deadline", "status", "source"),
    [
        (None, UPCOMING, None),
        (None, ON_DATE, SOURCE),
        (None, PAST_DATE, SOURCE),
        (date(2027, 5, 17), UNKNOWN, SOURCE),
    ],
)
def test_direct_constructor_rejects_contradictory_status(deadline, status, source):
    """A missing deadline implies status ``unknown``; a known deadline never is."""
    with pytest.raises(ScholarshipCriteriaError):
        CalendarDeadlineComparison(deadline=deadline, source=source, status=status)
