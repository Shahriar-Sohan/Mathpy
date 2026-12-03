"""TDD tests for pure mock-exam scoring (EXAM01).

Contract under test:
* input is a set of already-classified outcomes (``verified`` / ``incorrect``
  / ``unanswered`` / ``unverified``) — this module never re-grades an answer;
* every item carries an explicit marking rule: full credit, an incorrect
  penalty, or an explicit rubric;
* all marks are exact ``Fraction`` values and scores may be fractional or
  negative — no implicit floor or rounding;
* item, topic and exam totals are returned;
* an ``unverified`` outcome scores zero, is never penalised and is never
  counted as incorrect;
* duplicate ids, unknown ids, missing outcomes and invalid rules are rejected;
* nothing assumes an official board/profile total (``available_marks`` comes
  only from the supplied items).
"""
from fractions import Fraction

import pytest

from mathmentor.exam_scoring import (
    Exam,
    ExamItem,
    ExamScoringError,
    ItemOutcome,
    MarkingRule,
    RubricCriterion,
    score_exam,
)


# --- fixtures / helpers -----------------------------------------------------

def _item(item_id, marks, rule, topic="algebra"):
    return ExamItem(item_id=item_id, topic=topic, marks=marks, rule=rule)


def _exam(*items):
    return Exam(items=tuple(items))


def _by_topic(result):
    return {score.topic: score for score in result.topics}


def _rubric_rule():
    return MarkingRule.rubric(
        (
            RubricCriterion("method", 2),
            RubricCriterion("answer", 2),
            RubricCriterion("presentation", 1),
        )
    )


def _rubric_item(item_id="q1", marks=5, topic="calculus"):
    return _item(item_id, marks, _rubric_rule(), topic=topic)


# --- full credit / incorrect / unanswered ----------------------------------

def test_item_topic_and_exam_totals_for_full_credit_incorrect_and_unanswered():
    exam = _exam(
        _item("q1", 2, MarkingRule.full_credit(), topic="algebra"),
        _item("q2", 3, MarkingRule.full_credit(), topic="algebra"),
        _item("q3", 1, MarkingRule.full_credit(), topic="geometry"),
    )

    result = score_exam(
        exam,
        (
            ItemOutcome("q1", "verified"),
            ItemOutcome("q2", "incorrect"),
            ItemOutcome("q3", "unanswered"),
        ),
    )

    assert [score.item_id for score in result.items] == ["q1", "q2", "q3"]
    assert [score.status for score in result.items] == [
        "verified",
        "incorrect",
        "unanswered",
    ]
    assert [score.available_marks for score in result.items] == [
        Fraction(2),
        Fraction(3),
        Fraction(1),
    ]
    assert [score.awarded_marks for score in result.items] == [
        Fraction(2),
        Fraction(0),
        Fraction(0),
    ]

    assert result.available_marks == Fraction(6)
    assert result.awarded_marks == Fraction(2)
    assert result.verified_count == 1
    assert result.incorrect_count == 1
    assert result.unanswered_count == 1
    assert result.unverified_count == 0
    assert result.partial_count == 0
    assert result.unverified_marks == Fraction(0)

    topics = _by_topic(result)
    assert [score.topic for score in result.topics] == ["algebra", "geometry"]
    assert topics["algebra"].available_marks == Fraction(5)
    assert topics["algebra"].awarded_marks == Fraction(2)
    assert topics["algebra"].item_count == 2
    assert topics["geometry"].available_marks == Fraction(1)
    assert topics["geometry"].awarded_marks == Fraction(0)
    assert topics["geometry"].item_count == 1


def test_incorrect_penalty_is_configurable_and_exact():
    rule = MarkingRule.penalty("1/2")
    exam = _exam(
        _item("q1", 2, rule),
        _item("q2", 2, rule),
        _item("q3", 2, rule, topic="geometry"),
        _item("q4", 2, rule, topic="geometry"),
    )

    result = score_exam(
        exam,
        (
            ItemOutcome("q1", "verified"),
            ItemOutcome("q2", "incorrect"),
            ItemOutcome("q3", "unanswered"),
            ItemOutcome("q4", "unverified"),
        ),
    )

    assert [score.awarded_marks for score in result.items] == [
        Fraction(2),
        Fraction(-1, 2),
        Fraction(0),
        Fraction(0),
    ]
    assert result.available_marks == Fraction(8)
    assert result.awarded_marks == Fraction(3, 2)
    assert result.verified_count == 1
    assert result.incorrect_count == 1
    assert result.unanswered_count == 1
    assert result.unverified_count == 1
    assert result.unverified_marks == Fraction(2)

    topics = _by_topic(result)
    assert topics["algebra"].awarded_marks == Fraction(3, 2)
    assert topics["geometry"].awarded_marks == Fraction(0)
    assert topics["geometry"].unverified_marks == Fraction(2)


