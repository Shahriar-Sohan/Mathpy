"""TDD tests for the EXAM03 in-memory timed mock session.

Contract under test:
* one session per exam, started with an injected aware-UTC clock and a
  positive integer duration; the trusted exam/key snapshot is validated
  before the first clock reading and the deadline is fixed at construction;
* construction validates keys without grading a dummy response or creating a
  score; a missing, unknown, manual or malformed key never starts a timer;
* a zero-offset reading whose tzinfo can later change offset (DST) is
  normalized to fixed UTC, so the deadline is exactly the configured
  absolute seconds and the exact boundary still closes edits;
* only known items accept raw drafts, only before the exact deadline;
* invalid answer types, oversized text and unknown items are rejected
  without changing any saved draft and without leaking trusted keys;
* finish grades only saved drafts through the real EXAM02 adapter, with no
  duplicate grading logic and no score before finalisation;
* an early finish is explicitly ``submitted``; an at/after-deadline finish
  is ``timed_out`` with elapsed time capped at the duration;
* the first finish freezes a receipt and score; repeated finishes return the
  same object without reading the clock or re-grading;
* a backwards clock is rejected and an expired or finished session can never
  be reopened by one;
* the private exam/key snapshot and the public answer snapshot cannot be
  mutated through caller-owned inputs.
"""
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone, tzinfo
from fractions import Fraction
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from mathmentor import timed_mock as timed_mock_module
from mathmentor.contracts import AnswerSpec
from mathmentor.exam_scoring import (
    Exam,
    ExamItem,
    ExamScore,
    MarkingRule,
    RubricCriterion,
)
from mathmentor.exam_submission import MAX_RESPONSE_CHARS
from mathmentor.timed_mock import (
    FINISH_SUBMITTED,
    FINISH_TIMED_OUT,
    TimedMockAnswerError,
    TimedMockClockError,
    TimedMockConfigError,
    TimedMockError,
    TimedMockReceipt,
    TimedMockSession,
    TimedMockStateError,
)

UTC = timezone.utc
START = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)


# --- fixtures / helpers -----------------------------------------------------

class FakeClock:
    """A trusted server clock the test moves by hand; never sleeps."""

    def __init__(self, now=START):
        self.now = now
        self.reads = 0

    def __call__(self):
        self.reads += 1
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)

    def set(self, now):
        self.now = now


def _item(item_id, marks, rule, topic="algebra"):
    return ExamItem(item_id=item_id, topic=topic, marks=marks, rule=rule)


def _exam(*items):
    return Exam(items=tuple(items))


def _rubric_rule():
    return MarkingRule.rubric(
        (
            RubricCriterion("method", 2),
            RubricCriterion("answer", 2),
            RubricCriterion("presentation", 1),
        )
    )


def _manual_item(item_id="q4", marks=5, topic="proof"):
    return _item(item_id, marks, _rubric_rule(), topic=topic)


def _mixed_exam():
    return _exam(
        _item("q1", 2, MarkingRule.full_credit(), topic="algebra"),
        _item("q2", 2, MarkingRule.penalty("1/2"), topic="algebra"),
        _item("q3", 3, MarkingRule.penalty(1), topic="calculus"),
        _manual_item("q4", 5, topic="proof"),
        _item("q5", 1, MarkingRule.full_credit(), topic="geometry"),
    )


def _mixed_specs():
    return {
        "q1": AnswerSpec("integer", "12"),
        "q2": AnswerSpec("fraction", "3/4"),
        "q3": AnswerSpec("integer", "5"),
        "q5": AnswerSpec("integer", "7"),
    }


def _mixed_answers():
    return {
        "q1": "12",               # verified, full credit
        "q2": "1/3",              # incorrect, -1/2
        "q3": "1e3",              # unverified, never penalised
        "q4": "A written proof.",  # manual rubric, unverified
        # q5 is omitted: unanswered
    }


