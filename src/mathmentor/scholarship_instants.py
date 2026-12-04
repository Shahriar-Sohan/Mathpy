"""Exact-instant scholarship deadline comparison (AWARD02B).

Scope
-----
This module compares **one** known deadline instant with one caller-supplied
``as_of`` instant. It does not read a calendar, infer a date-only cutoff, or
decide that a deadline applies to a particular learner. A deadline that is
missing is reported as ``unknown``: no end-of-day, midnight or other fallback
instant is ever invented.

Time model
----------
``deadline`` and ``as_of`` must be timezone-aware :class:`datetime.datetime`
values. Comparison is performed in UTC, so two values that describe the same
instant with different UTC offsets compare as equal. When ``as_of`` is
strictly before the deadline the status is ``upcoming``; once ``as_of``
reaches or passes the deadline, the status is ``reached``.

Provenance
----------
A known deadline requires a caller-supplied :class:`SourceReference`; the
reference is recorded verbatim and is not fetched or verified. A missing
deadline may carry a source or none. Nothing here claims eligibility.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .scholarship_criteria import ScholarshipCriteriaError, SourceReference

__all__ = [
    "REACHED",
    "UNKNOWN",
    "UPCOMING",
    "InstantComparison",
    "compare_instant_deadline",
]

UNKNOWN = "unknown"
UPCOMING = "upcoming"
REACHED = "reached"

_UTC = timezone.utc


def _require_aware_instant(value: object, what: str) -> datetime:
    """Return ``value`` if it is an aware datetime, else raise."""
    if not isinstance(value, datetime):
        raise ScholarshipCriteriaError(
            f"{what} must be a timezone-aware datetime; got {type(value).__name__}"
        )
    try:
        offset = value.utcoffset()
    except (TypeError, ValueError, OverflowError) as exc:
        raise ScholarshipCriteriaError(
            f"{what} has an unusable UTC offset"
        ) from exc
    if value.tzinfo is None or offset is None:
        raise ScholarshipCriteriaError(
            f"{what} must be timezone-aware; naive datetimes are not instants"
        )
    return value


def _require_source(value: object) -> SourceReference | None:
    if value is None:
        return None
    if not isinstance(value, SourceReference):
        raise ScholarshipCriteriaError(
            "source must be a SourceReference or None; got "
            f"{type(value).__name__}"
        )
    return value


def _as_utc(value: datetime) -> datetime:
    try:
        return value.astimezone(_UTC)
    except OverflowError as exc:
        raise ScholarshipCriteriaError(
            f"instant cannot be represented in UTC: {value!r}"
        ) from exc


@dataclass(frozen=True)
class InstantComparison:
    """The comparison of one deadline instant with an ``as_of`` instant.

    ``deadline`` is recorded exactly as supplied (``None`` when missing),
    ``source`` is the caller-supplied reference or ``None``, and ``status`` is
    one of ``unknown``, ``upcoming`` or ``reached``.
    """

    deadline: datetime | None
    source: SourceReference | None
    status: str


def compare_instant_deadline(
    deadline: datetime | None,
    *,
    as_of: datetime,
    source: SourceReference | None,
) -> InstantComparison:
    """Compare a known deadline instant against ``as_of`` in UTC.

    A missing deadline yields ``unknown`` without consulting ``as_of`` for a
    substitute instant. A known deadline must be an aware datetime and must
    carry a :class:`SourceReference`.

    Raises:
        ScholarshipCriteriaError: if ``as_of`` is not an aware datetime, if a
            known ``deadline`` is not an aware datetime, or if ``source`` is
            neither ``None`` nor a :class:`SourceReference`. A known deadline
            without a source is also rejected.
    """
    as_of_utc = _as_utc(_require_aware_instant(as_of, "as_of"))
    resolved_source = _require_source(source)

    if deadline is None:
        return InstantComparison(
            deadline=None,
            source=resolved_source,
            status=UNKNOWN,
        )

    deadline_utc = _as_utc(_require_aware_instant(deadline, "deadline"))
    if resolved_source is None:
        raise ScholarshipCriteriaError(
            "a known deadline requires a supplied SourceReference"
        )

    status = UPCOMING if as_of_utc < deadline_utc else REACHED
    return InstantComparison(
        deadline=deadline,
        source=resolved_source,
        status=status,
    )