def test_unverified_is_zero_and_never_penalised_or_counted_incorrect():
    result = score_exam(
        _exam(_item("q1", 2, MarkingRule.penalty(1))),
        (ItemOutcome("q1", "unverified"),),
    )

    assert result.items[0].awarded_marks == Fraction(0)
    assert result.awarded_marks == Fraction(0)
    assert result.incorrect_count == 0
    assert result.unverified_count == 1
    assert result.unverified_marks == Fraction(2)


def test_negative_exam_total_is_not_floored():
    # A penalty equal to the available marks is valid: the item can score -full.
    result = score_exam(
        _exam(_item("q1", 1, MarkingRule.penalty(1))),
        (ItemOutcome("q1", "incorrect"),),
    )

    assert result.items[0].awarded_marks == Fraction(-1)
    assert result.awarded_marks == Fraction(-1)
    assert result.available_marks == Fraction(1)
    assert result.awarded_marks == -result.available_marks


def test_fractional_marks_stay_exact_at_every_level():
    exam = _exam(
        _item("q1", "1/3", MarkingRule.full_credit()),
        _item("q2", "1/6", MarkingRule.full_credit()),
    )

    result = score_exam(
        exam,
        (ItemOutcome("q1", "verified"), ItemOutcome("q2", "verified")),
    )

    assert result.available_marks == Fraction(1, 2)
    assert result.awarded_marks == Fraction(1, 2)
    assert result.topics[0].available_marks == Fraction(1, 2)
    assert result.topics[0].awarded_marks == Fraction(1, 2)
    assert all(isinstance(score.awarded_marks, Fraction) for score in result.items)
    assert isinstance(result.awarded_marks, Fraction)


# --- rubric partial credit --------------------------------------------------

def test_rubric_partial_credit_is_explicit_and_exact():
    result = score_exam(
        _exam(_rubric_item()),
        (
            ItemOutcome(
                "q1",
                "partial",
                {"method": "3/2", "answer": 1, "presentation": 0},
            ),
        ),
    )

    assert result.items[0].status == "partial"
    assert result.items[0].available_marks == Fraction(5)
    assert result.items[0].awarded_marks == Fraction(5, 2)
    assert result.awarded_marks == Fraction(5, 2)
    assert result.partial_count == 1
    assert result.verified_count == 0
    assert _by_topic(result)["calculus"].awarded_marks == Fraction(5, 2)


@pytest.mark.parametrize(
    "status, expected",
    [
        ("verified", Fraction(5)),
        ("incorrect", Fraction(0)),
        ("unanswered", Fraction(0)),
        ("unverified", Fraction(0)),
    ],
)
def test_rubric_non_partial_statuses_have_explicit_scores(status, expected):
    result = score_exam(
        _exam(_rubric_item()),
        (ItemOutcome("q1", status),),
    )

    assert result.items[0].awarded_marks == expected
    assert result.awarded_marks == expected
    if status == "unverified":
        assert result.unverified_count == 1
        assert result.incorrect_count == 0


@pytest.mark.parametrize(
    "awards",
    [
        # award above a criterion maximum
        {"method": 3, "answer": 1, "presentation": 0},
        # award above the presentation maximum
        {"method": 1, "answer": 1, "presentation": 2},
        # negative explicit award
        {"method": -1, "answer": 1, "presentation": 1},
        # missing criterion
        {"method": 1, "answer": 1},
        # unknown criterion
        {"method": 1, "answer": 1, "presentation": 1, "extra": 0},
        # zero total is incorrect, not partial
        {"method": 0, "answer": 0, "presentation": 0},
        # full total is full credit, not partial
        {"method": 2, "answer": 2, "presentation": 1},
    ],
)
def test_rubric_partial_awards_are_bounded_and_complete(awards):
    with pytest.raises(ExamScoringError):
        score_exam(
            _exam(_rubric_item()),
            (ItemOutcome("q1", "partial", awards),),
        )


def test_partial_status_is_only_valid_for_a_rubric_rule():
    with pytest.raises(ExamScoringError, match="rubric"):
        score_exam(
            _exam(_item("q1", 2, MarkingRule.full_credit())),
            (ItemOutcome("q1", "partial", {"anything": 1}),),
        )


def test_rubric_awards_are_only_valid_with_partial_status():
    with pytest.raises(ExamScoringError):
        ItemOutcome("q1", "verified", {"method": 1})