def _session(exam=None, specs=None, duration=600, clock=None):
    return TimedMockSession(
        exam=exam or _mixed_exam(),
        answer_specs=specs if specs is not None else _mixed_specs(),
        duration_seconds=duration,
        clock=clock or FakeClock(),
    )


# --- initial state / no early score ----------------------------------------

def test_construction_fixes_the_deadline_and_exposes_no_score():
    clock = FakeClock()
    session = _session(duration=600, clock=clock)

    assert session.started_at == START
    assert session.deadline == START + timedelta(seconds=600)
    assert session.duration_seconds == 600
    assert dict(session.answers) == {}
    assert session.receipt is None
    assert session.is_finished is False
    assert not hasattr(session, "score")
    assert not hasattr(session, "hints")
    assert not hasattr(session, "mastery")


def test_saving_and_clearing_never_grade_before_finish(monkeypatch):
    calls = []
    real_grade = timed_mock_module.grade_exam_submission

    def spy(exam, specs, responses):
        calls.append(dict(responses))
        return real_grade(exam, specs, responses)

    monkeypatch.setattr(timed_mock_module, "grade_exam_submission", spy)

    clock = FakeClock()
    session = _session(clock=clock)
    session.save_answer("q1", "12")
    session.save_answer("q1", "13")
    session.clear_answer("q1")
    session.clear_answer("q5")

    assert calls == []
    assert session.receipt is None


# --- editing before the deadline -------------------------------------------

def test_save_change_and_clear_before_the_deadline():
    clock = FakeClock()
    session = _session(duration=60, clock=clock)

    session.save_answer("q1", "12")
    session.save_answer("q1", "99")
    assert dict(session.answers) == {"q1": "99"}

    session.save_answer("q2", "1/4")
    session.clear_answer("q2")
    session.clear_answer("q2")  # clearing an absent draft is a no-op
    assert dict(session.answers) == {"q1": "99"}

    clock.advance(30)
    receipt = session.finish()

    assert receipt.reason == FINISH_SUBMITTED
    assert receipt.elapsed_seconds == 30
    by_id = {item.item_id: item for item in receipt.score.items}
    assert by_id["q1"].status == "incorrect"
    assert by_id["q2"].status == "unanswered"
    assert by_id["q5"].status == "unanswered"


def test_blank_saved_answer_is_graded_as_unanswered():
    clock = FakeClock()
    session = _session(duration=60, clock=clock)
    session.save_answer("q1", "  \n\t ")

    receipt = session.finish()

    assert receipt.score.items[0].status == "unanswered"
    assert receipt.score.awarded_marks == Fraction(0)


def test_edits_one_second_before_the_deadline_are_allowed():
    clock = FakeClock()
    session = _session(duration=60, clock=clock)

    clock.advance(59)
    session.save_answer("q1", "12")
    assert dict(session.answers) == {"q1": "12"}


# --- exact boundary / expiry ------------------------------------------------

def test_exact_deadline_closes_save_and_clear_without_mutation():
    clock = FakeClock()
    session = _session(duration=60, clock=clock)
    clock.advance(59)
    session.save_answer("q1", "12")

    clock.advance(1)  # exactly the deadline
    snapshot = dict(session.answers)

    with pytest.raises(TimedMockStateError):
        session.save_answer("q1", "99")
    with pytest.raises(TimedMockStateError):
        session.clear_answer("q1")

    assert dict(session.answers) == snapshot
    receipt = session.finish()
    assert receipt.reason == FINISH_TIMED_OUT
    assert receipt.elapsed_seconds == 60
    assert receipt.finished_at == START + timedelta(seconds=60)


