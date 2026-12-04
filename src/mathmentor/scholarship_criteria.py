"""Pure, exact minimum-percentage scholarship criterion (AWARD01).

Scope
-----
This module evaluates **one** generic marks criterion at a time: a measured
number of earned marks out of possible marks compared with an exact minimum
percentage. It does not select, research or describe an award, and it never
claims that a learner is eligible, ready or likely to receive anything. There
is deliberately no aggregate/overall result.

Criterion kinds
---------------
``source_backed_award_requirement``
    A requirement the caller says comes from an award source. Construction
    requires a caller-supplied :class:`SourceReference` (reference and
    version). This module does not fetch, check or independently verify that
    source; ``externally_verified`` is always ``False``.
``personal_goal``
    A goal chosen by the learner. It carries no source and rejects one.

Evidence
--------
``earned_marks`` and ``possible_marks`` are measured values supplied by the
caller. When either is missing the criterion is ``not_assessed``: the result
has no percentage and no pass/fail verdict, and it never substitutes zero.
When both are present they must be exact and valid (``possible > 0`` and
``0 <= earned <= possible``); otherwise :class:`ScholarshipCriteriaError` is
raised.

Arithmetic
----------
All values are exact :class:`fractions.Fraction` objects. Integers, exact
decimal/fraction strings and ``Fraction`` instances are accepted; floats and
bools are rejected. A threshold is a percentage in ``0..100`` inclusive.
Comparison is by exact cross-multiplication, so equality at the threshold is
``met`` and nothing is rounded.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

__all__ = [
    "ASSESSED",
    "KINDS",
    "NOT_ASSESSED",
    "PERSONAL_GOAL",
    "SOURCE_BACKED_AWARD_REQUIREMENT",
    "CriterionComparison",
    "MinimumPercentageCriterion",
    "ScholarshipCriteriaError",
    "SourceReference",
    "evaluate_minimum_percentage",
]

ExactNumber = int | str | Fraction

SOURCE_BACKED_AWARD_REQUIREMENT = "source_backed_award_requirement"
PERSONAL_GOAL = "personal_goal"
KINDS = frozenset({SOURCE_BACKED_AWARD_REQUIREMENT, PERSONAL_GOAL})

ASSESSED = "assessed"
NOT_ASSESSED = "not_assessed"

_ZERO = Fraction(0)
_HUNDRED = Fraction(100)
_MAX_LITERAL_CHARS = 64
_EXACT_LITERAL = re.compile(r"^-?(?:[0-9]+|[0-9]+\.[0-9]+|[0-9]+/[0-9]+)$")


class ScholarshipCriteriaError(ValueError):
    """A criterion, its provenance, or its measured evidence is invalid."""


def _require_text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ScholarshipCriteriaError(f"{what} must be a non-empty string")
    return value


def _exact(value: object, what: str) -> Fraction:
    """Convert an exact numeric literal to ``Fraction``; never use float."""
    if isinstance(value, bool):
        raise ScholarshipCriteriaError(f"{what} must be an exact number, not bool")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if not isinstance(value, str):
        raise ScholarshipCriteriaError(
            f"{what} must be an int, Fraction or exact numeric string; "
            f"got {type(value).__name__}"
        )
    text = value.strip()
    if (
        not text
        or len(text) > _MAX_LITERAL_CHARS
        or _EXACT_LITERAL.fullmatch(text) is None
    ):
        raise ScholarshipCriteriaError(
            f"{what} {value!r} is not an exact numeric literal"
        )
    try:
        if "/" in text:
            numerator, denominator = text.split("/", 1)
            denominator_value = int(denominator)
            if denominator_value == 0:
                raise ValueError("denominator must not be zero")
            return Fraction(int(numerator), denominator_value)
        if "." in text:
            return Fraction(text)
        return Fraction(int(text))
    except (TypeError, ValueError, ZeroDivisionError) as exc:
        raise ScholarshipCriteriaError(
            f"{what} {value!r} could not be parsed as an exact fraction"
        ) from exc


@dataclass(frozen=True)
class SourceReference:
    """A caller-supplied citation for an award requirement.

    The reference and version are recorded verbatim. Supplying one is not
    evidence that the source exists, is current, or says what the caller
    claims: this module performs no external verification.
    """

    reference: str
    version: str

    def __post_init__(self) -> None:
        _require_text(self.reference, "source reference")
        _require_text(self.version, "source version")


@dataclass(frozen=True, init=False)
class MinimumPercentageCriterion:
    """One exact minimum-percentage criterion.

    Build with :meth:`award_requirement` (source-backed) or
    :meth:`personal_goal` (no source). A source-backed criterion always has a
    :class:`SourceReference`; a personal goal never does.
    """

    criterion_id: str
    kind: str
    threshold_percentage: Fraction
    source: SourceReference | None

    def __init__(
        self,
        criterion_id: str,
        kind: str,
        threshold_percentage: ExactNumber,
        source: SourceReference | None = None,
    ) -> None:
        object.__setattr__(self, "criterion_id", criterion_id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "threshold_percentage", threshold_percentage)
        object.__setattr__(self, "source", source)
        self.__post_init__()

    def __post_init__(self) -> None:
        _require_text(self.criterion_id, "criterion_id")
        if not isinstance(self.kind, str) or self.kind not in KINDS:
            raise ScholarshipCriteriaError(
                f"unknown criterion kind {self.kind!r}; expected one of "
                f"{sorted(KINDS)}"
            )
        threshold = _exact(self.threshold_percentage, "threshold_percentage")
        if not (_ZERO <= threshold <= _HUNDRED):
            raise ScholarshipCriteriaError(
                "threshold_percentage must be between 0 and 100 inclusive; "
                f"got {threshold}"
            )
        if self.kind == SOURCE_BACKED_AWARD_REQUIREMENT:
            if not isinstance(self.source, SourceReference):
                raise ScholarshipCriteriaError(
                    "a source_backed_award_requirement needs a supplied "
                    "SourceReference (reference and version)"
                )
        elif self.source is not None:
            raise ScholarshipCriteriaError(
                "a personal_goal must not carry a source reference"
            )
        object.__setattr__(self, "threshold_percentage", threshold)

    @classmethod
    def award_requirement(
        cls,
        criterion_id: str,
        threshold_percentage: ExactNumber,
        *,
        source_reference: str | None = None,
        source_version: str | None = None,
    ) -> "MinimumPercentageCriterion":
        """Build a source-backed award requirement.

        Both provenance fields are mandatory; neither is verified externally.
        """
        if source_reference is None or source_version is None:
            raise ScholarshipCriteriaError(
                "a source_backed_award_requirement requires a supplied "
                "source_reference and source_version"
            )
        return cls(
            criterion_id=criterion_id,
            kind=SOURCE_BACKED_AWARD_REQUIREMENT,
            threshold_percentage=threshold_percentage,
            source=SourceReference(source_reference, source_version),
        )

    @classmethod
    def personal_goal(
        cls,
        criterion_id: str,
        threshold_percentage: ExactNumber,
    ) -> "MinimumPercentageCriterion":
        """Build a personal goal with no source-backed provenance."""
        return cls(
            criterion_id=criterion_id,
            kind=PERSONAL_GOAL,
            threshold_percentage=threshold_percentage,
        )

    @property
    def source_backed(self) -> bool:
        """Whether this criterion is a caller-supplied award requirement."""
        return self.kind == SOURCE_BACKED_AWARD_REQUIREMENT


@dataclass(frozen=True)
class CriterionComparison:
    """The comparison for one criterion; never an overall assessment.

    ``outcome`` is ``assessed`` or ``not_assessed``. ``meets_threshold`` is
    ``None`` exactly when no assessment was possible. ``externally_verified``
    is always ``False``: any source reference is caller-supplied only.
    """

    criterion_id: str
    kind: str
    threshold_percentage: Fraction
    earned_marks: Fraction | None
    possible_marks: Fraction | None
    achieved_percentage: Fraction | None
    outcome: str
    meets_threshold: bool | None
    source: SourceReference | None
    externally_verified: bool = False


def evaluate_minimum_percentage(
    criterion: MinimumPercentageCriterion,
    *,
    earned_marks: ExactNumber | None = None,
    possible_marks: ExactNumber | None = None,
) -> CriterionComparison:
    """Compare measured marks with ``criterion``'s exact minimum percentage.

    Missing evidence (either measured value absent) yields ``not_assessed``
    with no percentage and no verdict. Supplied values are still checked for
    exactness and sign. When both are present, the comparison is exact:
    ``earned / possible * 100 >= threshold``.

    Raises:
        ScholarshipCriteriaError: for a non-criterion input, malformed or
            inexact evidence, ``possible <= 0``, negative earned marks, or
            earned marks above the possible total.
    """
    if not isinstance(criterion, MinimumPercentageCriterion):
        raise ScholarshipCriteriaError(
            "criterion must be a MinimumPercentageCriterion"
        )

    earned = None if earned_marks is None else _exact(earned_marks, "earned_marks")
    possible = (
        None if possible_marks is None else _exact(possible_marks, "possible_marks")
    )
    if earned is not None and earned < _ZERO:
        raise ScholarshipCriteriaError("earned_marks must be non-negative")
    if possible is not None and possible <= _ZERO:
        raise ScholarshipCriteriaError("possible_marks must be positive")
    if earned is not None and possible is not None and earned > possible:
        raise ScholarshipCriteriaError(
            f"earned_marks ({earned}) cannot exceed possible_marks ({possible})"
        )

    if earned is None or possible is None:
        return CriterionComparison(
            criterion_id=criterion.criterion_id,
            kind=criterion.kind,
            threshold_percentage=criterion.threshold_percentage,
            earned_marks=None,
            possible_marks=None,
            achieved_percentage=None,
            outcome=NOT_ASSESSED,
            meets_threshold=None,
            source=criterion.source,
            externally_verified=False,
        )

    achieved = earned * _HUNDRED / possible
    return CriterionComparison(
        criterion_id=criterion.criterion_id,
        kind=criterion.kind,
        threshold_percentage=criterion.threshold_percentage,
        earned_marks=earned,
        possible_marks=possible,
        achieved_percentage=achieved,
        outcome=ASSESSED,
        meets_threshold=achieved >= criterion.threshold_percentage,
        source=criterion.source,
        externally_verified=False,
    )
