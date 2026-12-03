"""Pure, deterministic mock-exam scoring (EXAM01).

This module does not grade answers. It accepts **already classified**
outcomes from a verifier and applies explicit per-item marking rules to
produce exact item, topic and exam totals.

Outcome statuses
----------------
``verified``
    The item was verified correct. Scores full credit under every rule.
``incorrect``
    The item was verified wrong. Scores zero under a full-credit or rubric
    rule, or ``-penalty_marks`` under a penalty rule.
``unanswered``
    Blank/skipped. Always zero.
``unverified``
    The verifier could not establish correctness. Always zero and **never**
    penalised or counted as incorrect; it is reported separately.
``partial``
    Only valid for a rubric item. The outcome must carry an explicit award
    for every rubric criterion; the result must be strictly between zero and
    the item's full marks.

Marking rules
-------------
* ``MarkingRule.full_credit()`` — correct earns all item marks, everything
  else earns zero.
* ``MarkingRule.penalty(marks)`` — correct earns all item marks, incorrect
  deducts exactly ``marks`` (``0 <= marks <= item.marks``), everything else
  earns zero.
* ``MarkingRule.rubric(criteria)`` — criteria are explicit and their maxima
  must sum exactly to the item's marks. A ``partial`` outcome supplies each
  rewarded amount explicitly, bounded by that criterion's maximum.

Arithmetic
----------
All marks and awards are exact :class:`fractions.Fraction` values. Decimal
and ``n/d`` literals, integers, and ``Fraction`` objects are accepted; floats
are rejected because they are not exact. Totals are never rounded, converted
to floats, clamped to zero, or otherwise floored — a penalty may produce a
negative item, topic or exam total.

There are no board/profile constants: ``available_marks`` is derived only
from the supplied items.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

__all__ = [
    "Exam",
    "ExamItem",
    "ExamScoringError",
    "ExamScore",
    "ItemOutcome",
    "ItemScore",
    "MarkingRule",
    "RubricCriterion",
    "TopicScore",
    "score_exam",
]

ExactMarks = int | str | Fraction

OUTCOME_STATUSES = frozenset(
    {"verified", "incorrect", "unanswered", "unverified", "partial"}
)
RULE_KINDS = frozenset({"full_credit", "penalty", "rubric"})

_MAX_EXACT_LITERAL_CHARS = 64
_EXACT_LITERAL = re.compile(r"^-?(?:[0-9]+|[0-9]+\.[0-9]+|[0-9]+/[0-9]+)$")
_ZERO = Fraction(0)


class ExamScoringError(ValueError):
    """An exam definition or outcome set is invalid."""


def _require_text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExamScoringError(f"{what} must be a non-empty string")
    return value


def _exact(value: object, what: str) -> Fraction:
    """Convert an exact numeric literal to ``Fraction``; never use float."""
    if isinstance(value, bool):
        raise ExamScoringError(f"{what} must be an exact number, not bool")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if not isinstance(value, str):
        raise ExamScoringError(
            f"{what} must be an int, Fraction or numeric string; "
            f"got {type(value).__name__}"
        )
    text = value.strip()
    if (
        not text
        or len(text) > _MAX_EXACT_LITERAL_CHARS
        or _EXACT_LITERAL.fullmatch(text) is None
    ):
        raise ExamScoringError(f"{what} {value!r} is not an exact numeric literal")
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
        raise ExamScoringError(
            f"{what} {value!r} could not be parsed as an exact fraction"
        ) from exc


def _normalise_awards(raw: object) -> tuple[tuple[str, Fraction], ...]:
    """Normalise rubric awards to a sorted tuple of (criterion id, amount)."""
    if raw is None:
        return ()
    if isinstance(raw, Mapping):
        pairs: list[Any] = list(raw.items())
    elif isinstance(raw, (str, bytes)):
        raise ExamScoringError("rubric awards must be a mapping or pairs, not text")
    else:
        try:
            pairs = list(raw)  # type: ignore[arg-type]
        except TypeError as exc:
            raise ExamScoringError(
                "rubric awards must be a mapping or an iterable of (id, marks) pairs"
            ) from exc

    normalized: list[tuple[str, Fraction]] = []
    seen: set[str] = set()
    for pair in pairs:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ExamScoringError(
                "each rubric award must be a (criterion id, marks) pair"
            )
        criterion_id, amount = pair
        _require_text(criterion_id, "rubric criterion id")
        if criterion_id in seen:
            raise ExamScoringError(f"duplicate rubric award for {criterion_id!r}")
        seen.add(criterion_id)
        award = _exact(amount, f"rubric award for {criterion_id!r}")
        if award < 0:
            raise ExamScoringError(
                f"rubric award for {criterion_id!r} must be non-negative"
            )
        normalized.append((criterion_id, award))
    normalized.sort(key=lambda item: item[0])
    return tuple(normalized)


@dataclass(frozen=True, init=False)
class RubricCriterion:
    """One explicit rubric component and its maximum marks."""

    criterion_id: str
    marks: Fraction
    label: str = ""

    def __init__(
        self, criterion_id: str, marks: ExactMarks, label: str = ""
    ) -> None:
        object.__setattr__(self, "criterion_id", criterion_id)
        object.__setattr__(self, "marks", marks)
        object.__setattr__(self, "label", label)
        self.__post_init__()

    def __post_init__(self) -> None:
        _require_text(self.criterion_id, "criterion_id")
        marks = _exact(self.marks, f"marks for rubric criterion {self.criterion_id!r}")
        if marks <= 0:
            raise ExamScoringError(
                f"rubric criterion {self.criterion_id!r} marks must be positive"
            )
        if not isinstance(self.label, str):
            raise ExamScoringError("rubric criterion label must be a string")
        object.__setattr__(self, "marks", marks)


@dataclass(frozen=True, init=False)
class MarkingRule:
    """Explicit per-item marking rule.

    Build with :meth:`full_credit`, :meth:`penalty` or :meth:`rubric`.
    """

    kind: str
    penalty_marks: Fraction = _ZERO
    rubric_criteria: tuple[RubricCriterion, ...] = ()

    def __init__(
        self,
        kind: str,
        penalty_marks: ExactMarks = _ZERO,
        rubric_criteria: Iterable[RubricCriterion] | RubricCriterion = (),
    ) -> None:
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "penalty_marks", penalty_marks)
        object.__setattr__(self, "rubric_criteria", rubric_criteria)
        self.__post_init__()

    def __post_init__(self) -> None:
        if self.kind not in RULE_KINDS:
            raise ExamScoringError(
                f"unknown marking rule kind {self.kind!r}; expected one of "
                f"{sorted(RULE_KINDS)}"
            )
        penalty = _exact(self.penalty_marks, "penalty_marks")
        if penalty < 0:
            raise ExamScoringError("penalty_marks must be non-negative")

        raw_criteria = self.rubric_criteria
        if isinstance(raw_criteria, RubricCriterion):
            criteria = (raw_criteria,)
        else:
            try:
                criteria = tuple(raw_criteria)
            except TypeError as exc:
                raise ExamScoringError(
                    "rubric_criteria must be an iterable of RubricCriterion"
                ) from exc
        for criterion in criteria:
            if not isinstance(criterion, RubricCriterion):
                raise ExamScoringError(
                    "rubric_criteria must contain only RubricCriterion values"
                )

        if self.kind == "rubric":
            if penalty != _ZERO:
                raise ExamScoringError("a rubric rule cannot carry a penalty")
            if not criteria:
                raise ExamScoringError("a rubric rule needs at least one criterion")
            ids = [criterion.criterion_id for criterion in criteria]
            if len(ids) != len(set(ids)):
                raise ExamScoringError("duplicate rubric criterion id")
        else:
            if criteria:
                raise ExamScoringError("only a rubric rule may declare criteria")
            if self.kind == "full_credit" and penalty != _ZERO:
                raise ExamScoringError("a full-credit rule cannot carry a penalty")

        object.__setattr__(self, "penalty_marks", penalty)
        object.__setattr__(self, "rubric_criteria", criteria)

    @classmethod
    def full_credit(cls) -> "MarkingRule":
        """Correct earns all marks; wrong, blank and unverified earn zero."""
        return cls(kind="full_credit")

    @classmethod
    def penalty(cls, marks: ExactMarks) -> "MarkingRule":
        """Wrong deducts exactly ``marks``; correct earns full item marks."""
        return cls(kind="penalty", penalty_marks=_exact(marks, "penalty_marks"))

    @classmethod
    def rubric(cls, criteria: Iterable[RubricCriterion]) -> "MarkingRule":
        """Explicit rubric criteria whose maxima sum to the item marks."""
        try:
            criteria_tuple = tuple(criteria)
        except TypeError as exc:
            raise ExamScoringError(
                "rubric criteria must be an iterable of RubricCriterion"
            ) from exc
        return cls(kind="rubric", rubric_criteria=criteria_tuple)


@dataclass(frozen=True, init=False)
class ExamItem:
    """One exam item with its topic, available marks and marking rule."""

    item_id: str
    topic: str
    marks: Fraction
    rule: MarkingRule

    def __init__(
        self, item_id: str, topic: str, marks: ExactMarks, rule: MarkingRule
    ) -> None:
        object.__setattr__(self, "item_id", item_id)
        object.__setattr__(self, "topic", topic)
        object.__setattr__(self, "marks", marks)
        object.__setattr__(self, "rule", rule)
        self.__post_init__()

    def __post_init__(self) -> None:
        _require_text(self.item_id, "item_id")
        _require_text(self.topic, "topic")
        marks = _exact(self.marks, f"marks for item {self.item_id!r}")
        if marks <= 0:
            raise ExamScoringError(f"item {self.item_id!r} marks must be positive")
        if not isinstance(self.rule, MarkingRule):
            raise ExamScoringError("rule must be a MarkingRule")
        if self.rule.kind == "penalty" and self.rule.penalty_marks > marks:
            raise ExamScoringError(
                f"penalty for item {self.item_id!r} ({self.rule.penalty_marks}) "
                f"exceeds its available marks ({marks})"
            )
        if self.rule.kind == "rubric":
            total = sum(
                (criterion.marks for criterion in self.rule.rubric_criteria),
                _ZERO,
            )
            if total != marks:
                raise ExamScoringError(
                    f"rubric criteria for item {self.item_id!r} sum to {total}, "
                    f"but the item is worth {marks}"
                )
        object.__setattr__(self, "marks", marks)


@dataclass(frozen=True, init=False)
class Exam:
    """An ordered, non-empty set of uniquely identified exam items."""

    items: tuple[ExamItem, ...]

    def __init__(self, items: Iterable[ExamItem]) -> None:
        object.__setattr__(self, "items", items)
        self.__post_init__()

    def __post_init__(self) -> None:
        try:
            items = tuple(self.items)
        except TypeError as exc:
            raise ExamScoringError("items must be an iterable of ExamItem") from exc
        if not items:
            raise ExamScoringError("an exam must contain at least one item")
        seen: set[str] = set()
        duplicates: list[str] = []
        for item in items:
            if not isinstance(item, ExamItem):
                raise ExamScoringError("items must contain only ExamItem values")
            if item.item_id in seen and item.item_id not in duplicates:
                duplicates.append(item.item_id)
            seen.add(item.item_id)
        if duplicates:
            raise ExamScoringError(f"duplicate item id(s): {duplicates!r}")
        object.__setattr__(self, "items", items)


@dataclass(frozen=True, init=False)
class ItemOutcome:
    """An already-classified outcome for one item.

    ``rubric_awards`` is only accepted with status ``partial`` and is
    normalised to an immutable, id-sorted tuple of ``(criterion id, marks)``.
    """

    item_id: str
    status: str
    rubric_awards: tuple[tuple[str, Fraction], ...] = ()

    def __init__(
        self,
        item_id: str,
        status: str,
        rubric_awards: Mapping[str, ExactMarks]
        | Iterable[tuple[str, ExactMarks]] = (),
    ) -> None:
        object.__setattr__(self, "item_id", item_id)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "rubric_awards", rubric_awards)
        self.__post_init__()

    def __post_init__(self) -> None:
        _require_text(self.item_id, "item_id")
        if self.status not in OUTCOME_STATUSES:
            raise ExamScoringError(
                f"unknown outcome status {self.status!r}; expected one of "
                f"{sorted(OUTCOME_STATUSES)}"
            )
        awards = _normalise_awards(self.rubric_awards)
        if self.status == "partial":
            if not awards:
                raise ExamScoringError(
                    "a partial outcome must declare explicit rubric awards"
                )
        elif awards:
            raise ExamScoringError(
                "rubric awards are only valid with partial status"
            )
        object.__setattr__(self, "rubric_awards", awards)


@dataclass(frozen=True)
class ItemScore:
    """Exact result for one item."""

    item_id: str
    topic: str
    status: str
    available_marks: Fraction
    awarded_marks: Fraction


@dataclass(frozen=True)
class TopicScore:
    """Exact aggregate for one topic."""

    topic: str
    available_marks: Fraction
    awarded_marks: Fraction
    item_count: int
    verified_count: int
    partial_count: int
    incorrect_count: int
    unanswered_count: int
    unverified_count: int
    unverified_marks: Fraction


@dataclass(frozen=True)
class ExamScore:
    """Exact item outcomes plus topic and exam aggregates."""

    items: tuple[ItemScore, ...]
    topics: tuple[TopicScore, ...]
    available_marks: Fraction
    awarded_marks: Fraction
    item_count: int
    verified_count: int
    partial_count: int
    incorrect_count: int
    unanswered_count: int
    unverified_count: int
    unverified_marks: Fraction


def _count(scores: tuple[ItemScore, ...], status: str) -> int:
    return sum(1 for score in scores if score.status == status)


def _aggregate_topic(topic: str, scores: tuple[ItemScore, ...]) -> TopicScore:
    return TopicScore(
        topic=topic,
        available_marks=sum((score.available_marks for score in scores), _ZERO),
        awarded_marks=sum((score.awarded_marks for score in scores), _ZERO),
        item_count=len(scores),
        verified_count=_count(scores, "verified"),
        partial_count=_count(scores, "partial"),
        incorrect_count=_count(scores, "incorrect"),
        unanswered_count=_count(scores, "unanswered"),
        unverified_count=_count(scores, "unverified"),
        unverified_marks=sum(
            (
                score.available_marks
                for score in scores
                if score.status == "unverified"
            ),
            _ZERO,
        ),
    )


def _score_item(item: ExamItem, outcome: ItemOutcome) -> ItemScore:
    awarded = _ZERO

    if item.rule.kind == "rubric":
        if outcome.status == "verified":
            awarded = item.marks
        elif outcome.status == "partial":
            criteria = {
                criterion.criterion_id: criterion
                for criterion in item.rule.rubric_criteria
            }
            awards = dict(outcome.rubric_awards)
            missing = sorted(set(criteria) - set(awards))
            unknown = sorted(set(awards) - set(criteria))
            if missing or unknown:
                raise ExamScoringError(
                    f"rubric awards for item {item.item_id!r} do not match its "
                    f"criteria; missing={missing!r}, unknown={unknown!r}"
                )
            total = _ZERO
            for criterion_id, criterion in criteria.items():
                award = awards[criterion_id]
                if award > criterion.marks:
                    raise ExamScoringError(
                        f"rubric award for {criterion_id!r} on item "
                        f"{item.item_id!r} ({award}) exceeds its maximum "
                        f"({criterion.marks})"
                    )
                total += award
            if not (_ZERO < total < item.marks):
                raise ExamScoringError(
                    f"partial rubric credit for item {item.item_id!r} must be "
                    f"strictly between zero and its available marks "
                    f"({item.marks}); got {total}"
                )
            awarded = total
        # incorrect / unanswered / unverified all score zero for a rubric.
    else:
        if outcome.status == "partial":
            raise ExamScoringError(
                f"item {item.item_id!r} has a {item.rule.kind!r} rule; partial "
                "credit is only valid for a rubric rule"
            )
        if outcome.status == "verified":
            awarded = item.marks
        elif outcome.status == "incorrect":
            awarded = -item.rule.penalty_marks
        # unanswered / unverified score zero; unverified is never penalised.

    return ItemScore(
        item_id=item.item_id,
        topic=item.topic,
        status=outcome.status,
        available_marks=item.marks,
        awarded_marks=awarded,
    )


def score_exam(exam: Exam, outcomes: Iterable[ItemOutcome]) -> ExamScore:
    """Apply ``exam``'s explicit rules to already-classified ``outcomes``.

    Every item must have exactly one outcome and no unknown outcomes may be
    supplied. Results are exact and deterministic: item scores follow exam
    order, topic aggregates are ordered by topic name, and exam totals sum
    the item scores without rounding or clamping.

    Raises:
        ExamScoringError: for invalid definitions, duplicate/missing/unknown
            ids, or outcomes that do not fit their item's rule.
    """
    if not isinstance(exam, Exam):
        raise ExamScoringError("exam must be an Exam")
    try:
        outcome_list = list(outcomes)
    except TypeError as exc:
        raise ExamScoringError(
            "outcomes must be an iterable of ItemOutcome"
        ) from exc

    by_id: dict[str, ItemOutcome] = {}
    duplicate_ids: list[str] = []
    for outcome in outcome_list:
        if not isinstance(outcome, ItemOutcome):
            raise ExamScoringError("outcomes must contain only ItemOutcome values")
        if outcome.item_id in by_id and outcome.item_id not in duplicate_ids:
            duplicate_ids.append(outcome.item_id)
        by_id[outcome.item_id] = outcome
    if duplicate_ids:
        raise ExamScoringError(f"duplicate outcome id(s): {duplicate_ids!r}")

    expected_ids = {item.item_id for item in exam.items}
    supplied_ids = set(by_id)
    missing = sorted(expected_ids - supplied_ids)
    unknown = sorted(supplied_ids - expected_ids)
    if missing or unknown:
        problems = []
        if missing:
            problems.append(f"missing outcomes for item id(s): {missing!r}")
        if unknown:
            problems.append(f"unknown outcome item id(s): {unknown!r}")
        raise ExamScoringError("; ".join(problems))

    item_scores = tuple(
        _score_item(item, by_id[item.item_id]) for item in exam.items
    )
    topic_names = sorted({score.topic for score in item_scores})
    topic_scores = tuple(
        _aggregate_topic(
            topic,
            tuple(score for score in item_scores if score.topic == topic),
        )
        for topic in topic_names
    )

    return ExamScore(
        items=item_scores,
        topics=topic_scores,
        available_marks=sum(
            (score.available_marks for score in item_scores), _ZERO
        ),
        awarded_marks=sum((score.awarded_marks for score in item_scores), _ZERO),
        item_count=len(item_scores),
        verified_count=_count(item_scores, "verified"),
        partial_count=_count(item_scores, "partial"),
        incorrect_count=_count(item_scores, "incorrect"),
        unanswered_count=_count(item_scores, "unanswered"),
        unverified_count=_count(item_scores, "unverified"),
        unverified_marks=sum(
            (
                score.available_marks
                for score in item_scores
                if score.status == "unverified"
            ),
            _ZERO,
        ),
    )