def test_timeout_after_the_deadline_grades_only_saved_partial_drafts():
    clock = FakeClock()
    session = _session(duration=60, clock=clock)
    session.save_answer("q1", "12")
    session.save_answer("q2", "1/3")

    clock.advance(60 + 600)  # finish many minutes late
    receipt = session.finish()

    assert receipt.reason == FINISH_TIMED_OUT
    assert receipt.timed_out is True
    assert receipt.elapsed_seconds == 60
    assert receipt.finished_at == START + timedelta(seconds=60)
    by_id = {item.item_id: item for item in receipt.score.items}
    assert [by_id[item_id].status for item_id in ("q1", "q2", "q3", "q4", "q5")] == [
        "verified",
        "incorrect",
        "unanswered",
        "unanswered",
        "unanswered",
    ]
    assert [by_id[item_id].awarded_marks for item_id in ("q1", "q2")] == [
        Fraction(2),
        Fraction(-1, 2),
    ]
    assert receipt.score.awarded_marks == Fraction(3, 2)
    assert receipt.score.incorrect_count == 1
    assert receipt.score.unanswered_count == 3


def test_early_submit_and_timeout_are_explicitly_distinguished():
    early_clock = FakeClock()
    early = _session(duration=60, clock=early_clock)
    early_clock.advance(10)
    early_receipt = early.finish()

    timeout_clock = FakeClock()
    timed_out = _session(duration=60, clock=timeout_clock)
    timeout_clock.advance(60)
    timeout_receipt = timed_out.finish()

    assert early_receipt.reason == FINISH_SUBMITTED
    assert early_receipt.timed_out is False
    assert early_receipt.elapsed_seconds == 10

    assert timeout_receipt.reason == FINISH_TIMED_OUT
    assert timeout_receipt.timed_out is True
    assert timeout_receipt.elapsed_seconds == 60


# --- finish uses the real EXAM02 adapter -----------------------------------

def test_mixed_unverified_and_penalty_score_comes_from_exam02():
    clock = FakeClock()
    session = _session(clock=clock)
    for item_id, text in _mixed_answers().items():
        session.save_answer(item_id, text)

    clock.advance(90)
    receipt = session.finish()

    assert type(receipt) is TimedMockReceipt
    assert type(receipt.score) is ExamScore
    assert [item.status for item in receipt.score.items] == [
        "verified",
        "incorrect",
        "unverified",
        "unverified",
        "unanswered",
    ]
    assert [item.awarded_marks for item in receipt.score.items] == [
        Fraction(2),
        Fraction(-1, 2),
        Fraction(0),
        Fraction(0),
        Fraction(0),
    ]
    assert receipt.score.available_marks == Fraction(13)
    assert receipt.score.awarded_marks == Fraction(3, 2)
    assert receipt.score.verified_count == 1
    assert receipt.score.incorrect_count == 1
    assert receipt.score.unanswered_count == 1
    assert receipt.score.unverified_count == 2
    assert receipt.score.unverified_marks == Fraction(8)


def test_manual_rubric_answer_stays_unverified_and_is_never_awarded():
    clock = FakeClock()
    session = _session(clock=clock)
    session.save_answer("q4", "A careful derivation.")

    receipt = session.finish()

    by_id = {item.item_id: item for item in receipt.score.items}
    assert by_id["q4"].status == "unverified"
    assert by_id["q4"].awarded_marks == Fraction(0)
    assert receipt.score.partial_count == 0


# --- invalid answers / item ids --------------------------------------------

@pytest.mark.parametrize(
    "bad",
    [
        {"status": "verified", "marks": 2},
        {"status": "incorrect"},
        ["12"],
        12,
        1.5,
        True,
        None,
        b"12",
    ],
)
def test_non_string_answers_are_rejected_before_mutating(bad):
    session = _session(duration=60, clock=FakeClock())
    session.save_answer("q1", "12")

    with pytest.raises(TimedMockAnswerError):
        session.save_answer("q1", bad)

    assert dict(session.answers) == {"q1": "12"}


def test_oversized_answer_is_rejected_before_mutating():
    session = _session(duration=60, clock=FakeClock())
    session.save_answer("q1", "12")

    with pytest.raises(TimedMockAnswerError):
        session.save_answer("q1", "1" * (MAX_RESPONSE_CHARS + 1))

    assert dict(session.answers) == {"q1": "12"}

    # Exactly the shared bound is accepted at the lifecycle layer; the
    # EXAM02 adapter owns any stricter grading bound.
    session.save_answer("q2", "1" * MAX_RESPONSE_CHARS)
    assert len(session.answers["q2"]) == MAX_RESPONSE_CHARS


