"""Tests for exact-instant scholarship deadline comparison (AWARD02B)."""
from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from datetime import tzinfo as _tzinfo

import pytest

from mathmentor.scholarship_criteria import (
    ScholarshipCriteriaError,
    SourceReference,
)
from mathmentor.scholarship_instants import (
    REACHED,
    UNKNOWN,
    UPCOMING,
    InstantComparison,
    compare_instant_deadline,
)

UTC = timezone.utc
CET = timezone(timedelta(hours=1))
SRC = SourceReference("Awards Handbook", "2026.1")


def _dt(year, month, day, hour=0, minute=0, second=0, tzinfo=UTC):
    return datetime(year, month, day, hour, minute, second, tzinfo=tzinfo)


class _BadTz(_tzinfo):
    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None


class TestOffsetEquivalence:
    @pytest.mark.parametrize(
        "deadline, as_of",
        [
            (_dt(2026, 6, 1, 12), _dt(2026, 6, 1, 13, tzinfo=CET)),
            (_dt(2026, 6, 1, 13, tzinfo=CET), _dt(2026, 6, 1, 12)),
            (
                _dt(2026, 3, 29, 0, 30),
                _dt(2026, 3, 29, 2, 30, tzinfo=timezone(timedelta(hours=2))),
            ),
        ],
    )
    def test_equal_instants_are_reached(self, deadline, as_of):
        result = compare_instant_deadline(deadline, as_of=as_of, source=SRC)
        assert result.status == REACHED

    def test_offsets_differ_but_wall_clock_does_not_lose_precision(self):
        deadline = _dt(2026, 6, 1, 12, 0, 0)
        as_of = datetime.fromisoformat("2026-06-01T13:00:00.000000+01:00")
        result = compare_instant_deadline(deadline, as_of=as_of, source=SRC)
        assert result.status == REACHED


class TestBeforeAfter:
    def test_strictly_before_is_upcoming(self):
        result = compare_instant_deadline(
            _dt(2026, 6, 1, 12), as_of=_dt(2026, 6, 1, 11, 59, 59), source=SRC
        )
        assert result.status == UPCOMING

    def test_one_microsecond_before_is_upcoming(self):
        deadline = _dt(2026, 6, 1, 12)
        as_of = deadline - timedelta(microseconds=1)
        assert (
            compare_instant_deadline(deadline, as_of=as_of, source=SRC).status
            == UPCOMING
        )

    def test_after_is_reached(self):
        result = compare_instant_deadline(
            _dt(2026, 6, 1, 12), as_of=_dt(2026, 6, 1, 12, 0, 1), source=SRC
        )
        assert result.status == REACHED

    def test_as_of_before_deadline_across_offsets(self):
        deadline = _dt(2026, 6, 1, 13, tzinfo=CET)
        as_of = _dt(2026, 6, 1, 11)
        assert (
            compare_instant_deadline(deadline, as_of=as_of, source=SRC).status
            == UPCOMING
        )


class TestResultShape:
    def test_missing_deadline_is_unknown(self):
        result = compare_instant_deadline(None, as_of=_dt(2026, 6, 1), source=None)
        assert result.status == UNKNOWN
        assert result.deadline is None
        assert result.source is None

    def test_result_is_frozen(self):
        result = compare_instant_deadline(None, as_of=_dt(2026, 6, 1), source=None)
        assert isinstance(result, InstantComparison)
        with pytest.raises(FrozenInstanceError):
            result.status = UPCOMING  # type: ignore[misc]

    def test_source_is_preserved(self):
        result = compare_instant_deadline(
            _dt(2026, 6, 1), as_of=_dt(2026, 1, 1), source=SRC
        )
        assert result.source == SRC
        assert result.deadline == _dt(2026, 6, 1)


class TestMalformedInputs:
    @pytest.mark.parametrize(
        "as_of",
        [
            None,
            "2026-06-01",
            20260601,
            datetime(2026, 6, 1),  # naive
            datetime(2026, 6, 1, tzinfo=_BadTz()),
        ],
    )
    def test_bad_as_of_is_rejected(self, as_of):
        with pytest.raises(ScholarshipCriteriaError):
            compare_instant_deadline(None, as_of=as_of, source=None)

    @pytest.mark.parametrize(
        "deadline",
        [
            "2026-06-01",
            datetime(2026, 6, 1),  # naive
            datetime(2026, 6, 1, tzinfo=_BadTz()),
            42,
        ],
    )
    def test_bad_deadline_is_rejected(self, deadline):
        with pytest.raises(ScholarshipCriteriaError):
            compare_instant_deadline(
                deadline, as_of=_dt(2026, 1, 1), source=SRC
            )

    @pytest.mark.parametrize("source", ["ref", ("ref", "1"), 7])
    def test_bad_source_is_rejected(self, source):
        with pytest.raises(ScholarshipCriteriaError):
            compare_instant_deadline(
                _dt(2026, 6, 1), as_of=_dt(2026, 1, 1), source=source
            )

    def test_known_deadline_requires_source(self):
        with pytest.raises(ScholarshipCriteriaError):
            compare_instant_deadline(_dt(2026, 6, 1), as_of=_dt(2026, 1, 1), source=None)

    def test_aware_datetime_min_underflow_is_rejected(self):
        # datetime.min carries an aware instant one hour before year 1 in UTC,
        # so converting it would overflow; that must surface as our error.
        with pytest.raises(ScholarshipCriteriaError):
            compare_instant_deadline(
                None, as_of=datetime.min.replace(tzinfo=CET), source=None
            )

    def test_source_and_as_of_are_keyword_only(self):
        with pytest.raises(TypeError):
            compare_instant_deadline(_dt(2026, 6, 1), _dt(2026, 1, 1), SRC)  # type: ignore
