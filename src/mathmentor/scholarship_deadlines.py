"""Pure, sourced calendar-date comparison for scholarship deadlines (AWARD02A).

Scope
-----
This module compares **one** award deadline with the caller's current date and
reports whether that date is before, on, or after the deadline. It does not
fetch an award, decide eligibility, or model application windows, times of day
or timezones.

Dates and time
--------------
``deadline`` and ``local_today`` are strict :class:`datetime.date` values.
``local_today`` must already be today's date **in the award's timezone**, as
supplied by the caller. This module never reads a clock and never consults a
timezone database; there is no time-of-day component and no exact-instant
comparison.

Provenance
----------
A known deadline requires a caller-supplied :class:`SourceReference`. The
reference is recorded verbatim; this module does not verify it. A missing
deadline yields ``unknown`` and never substitutes today's date.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .scholarship_criteria import ScholarshipCriteriaError, SourceReference

__all__ = [
    "ON_DATE",
    "PAST_DATE",
    "UNKNOWN",
    "UPCOMING",
    "CalendarDeadlineComparison",
    "compare_calendar_deadline",
]

UPCOMING = "upcoming"
ON_DATE = "on_date"
PAST_DATE = "past_date"
UNKNOWN = "unknown"

STATUSES = frozenset({UPCOMING, ON_DATE, PAST_DATE, UNKNOWN})


def _require_plain_date(value: object, what: str) -> date:
    """Accept ``date`` but reject ``datetime`` (a ``date`` subclass) and text."""
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ScholarshipCriteriaError(
            f"{what} must be a datetime.date, not {type(value).__name__}"
        )
    return value


@dataclass(frozen=True)
class CalendarDeadlineComparison:
    """One sourced calendar-date comparison; never an eligibility verdict."""

    deadline: date | None
    source: SourceReference | None
    status: str

    def __post_init__(self) -> None:
        if self.deadline is not None:
            _require_plain_date(self.deadline, "deadline")
        if self.source is not None and not isinstance(
            self.source, SourceReference
        ):
            raise ScholarshipCriteriaError(
                "source must be a SourceReference or None, not "
                f"{type(self.source).__name__}"
            )
        if not isinstance(self.status, str) or self.status not in STATUSES:
            raise ScholarshipCriteriaError(
                f"unknown deadline status {self.status!r}; expected one of "
                f"{sorted(STATUSES)}"
            )
        if self.deadline is not None and not isinstance(
            self.source, SourceReference
        ):
            raise ScholarshipCriteriaError(
                "a known deadline needs a supplied SourceReference "
                "(reference and version)"
            )
        if (self.deadline is None) != (self.status == UNKNOWN):
            raise ScholarshipCriteriaError(
                "a missing deadline implies status 'unknown' and a known "
                f"deadline cannot have status 'unknown' (deadline="
                f"{self.deadline!r}, status={self.status!r})"
            )


def compare_calendar_deadline(
    deadline: date | None,
    *,
    local_today: date,
    source: SourceReference | None,
) -> CalendarDeadlineComparison:
    """Compare one calendar deadline with the caller's local date.

    ``local_today`` is today's date in the award's timezone, supplied by the
    caller. ``source`` is required when ``deadline`` is known and is recorded
    verbatim. A missing deadline is ``unknown``.
    """
    _require_plain_date(local_today, "local_today")
    if deadline is None:
        return CalendarDeadlineComparison(
            deadline=None, source=source, status=UNKNOWN
        )
    _require_plain_date(deadline, "deadline")
    if not isinstance(source, SourceReference):
        raise ScholarshipCriteriaError(
            "a known deadline needs a supplied SourceReference "
            "(reference and version)"
        )
    if deadline > local_today:
        status = UPCOMING
    elif deadline == local_today:
        status = ON_DATE
    else:
        status = PAST_DATE
    return CalendarDeadlineComparison(
        deadline=deadline, source=source, status=status
    )