def test_unknown_items_are_rejected_without_leaking_trusted_keys():
    specs = {
        "q1": AnswerSpec("integer", "314159265"),
        "q2": AnswerSpec("integer", "271828182"),
    }
    exam = _exam(
        _item("q1", 1, MarkingRule.full_credit()),
        _item("q2", 1, MarkingRule.full_credit()),
    )
    session = _session(exam=exam, specs=specs, duration=60, clock=FakeClock())

    with pytest.raises(TimedMockAnswerError) as excinfo:
        session.save_answer("ghost", "1")
    message = str(excinfo.value)
    assert "314159265" not in message
    assert "271828182" not in message

    with pytest.raises(TimedMockAnswerError):
        session.clear_answer("ghost")
    assert dict(session.answers) == {}


@pytest.mark.parametrize("bad_id", [None, 1, 1.0, True, b"q1", ""])
def test_non_string_or_empty_item_ids_are_rejected(bad_id):
    session = _session(duration=60, clock=FakeClock())

    with pytest.raises(TimedMockAnswerError):
        session.save_answer(bad_id, "12")
    with pytest.raises(TimedMockAnswerError):
        session.clear_answer(bad_id)

    assert dict(session.answers) == {}


# --- idempotent finish ------------------------------------------------------

def test_repeated_finish_returns_the_same_frozen_receipt_without_regrading(
    monkeypatch,
):
    calls = []
    real_grade = timed_mock_module.grade_exam_submission

    def spy(exam, specs, responses):
        calls.append(dict(responses))
        return real_grade(exam, specs, responses)

    monkeypatch.setattr(timed_mock_module, "grade_exam_submission", spy)

    clock = FakeClock()
    session = _session(duration=600, clock=clock)
    session.save_answer("q1", "12")
    clock.advance(30)

    first = session.finish()
    score = first.score
    reads_when_finished = clock.reads

    clock.advance(10 * 60)  # many minutes later
    second = session.finish()
    third = session.finish()

    assert second is first
    assert third is first
    assert second.score is score
    assert calls == [{"q1": "12"}]
    assert clock.reads == reads_when_finished

    with pytest.raises(FrozenInstanceError):
        first.reason = FINISH_TIMED_OUT
    with pytest.raises(FrozenInstanceError):
        score.awarded_marks = Fraction(0)

    with pytest.raises(TimedMockStateError):
        session.save_answer("q2", "3/4")
    with pytest.raises(TimedMockStateError):
        session.clear_answer("q1")
    assert dict(session.answers) == {"q1": "12"}


def test_immediate_repeated_finish_after_timeout_is_the_same_receipt():
    clock = FakeClock()
    session = _session(duration=60, clock=clock)
    clock.advance(60)

    first = session.finish()
    clock.advance(5 * 60)
    second = session.finish()

    assert second is first
    assert second.reason == FINISH_TIMED_OUT
    assert second.finished_at == START + timedelta(seconds=60)


# --- clock safety -----------------------------------------------------------

def test_clock_rollback_is_rejected_and_never_changes_a_draft():
    clock = FakeClock()
    session = _session(duration=60, clock=clock)
    clock.advance(10)
    session.save_answer("q1", "12")

    clock.set(START + timedelta(seconds=5))
    with pytest.raises(TimedMockClockError):
        session.save_answer("q1", "99")
    with pytest.raises(TimedMockClockError):
        session.finish()

    assert dict(session.answers) == {"q1": "12"}
    assert session.receipt is None

    # A recovered clock continues from the last accepted reading.
    clock.set(START + timedelta(seconds=11))
    receipt = session.finish()
    assert receipt.reason == FINISH_SUBMITTED
    assert receipt.elapsed_seconds == 11