def test_duplicate_rubric_awards_are_rejected():
    with pytest.raises(ExamScoringError, match="[Dd]uplicate rubric"):
        ItemOutcome(
            "q1",
            "partial",
            (("method", 1), ("method", 2)),
        )


# --- duplicate / missing / unknown ids --------------------------------------

def test_duplicate_item_ids_are_rejected():
    with pytest.raises(ExamScoringError, match="[Dd]uplicate item"):
        _exam(
            _item("q1", 1, MarkingRule.full_credit()),
            _item("q1", 1, MarkingRule.full_credit()),
        )


def test_duplicate_outcome_ids_are_rejected():
    exam = _exam(_item("q1", 1, MarkingRule.full_credit()))
    with pytest.raises(ExamScoringError, match="[Dd]uplicate outcome"):
        score_exam(
            exam,
            (ItemOutcome("q1", "verified"), ItemOutcome("q1", "incorrect")),
        )


def test_missing_and_unknown_outcome_ids_are_rejected():
    exam = _exam(_item("q1", 1, MarkingRule.full_credit()))

    with pytest.raises(ExamScoringError, match="[Mm]issing"):
        score_exam(exam, ())

    with pytest.raises(ExamScoringError, match="[Uu]nknown"):
        score_exam(exam, (ItemOutcome("q2", "verified"),))


def test_an_exam_must_contain_at_least_one_item():
    with pytest.raises(ExamScoringError):
        _exam()


def test_unknown_outcome_status_is_rejected():
    with pytest.raises(ExamScoringError):
        ItemOutcome("q1", "maybe")


# --- invalid rules and marks ------------------------------------------------

@pytest.mark.parametrize(
    "factory",
    [
        lambda: MarkingRule("mystery"),
        lambda: MarkingRule.penalty(-1),
        lambda: MarkingRule.penalty("1/0"),
        lambda: MarkingRule.rubric([]),
        lambda: MarkingRule.rubric(
            (RubricCriterion("same", 1), RubricCriterion("same", 2))
        ),
        lambda: MarkingRule.rubric((RubricCriterion("zero", 0),)),
        lambda: MarkingRule(kind="full_credit", penalty_marks=1),
        lambda: MarkingRule(kind="full_credit", rubric_criteria=(RubricCriterion("a", 1),)),
    ],
)
def test_invalid_rules_are_rejected(factory):
    with pytest.raises(ExamScoringError):
        factory()


def test_penalty_cannot_exceed_the_item_marks():
    with pytest.raises(ExamScoringError):
        _item("q1", 2, MarkingRule.penalty(3))


def test_rubric_criteria_must_sum_to_the_item_marks():
    rule = MarkingRule.rubric(
        (RubricCriterion("method", 1), RubricCriterion("answer", 1))
    )
    with pytest.raises(ExamScoringError):
        _item("q1", 3, rule)


@pytest.mark.parametrize(
    "bad_marks",
    [0, -1, "0", "-1/2", 1.5, True, "abc", "1/0", "", None],
)
def test_item_marks_must_be_positive_exact_values(bad_marks):
    with pytest.raises(ExamScoringError):
        ExamItem(
            item_id="q1",
            topic="algebra",
            marks=bad_marks,
            rule=MarkingRule.full_credit(),
        )


# --- determinism / no profile assumptions ----------------------------------

def test_scoring_is_deterministic_and_topics_are_canonically_ordered():
    exam = _exam(
        _item("q2", 2, MarkingRule.full_credit(), topic="zeta"),
        _item("q1", 3, MarkingRule.full_credit(), topic="alpha"),
        _item("q3", 4, MarkingRule.full_credit(), topic="alpha"),
    )
    outcomes = (
        ItemOutcome("q2", "verified"),
        ItemOutcome("q1", "verified"),
        ItemOutcome("q3", "incorrect"),
    )

    first = score_exam(exam, outcomes)
    second = score_exam(exam, outcomes)

    assert first == second
    assert [score.item_id for score in first.items] == ["q2", "q1", "q3"]
    assert [score.topic for score in first.topics] == ["alpha", "zeta"]


def test_available_marks_come_only_from_supplied_items():
    # Nothing assumes a board/profile maximum such as 80.
    result = score_exam(
        _exam(
            _item("q1", 3, MarkingRule.full_credit()),
            _item("q2", 4, MarkingRule.full_credit()),
            _item("q3", 1, MarkingRule.full_credit()),
        ),
        (
            ItemOutcome("q1", "verified"),
            ItemOutcome("q2", "verified"),
            ItemOutcome("q3", "verified"),
        ),
    )

    assert result.available_marks == Fraction(8)
    assert result.awarded_marks == Fraction(8)
    assert _by_topic(result)["algebra"].available_marks == Fraction(8)
