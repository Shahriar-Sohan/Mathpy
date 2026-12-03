"""In-memory timed mock-exam session lifecycle (EXAM03).

One :class:`TimedMockSession` owns one exam sitting in one process. The caller
supplies a trusted clock (aware UTC) and a positive integer duration; the
session derives one fixed deadline at construction and accepts no client
clock, marks, statuses or score.

Construction
------------
The private exam and answer-key snapshot is validated with the shared
:func:`mathmentor.exam_submission.validate_exam_definition` before the first
clock reading. A missing, unknown, manual or malformed key is a
:class:`TimedMockConfigError` and no sitting starts. Validation never grades a
dummy response and no score exists at construction.

Editing
-------
``save_answer`` and ``clear_answer`` accept only a known exam item id and only
before the deadline. The exact deadline instant is closed. A raw answer must
be a ``str`` no longer than the shared ``MAX_RESPONSE_CHARS`` bound; type and
size are checked before the draft mapping is touched.

Finalisation
------------
``finish`` is the one explicit finalisation call. Called before the deadline
it records ``FINISH_SUBMITTED``; at or after the deadline it records
``FINISH_TIMED_OUT``. It snapshots the saved drafts once and delegates grading
to :func:`mathmentor.exam_submission.grade_exam_submission` — no verification,
marking arithmetic or aggregation is duplicated here, and no score exists
before this call. The first successful finish freezes a
:class:`TimedMockReceipt`; every later call returns that same object without
reading the clock or re-grading.

Clock and lifetime
------------------
The injected clock must return timezone-aware ``datetime`` values whose UTC
offset is zero at the reading instant. Every accepted reading is normalized
to :data:`datetime.timezone.utc` before it is compared, used in deadline
arithmetic or stored, so a ``tzinfo`` that later changes offset (a DST zone)
cannot move a deadline. The clock must never move backwards while the session
is open. Once a reading reaches the deadline the session is latched as
expired: edits stay closed even if a faulty clock later moves backwards, and
``finish`` finalises as a timeout. A finished session ignores the clock
entirely.

Out of scope (separate contracts): persistence, concurrency/thread safety,
background expiry, hints, mastery and any client-facing transport. This module
touches no storage and no network.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import MappingProxyType

from .contracts import AnswerSpec
from .exam_scoring import Exam, ExamScore
from .exam_submission import (
    MAX_RESPONSE_CHARS,
    ExamSubmissionError,
    grade_exam_submission,
    validate_exam_definition,
)

__all__ = [
    "FINISH_SUBMITTED",
    "FINISH_TIMED_OUT",
    "TimedMockAnswerError",
    "TimedMockClockError",
    "TimedMockConfigError",
    "TimedMockError",
    "TimedMockReceipt",
    "TimedMockSession",
    "TimedMockStateError",
]

#: ``finish`` was called before the fixed deadline (an early manual submit).
FINISH_SUBMITTED = "submitted"

#: ``finish`` was called at/after the fixed deadline, or the session had
#: already been observed as expired.
FINISH_TIMED_OUT = "timed_out"

_UTC_OFFSET = timedelta(0)


class TimedMockError(ValueError):
    """Base error for timed-mock configuration and lifecycle misuse."""


class TimedMockConfigError(TimedMockError):
    """The exam, answer keys, duration or clock cannot start a session."""


class TimedMockClockError(TimedMockError):
    """The injected clock is naive, non-UTC, non-datetime or moved backwards."""


class TimedMockStateError(TimedMockError):
    """An edit was attempted after the deadline or after finalisation."""


class TimedMockAnswerError(TimedMockError):
    """An item id or raw answer value is invalid.

    Messages never enumerate trusted exam ids or answer-key values.
    """


@dataclass(frozen=True)
class TimedMockReceipt:
    """The frozen result of one successful finalisation.

    ``reason`` is exactly :data:`FINISH_SUBMITTED` or
    :data:`FINISH_TIMED_OUT`. ``finished_at`` is the submit instant, or the
    deadline for a timeout. ``elapsed_seconds`` is whole seconds, capped at
    the configured duration.
    """

    reason: str
    started_at: datetime
    deadline: datetime
    finished_at: datetime
    elapsed_seconds: int
    score: ExamScore

    @property
    def timed_out(self) -> bool:
        """True when the sitting ended by deadline rather than manual submit."""
        return self.reason == FINISH_TIMED_OUT


class TimedMockSession:
    """A single in-memory timed sitting over one immutable exam snapshot.

    Constructing the object starts the sitting only after the private exam and
    key snapshot pass the shared trusted-definition check: the clock is read
    once and the deadline is fixed. There is no pause, resume, scheduler or
    second session.
    """

    def __init__(
        self,
        exam: Exam,
        answer_specs: Mapping[str, AnswerSpec],
        duration_seconds: int,
        clock: Callable[[], datetime],
    ) -> None:
        if not isinstance(exam, Exam):
            raise TimedMockConfigError("exam must be an Exam")
        if not isinstance(answer_specs, Mapping):
            raise TimedMockConfigError("answer_specs must be a mapping")
        if isinstance(duration_seconds, bool) or not isinstance(
            duration_seconds, int
        ):
            raise TimedMockConfigError(
                "duration_seconds must be a positive integer"
            )
        if duration_seconds <= 0:
            raise TimedMockConfigError(
                "duration_seconds must be a positive integer"
            )
        if not callable(clock):
            raise TimedMockConfigError("clock must be callable")

        try:
            duration = timedelta(seconds=duration_seconds)
        except OverflowError as exc:
            raise TimedMockConfigError(
                "duration_seconds is outside the supported range"
            ) from exc

        # Private snapshots: neither the exam container nor the caller-owned
        # key mapping can change this sitting after construction.
        self._exam = Exam(tuple(exam.items))
        self._exam_ids = frozenset(item.item_id for item in self._exam.items)
        self._answer_specs: Mapping[str, AnswerSpec] = MappingProxyType(
            dict(answer_specs)
        )
        self._duration_seconds = duration_seconds
        self._clock = clock
        self._answers: dict[str, str] = {}
        self._last_now: datetime | None = None
        self._receipt: TimedMockReceipt | None = None
        self._expired = False

        # Refuse to start a sitting on an ungradeable definition. The shared
        # EXAM02 definition check runs on the private snapshot before the
        # first clock reading; no dummy response is graded and no score is
        # produced here.
        try:
            validate_exam_definition(self._exam, self._answer_specs)
        except ExamSubmissionError as exc:
            raise TimedMockConfigError(
                f"invalid trusted exam definition: {exc}"
            ) from exc

        self._started_at = self._read_clock()
        try:
            self._deadline = self._started_at + duration
        except OverflowError as exc:
            raise TimedMockConfigError(
                "duration_seconds is outside the supported range"
            ) from exc

    # --- public read-only state -------------------------------------------

    @property
    def started_at(self) -> datetime:
        return self._started_at

    @property
    def deadline(self) -> datetime:
        return self._deadline

    @property
    def duration_seconds(self) -> int:
        return self._duration_seconds

    @property
    def answers(self) -> Mapping[str, str]:
        """A read-only snapshot of the currently saved raw drafts."""
        return MappingProxyType(dict(self._answers))

    @property
    def receipt(self) -> TimedMockReceipt | None:
        """The frozen receipt once finished; ``None`` before finalisation."""
        return self._receipt

    @property
    def is_finished(self) -> bool:
        return self._receipt is not None

    # --- editing ----------------------------------------------------------

    def save_answer(self, item_id: str, text: str) -> None:
        """Save, change or replace one raw draft before the deadline.

        A later save for the same known item replaces the earlier text. Blank
        text is accepted as a raw value and is graded as ``unanswered`` by the
        shared adapter. ``None`` is returned: no score or status is exposed.
        """
        item_id = self._editable_item(item_id)
        if not isinstance(text, str):
            raise TimedMockAnswerError("answer must be a raw string")
        if len(text) > MAX_RESPONSE_CHARS:
            raise TimedMockAnswerError(
                f"answer exceeds {MAX_RESPONSE_CHARS} characters"
            )
        self._answers[item_id] = text

    def clear_answer(self, item_id: str) -> None:
        """Clear one known item's draft before the deadline.

        Clearing an item with no saved draft is a no-op. The item stays
        unanswered at finalisation.
        """
        item_id = self._editable_item(item_id)
        self._answers.pop(item_id, None)

    # --- finalisation -----------------------------------------------------

    def finish(self) -> TimedMockReceipt:
        """Finalise once and return the frozen receipt.

        The first call grades only the drafts saved so far through the real
        :func:`grade_exam_submission` adapter. Repeated calls return the same
        receipt object even if the clock later moves by minutes; they never
        re-grade or mutate session state.

        The trusted definition is validated at construction; the adapter
        revalidates it defensively here and any ``ExamSubmissionError`` is
        raised instead of freezing a receipt.
        """
        if self._receipt is not None:
            return self._receipt

        if self._expired:
            return self._finalise(
                FINISH_TIMED_OUT,
                self._deadline,
                self._duration_seconds,
            )

        now = self._read_clock()
        if now >= self._deadline:
            self._expired = True
            return self._finalise(
                FINISH_TIMED_OUT,
                self._deadline,
                self._duration_seconds,
            )

        elapsed = int((now - self._started_at).total_seconds())
        return self._finalise(FINISH_SUBMITTED, now, elapsed)

    # --- internals --------------------------------------------------------

    def _read_clock(self) -> datetime:
        now = self._clock()
        if not isinstance(now, datetime):
            raise TimedMockClockError("clock must return a datetime")
        try:
            offset = now.utcoffset()
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimedMockClockError(
                "clock must return an aware UTC datetime"
            ) from exc
        if now.tzinfo is None or offset != _UTC_OFFSET:
            raise TimedMockClockError(
                "clock must return an aware UTC datetime"
            )

        # A zero offset right now does not mean a fixed offset: a DST-aware
        # tzinfo can change behaviour later. Normalize every accepted reading
        # to timezone.utc before it is compared, used in deadline arithmetic
        # or stored, so the deadline stays an absolute instant.
        try:
            now = now.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError) as exc:
            raise TimedMockClockError(
                "clock must return an aware UTC datetime"
            ) from exc

        if self._last_now is not None and now < self._last_now:
            raise TimedMockClockError("clock moved backwards")
        self._last_now = now
        return now

    def _require_open(self) -> None:
        if self._receipt is not None:
            raise TimedMockStateError("the timed mock is already finished")
        if self._expired:
            raise TimedMockStateError("the timed mock has ended")

    def _editable_item(self, item_id: object) -> str:
        self._require_open()
        now = self._read_clock()
        if now >= self._deadline:
            self._expired = True
            raise TimedMockStateError("the timed mock has ended")
        if not isinstance(item_id, str) or not item_id:
            raise TimedMockAnswerError("item id must be a non-empty string")
        if item_id not in self._exam_ids:
            raise TimedMockAnswerError(f"unknown exam item {item_id!r}")
        return item_id

    def _finalise(
        self,
        reason: str,
        finished_at: datetime,
        elapsed_seconds: int,
    ) -> TimedMockReceipt:
        # Exactly one grading path: the shared raw-response adapter owns all
        # verification, marking rules and aggregation. Only saved drafts are
        # supplied; ``finish`` accepts no caller values.
        score = grade_exam_submission(
            self._exam,
            self._answer_specs,
            dict(self._answers),
        )
        receipt = TimedMockReceipt(
            reason=reason,
            started_at=self._started_at,
            deadline=self._deadline,
            finished_at=finished_at,
            elapsed_seconds=elapsed_seconds,
            score=score,
        )
        self._receipt = receipt
        self._expired = True
        return receipt