def test_rollback_cannot_reopen_an_expired_or_finished_session():
    clock = FakeClock()
    session = _session(duration=60, clock=clock)
    session.save_answer("q1", "12")

    clock.advance(60)  # exactly expired
    with pytest.raises(TimedMockStateError):
        session.save_answer("q1", "99")

    clock.set(START + timedelta(seconds=1))  # faulty rollback
    with pytest.raises(TimedMockError):
        session.save_answer("q1", "99")
    with pytest.raises(TimedMockError):
        session.clear_answer("q1")
    assert dict(session.answers) == {"q1": "12"}

    receipt = session.finish()  # timeout must not depend on the rolled clock
    assert receipt.reason == FINISH_TIMED_OUT
    assert receipt.elapsed_seconds == 60
    assert receipt.score.items[0].status == "verified"

    # A finished session ignores further clock changes entirely.
    clock.set(START - timedelta(days=1))
    assert session.finish() is receipt
    assert dict(session.answers) == {"q1": "12"}


# --- fixed-UTC deadline anchoring across DST -------------------------------

class _SpringForwardTZ(tzinfo):
    """A Europe/London-shaped zone: offset 0, jumping to +1h at 02:00 local.

    Local wall times 01:00-01:59 do not exist; 02:00 local is 01:00 UTC.
    """

    transition = datetime(2026, 3, 29, 2, 0)

    def utcoffset(self, dt):
        if dt is None:
            return timedelta(0)
        if dt.replace(tzinfo=None) >= self.transition:
            return timedelta(hours=1)
        return timedelta(0)

    def dst(self, dt):
        return self.utcoffset(dt)

    def tzname(self, dt):
        return "BST" if self.utcoffset(dt) else "GMT"


SPRING_START_UTC = datetime(2026, 3, 29, 0, 30, tzinfo=UTC)


def _spring_start():
    """00:30 local with utcoffset() == 0, i.e. 00:30 UTC, before the jump."""

    return SPRING_START_UTC.astimezone(_SpringForwardTZ())


def test_spring_forward_reading_is_normalized_to_fixed_utc():
    clock = FakeClock(now=_spring_start())
    session = _session(duration=7200, clock=clock)

    assert session.started_at == SPRING_START_UTC
    assert session.started_at.tzinfo is UTC
    assert session.deadline == datetime(2026, 3, 29, 2, 30, tzinfo=UTC)
    assert session.deadline.tzinfo is UTC
    assert session.deadline - session.started_at == timedelta(seconds=7200)


def test_deadline_is_configured_absolute_seconds_across_spring_forward():
    clock = FakeClock(now=_spring_start())
    session = _session(duration=7200, clock=clock)
    session.save_answer("q1", "12")

    # 01:45 UTC is 02:45 BST on the local wall clock: 75 absolute minutes
    # after the start, still well inside the configured two-hour sitting.
    clock.set(datetime(2026, 3, 29, 1, 45, tzinfo=UTC))
    receipt = session.finish()

    assert receipt.reason == FINISH_SUBMITTED
    assert receipt.elapsed_seconds == 4500
    assert receipt.finished_at == datetime(2026, 3, 29, 1, 45, tzinfo=UTC)


def test_spring_forward_boundary_is_the_exact_configured_deadline():
    clock = FakeClock(now=_spring_start())
    session = _session(duration=7200, clock=clock)

    # 02:29:59 UTC is one absolute second before the fixed deadline.
    clock.set(datetime(2026, 3, 29, 2, 29, 59, tzinfo=UTC))
    session.save_answer("q1", "12")
    assert dict(session.answers) == {"q1": "12"}

    # 02:30 UTC is the exact closed deadline.
    clock.set(datetime(2026, 3, 29, 2, 30, tzinfo=UTC))
    with pytest.raises(TimedMockStateError):
        session.save_answer("q1", "99")

    receipt = session.finish()
    assert receipt.reason == FINISH_TIMED_OUT
    assert receipt.elapsed_seconds == 7200
    assert receipt.finished_at == datetime(2026, 3, 29, 2, 30, tzinfo=UTC)


def test_zero_offset_local_reading_is_normalized_before_storage():
    clock = FakeClock(now=_spring_start())
    session = _session(duration=7200, clock=clock)

    # 00:45 London is still GMT (offset 0) and is accepted, but the receipt
    # must carry the normalized fixed-UTC instant.
    clock.set(datetime(2026, 3, 29, 0, 45, tzinfo=_SpringForwardTZ()))
    session.save_answer("q1", "12")
    receipt = session.finish()

    assert receipt.reason == FINISH_SUBMITTED
    assert receipt.elapsed_seconds == 900
    assert receipt.finished_at == datetime(2026, 3, 29, 0, 45, tzinfo=UTC)
    assert receipt.finished_at.tzinfo is UTC


def _london_tz_or_none():
    try:
        return ZoneInfo("Europe/London")
    except ZoneInfoNotFoundError:
        return None


def test_europe_london_spring_forward_is_anchored_to_utc_when_available():
    london = _london_tz_or_none()
    if london is None:
        pytest.skip("Europe/London tzdata is not installed")

    start = datetime(2026, 3, 29, 0, 30, tzinfo=london)  # GMT
    clock = FakeClock(now=start)
    session = _session(duration=7200, clock=clock)

    assert session.started_at == SPRING_START_UTC
    assert session.started_at.tzinfo is UTC
    assert session.deadline == datetime(2026, 3, 29, 2, 30, tzinfo=UTC)

    clock.set(datetime(2026, 3, 29, 0, 45, tzinfo=london))  # still GMT
    session.save_answer("q1", "12")
    clock.set(datetime(2026, 3, 29, 1, 45, tzinfo=UTC))
    receipt = session.finish()
    assert receipt.reason == FINISH_SUBMITTED
    assert receipt.elapsed_seconds == 4500


# --- trusted snapshots ------------------------------------------------------

def test_caller_owned_specs_and_answers_snapshot_are_isolated():
    specs = {"q1": AnswerSpec("integer", "12")}
    exam = _exam(_item("q1", 2, MarkingRule.full_credit()))
    session = _session(
        exam=exam, specs=specs, duration=60, clock=FakeClock()
    )
    session.save_answer("q1", "12")

    snapshot = session.answers
    with pytest.raises(TypeError):
        snapshot["q1"] = "99"
    assert dict(snapshot) == {"q1": "12"}

    # Mutating the caller-owned mapping after construction is invisible to
    # the private snapshot used for grading.
    specs["q1"] = AnswerSpec("integer", "99")
    specs["ghost"] = AnswerSpec("integer", "7")
    del specs["q1"]

    receipt = session.finish()

    assert [item.status for item in receipt.score.items] == ["verified"]
    assert receipt.score.awarded_marks == Fraction(2)


def test_exam_snapshot_is_private_and_unchanged_by_caller_after_construction():
    exam = _exam(_item("q1", 2, MarkingRule.full_credit()))
    session = _session(
        exam=exam,
        specs={"q1": AnswerSpec("integer", "12")},
        duration=60,
        clock=FakeClock(),
    )
    session.save_answer("q1", "12")

    # The frozen Exam is already immutable; reconstructing the session's own
    # copy also means replacing the caller's tuple cannot affect grading.
    object.__setattr__(exam, "items", (_manual_item("q1"),))

    receipt = session.finish()
    assert receipt.score.items[0].status == "verified"
    assert receipt.score.available_marks == Fraction(2)


# --- trusted exam definition checked before the sitting starts -------------

class _UnreadableClock:
    """A clock that fails the test if construction reads it."""

    def __init__(self):
        self.reads = 0

    def __call__(self):
        self.reads += 1
        raise AssertionError("the clock must not be read")


def _assert_rejected_before_timer(exam, specs):
    clock = _UnreadableClock()
    with pytest.raises(TimedMockConfigError):
        TimedMockSession(
            exam=exam,
            answer_specs=specs,
            duration_seconds=600,
            clock=clock,
        )
    assert clock.reads == 0


def test_missing_auto_answer_key_is_rejected_before_the_timer_starts():
    exam = _exam(_item("q1", 2, MarkingRule.full_credit()))
    _assert_rejected_before_timer(exam, {})


def test_malformed_auto_answer_key_is_rejected_before_the_timer_starts():
    exam = _exam(_item("q1", 2, MarkingRule.full_credit()))
    _assert_rejected_before_timer(
        exam, {"q1": AnswerSpec("integer", "not-a-number")}
    )
    _assert_rejected_before_timer(exam, {"q1": "not-an-answer-spec"})


def test_unknown_answer_key_is_rejected_before_the_timer_starts():
    exam = _exam(_item("q1", 2, MarkingRule.full_credit()))
    _assert_rejected_before_timer(
        exam,
        {
            "q1": AnswerSpec("integer", "12"),
            "ghost": AnswerSpec("integer", "13"),
        },
    )


def test_answer_key_for_a_manual_item_is_rejected_before_the_timer_starts():
    exam = _exam(_manual_item("q4"))
    _assert_rejected_before_timer(exam, {"q4": AnswerSpec("integer", "12")})


def test_valid_definition_is_checked_without_grading_or_producing_a_score(
    monkeypatch,
):
    def bomb(*args, **kwargs):
        raise AssertionError("construction must not grade")

    monkeypatch.setattr(timed_mock_module, "grade_exam_submission", bomb)

    clock = FakeClock()
    session = _session(duration=600, clock=clock)

    assert clock.reads == 1
    assert session.started_at == START
    assert session.receipt is None
    assert not hasattr(session, "score")


def test_manual_only_exam_starts_blank_without_answer_keys():
    clock = FakeClock()
    session = TimedMockSession(
        exam=_exam(_manual_item("q4")),
        answer_specs={},
        duration_seconds=60,
        clock=clock,
    )

    assert clock.reads == 1
    assert dict(session.answers) == {}
    assert session.receipt is None

    session.save_answer("q4", "  \n\t ")
    receipt = session.finish()
    assert receipt.score.items[0].status == "unanswered"
    assert receipt.score.awarded_marks == Fraction(0)


# --- configuration / clock shape -------------------------------------------

@pytest.mark.parametrize("duration", [0, -1, 1.5, True, False, "60", None])
def test_duration_must_be_a_positive_integer(duration):
    with pytest.raises(TimedMockConfigError):
        _session(duration=duration)


def test_duration_outside_datetime_range_is_a_config_error():
    with pytest.raises(TimedMockConfigError):
        _session(duration=10**20)


def test_exam_specs_and_clock_are_validated_at_construction():
    exam = _exam(_item("q1", 1, MarkingRule.full_credit()))
    specs = {"q1": AnswerSpec("integer", "1")}

    with pytest.raises(TimedMockConfigError):
        TimedMockSession("not an exam", specs, 60, FakeClock())
    with pytest.raises(TimedMockConfigError):
        TimedMockSession(exam, ["not", "a", "mapping"], 60, FakeClock())
    with pytest.raises(TimedMockConfigError):
        TimedMockSession(exam, specs, 60, "not callable")


@pytest.mark.parametrize(
    "bad_now",
    [
        START.replace(tzinfo=None),  # naive
        START.astimezone(timezone(timedelta(hours=1))),  # aware, not UTC
        "2026-03-01T09:00:00+00:00",
        1770000000,
        None,
    ],
)
def test_clock_must_return_an_aware_utc_datetime(bad_now):
    with pytest.raises(TimedMockClockError):
        _session(duration=60, clock=lambda: bad_now)


def test_clock_rollback_after_construction_is_rejected_on_the_next_read():
    values = iter(
        [
            START + timedelta(seconds=10),
            START + timedelta(seconds=5),
        ]
    )
    session = TimedMockSession(
        exam=_exam(_item("q1", 1, MarkingRule.full_credit())),
        answer_specs={"q1": AnswerSpec("integer", "1")},
        duration_seconds=60,
        clock=lambda: next(values),
    )

    with pytest.raises(TimedMockClockError):
        session.save_answer("q1", "1")
