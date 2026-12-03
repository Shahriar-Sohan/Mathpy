"""Isolated, mountable HTTP router for timed mock exams (EXAM05).

This module is a thin transport layer. It does not grade, score, verify,
persist or define exam policy: those live in the EXAM01-EXAM04 modules. The
router:

* accepts a **trusted** server-side definition registry/provider; callers
  cannot supply definitions, prompts, answer keys, marking rules or timing;
* mints opaque server-side session ids and keeps the one active sitting in
  this process;
* starts a :class:`~mathmentor.timed_mock.TimedMockSession` from a known
  definition id, accepts raw-text drafts only (no status, score, time or
  assistance fields), and finalises through the existing
  :func:`~mathmentor.mock_archive.save_finished_submission` path;
* lists the trusted registry on ``GET /definitions`` (controller ``list_definitions``)
  as privacy-whitelist metadata only — never a prompt, answer spec, rule,
  draft, grade or mastery field — and as a pure read that starts no sitting
  and touches no archive;
* serves a read-only, bounded, keyset-paginated page of finished sittings
  at ``GET /history`` (controller ``history``) — privacy-whitelist summary
  rows plus ``next_cursor`` only; never a raw answer, key, score, mastery
  or result payload; never starts a sitting and never writes; malformed
  query or a cursor/filter mismatch answers with a generic 422, and a
  storage failure is sanitized server-side;
* snapshots a trusted mapping defensively into an immutable view owned by the
  controller, so start and list agree on the registry captured at build time
  even if the caller mutates its own dict afterwards (callable providers are
  neither snapshottable nor enumerable, so they list as empty +
  ``enumerable: false`` while starting by known id keeps working);
* uses only the caller-supplied SQLite connection factory and never a default
  path, the project store, or a module-level database;
* serialises edits against finalisation with one in-process lock, keeps a
  frozen receipt retryable when the archive write fails, and recovers an
  archived result by session id after a router/process re-creation;
* serves the trusted server-now / remaining-seconds on every start and active
  view, degrading to explicit nulls when the trusted clock cannot be read;
* supports a deadline-conditional finish (``only_if_expired=true``) that
  reads the trusted server clock under the same lock and answers 409 with no
  grading or writes while the sitting is still open; the ordinary manual
  finish is left unchanged, and archive retries stay idempotent.

Hints are off. Pre-finish responses contain prompts, public marking rules,
the fixed deadline, the trusted server time and saved drafts only; they
never contain an ``AnswerSpec``, verifier detail, template, expected value
or score.
"""
from __future__ import annotations

import secrets
import sqlite3
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from fractions import Fraction
from types import MappingProxyType
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .contracts import AnswerSpec
from .exam_scoring import Exam, MarkingRule
from .exam_submission import (
    MAX_RESPONSE_CHARS,
    ExamSubmissionError,
    validate_exam_definition,
)
from .mock_archive import (
    MockArchiveConflictError,
    MockArchiveUsageError,
    get_submission,
    list_history_page,
    save_finished_submission,
)
from .timed_mock import (
    TimedMockAnswerError,
    TimedMockClockError,
    TimedMockError,
    TimedMockSession,
    TimedMockStateError,
)

__all__ = [
    "MAX_DISCLOSURE_CHARS",
    "MAX_ID_CHARS",
    "MAX_PROMPT_CHARS",
    "ORIGIN_OFFICIAL_IMPORT",
    "ORIGIN_ORIGINAL_PRACTICE",
    "MockDefinition",
    "MockDefinitionError",
    "MockPrompt",
    "SESSION_PREFIX",
    "create_mock_router",
]

# --- public bounds ----------------------------------------------------------

MAX_ID_CHARS = 512
MAX_TITLE_CHARS = 200
MAX_PROMPT_CHARS = 4000
MAX_DISCLOSURE_CHARS = 2000
MAX_SOURCE_CHARS = 1000
_MAX_SQLITE_INTEGER = 2**63 - 1
_DEFAULT_HISTORY_LIMIT = 20
_MAX_HISTORY_LIMIT = 100
SESSION_PREFIX = "ms_"
_SECRET_BYTES = 32
_ID_ATTEMPTS = 16
_MAX_BODY_BYTES = 64 * 1024

ORIGIN_ORIGINAL_PRACTICE = "original_practice"
ORIGIN_OFFICIAL_IMPORT = "official_import"
ORIGINS = frozenset({ORIGIN_ORIGINAL_PRACTICE, ORIGIN_OFFICIAL_IMPORT})


class MockDefinitionError(ValueError):
    """A trusted mock definition is missing, malformed or inconsistent."""


def _require_text(value: object, what: str, max_chars: int) -> str:
    if not isinstance(value, str):
        raise MockDefinitionError(f"{what} must be a string")
    if not value.strip():
        raise MockDefinitionError(f"{what} must be a non-empty string")
    if len(value) > max_chars:
        raise MockDefinitionError(f"{what} exceeds {max_chars} characters")
    return value


def _require_int(
    value: object, what: str, *, minimum: int = 0, maximum: int | None = None
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise MockDefinitionError(f"{what} must be an integer >= {minimum}")
    if maximum is not None and value > maximum:
        raise MockDefinitionError(f"{what} must be an integer <= {maximum}")
    return value


@dataclass(frozen=True)
class MockPrompt:
    """One public prompt plus its explicit provenance status.

    ``origin`` is exactly :data:`ORIGIN_ORIGINAL_PRACTICE` (engine-authored
    practice wording) or :data:`ORIGIN_OFFICIAL_IMPORT` (lawfully imported
    official wording). An official import must preserve a non-empty source.
    The prompt text is public; no answer or key is stored here.
    """

    text: str
    origin: str = ORIGIN_ORIGINAL_PRACTICE
    source: str = ""

    def __post_init__(self) -> None:
        _require_text(self.text, "prompt text", MAX_PROMPT_CHARS)
        if not isinstance(self.origin, str) or self.origin not in ORIGINS:
            raise MockDefinitionError(
                f"prompt origin must be one of {sorted(ORIGINS)}"
            )
        if not isinstance(self.source, str):
            raise MockDefinitionError("prompt source must be a string")
        if len(self.source) > MAX_SOURCE_CHARS:
            raise MockDefinitionError(
                f"prompt source exceeds {MAX_SOURCE_CHARS} characters"
            )
        if self.origin == ORIGIN_OFFICIAL_IMPORT and not self.source.strip():
            raise MockDefinitionError(
                "an official imported prompt must preserve its source"
            )


@dataclass(frozen=True)
class MockDefinition:
    """A trusted, versioned mock-exam definition.

    The public part is a title, the curriculum profile id/version, the fixed
    duration, each item's prompt (with explicit original/official status) and
    the partial-syllabus disclosure. The private part is the existing
    :class:`~mathmentor.exam_scoring.Exam` and its
    :class:`~mathmentor.contracts.AnswerSpec` mapping; both are validated with
    the real EXAM02 definition check at construction and snapshotted so a
    caller cannot swap them after the first sitting.
    """

    definition_id: str
    title: str
    profile_id: str
    profile_version: int
    duration_seconds: int
    exam: Exam
    answer_specs: Mapping[str, AnswerSpec]
    prompts: Mapping[str, MockPrompt]
    partial_syllabus: bool
    syllabus_disclosure: str

    def __post_init__(self) -> None:
        _require_text(self.definition_id, "definition_id", MAX_ID_CHARS)
        _require_text(self.title, "title", MAX_TITLE_CHARS)
        _require_text(self.profile_id, "profile_id", MAX_ID_CHARS)
        _require_int(
            self.profile_version,
            "profile_version",
            minimum=1,
            maximum=_MAX_SQLITE_INTEGER,
        )
        _require_int(self.duration_seconds, "duration_seconds", minimum=1)
        if not isinstance(self.exam, Exam):
            raise MockDefinitionError("exam must be an Exam")
        if not isinstance(self.answer_specs, Mapping):
            raise MockDefinitionError("answer_specs must be a mapping")
        if not isinstance(self.prompts, Mapping):
            raise MockDefinitionError("prompts must be a mapping")
        if not isinstance(self.partial_syllabus, bool):
            raise MockDefinitionError("partial_syllabus must be a bool")
        _require_text(
            self.syllabus_disclosure,
            "syllabus_disclosure",
            MAX_DISCLOSURE_CHARS,
        )

        exam_ids = {item.item_id for item in self.exam.items}
        for item_id in self.prompts:
            if not isinstance(item_id, str) or not item_id:
                raise MockDefinitionError(
                    "prompt item ids must be non-empty strings"
                )
        prompt_ids = set(self.prompts)
        if prompt_ids != exam_ids:
            missing = sorted(exam_ids - prompt_ids)
            extra = sorted(prompt_ids - exam_ids)
            raise MockDefinitionError(
                "prompts must cover every exam item exactly once "
                f"(missing={missing!r}, extra={extra!r})"
            )
        for item_id, prompt in self.prompts.items():
            if not isinstance(prompt, MockPrompt):
                raise MockDefinitionError(
                    f"prompt for item {item_id!r} must be a MockPrompt"
                )

        try:
            validate_exam_definition(self.exam, self.answer_specs)
        except ExamSubmissionError as exc:
            raise MockDefinitionError(
                "invalid trusted exam definition or answer key"
            ) from exc

        object.__setattr__(
            self, "answer_specs", MappingProxyType(dict(self.answer_specs))
        )
        object.__setattr__(
            self, "prompts", MappingProxyType(dict(self.prompts))
        )


# --- public serialisation ---------------------------------------------------


def _fraction_text(value: Fraction) -> str:
    return str(value)


def _rule_view(rule: MarkingRule) -> dict[str, Any]:
    if rule.kind == "full_credit":
        return {"kind": "full_credit"}
    if rule.kind == "penalty":
        return {
            "kind": "penalty",
            "penalty_marks": _fraction_text(rule.penalty_marks),
        }
    return {
        "kind": "rubric",
        "criteria": [
            {
                "criterion_id": criterion.criterion_id,
                "marks": _fraction_text(criterion.marks),
                "label": criterion.label,
            }
            for criterion in rule.rubric_criteria
        ],
    }


def _utc_text(value: datetime) -> str:
    return value.isoformat()


def _metadata_view(definition: MockDefinition) -> dict[str, Any]:
    """Privacy-safe, whitelist-only view of one trusted definition.

    Only the public identity/profile/duration/item-count/partial-syllabus
    fields are returned — prompts, prompts/origin/source, item ids and
    item-level content, answer specs, rules, drafts, grades and mastery are
    never exposed here.
    """
    return {
        "definition_id": definition.definition_id,
        "title": definition.title,
        "profile_id": definition.profile_id,
        "profile_version": definition.profile_version,
        "duration_seconds": definition.duration_seconds,
        "item_count": len(definition.exam.items),
        "partial_syllabus": definition.partial_syllabus,
        "syllabus_disclosure": definition.syllabus_disclosure,
    }

# --- request models ---------------------------------------------------------


class _StrictRequest(BaseModel):
    """Every request rejects unknown fields instead of silently ignoring them.

    This is what makes client-supplied time/score/key/assistance data a 422
    rather than an accepted-but-ignored field.
    """

    model_config = ConfigDict(extra="forbid", strict=True)


class _StartRequest(_StrictRequest):
    definition_id: str = Field(min_length=1, max_length=MAX_ID_CHARS)


class _DraftRequest(_StrictRequest):
    text: str = Field(max_length=MAX_RESPONSE_CHARS)


class _FinishRequest(_StrictRequest):
    """The only optional finish field.

    ``only_if_expired`` asks the server to finalise the sitting only when the
    trusted server clock has already reached the deadline. It is the
    deadline-conditional path the client uses for automatic expiry: while the
    sitting is still open the server answers 409 without grading or writing
    anything. An omitted body keeps the ordinary early manual submit.
    """

    only_if_expired: bool = False


SessionId = Annotated[str, Path(min_length=1, max_length=MAX_ID_CHARS)]
ItemId = Annotated[str, Path(min_length=1, max_length=MAX_ID_CHARS)]


# --- controller state -------------------------------------------------------


@dataclass
class _Sitting:
    session_id: str
    definition: MockDefinition
    session: TimedMockSession
    archived: dict[str, Any] | None = None


class _ControllerError(Exception):
    status_code = 500
    detail = "internal mock exam error"

    def __init__(self, detail: str | None = None) -> None:
        if detail is not None:
            self.detail = detail
        super().__init__(self.detail)


class _UnknownDefinition(_ControllerError):
    status_code = 404


class _UnknownSession(_ControllerError):
    status_code = 404


class _NoActiveSession(_ControllerError):
    status_code = 404


class _SessionConflict(_ControllerError):
    status_code = 409


class _ResultNotReady(_ControllerError):
    status_code = 409


class _InvalidDraft(_ControllerError):
    status_code = 422


class _ArchiveConflict(_ControllerError):
    status_code = 409


class _ArchiveUnavailable(_ControllerError):
    status_code = 503

class _SittingStillOpen(_ControllerError):
    """The conditional deadline finish was asked while the sitting is still open.

    Answered with HTTP 409 and no grading or writes. The ordinary
    manual finish deliberately does not raise this: it is the
    unconditional path.
    """

    status_code = 409
    detail = "the sitting is still open"


class _InvalidHistoryRequest(_ControllerError):
    status_code = 422


class _InternalFailure(_ControllerError):
    status_code = 500


def _parse_history_limit(value: object) -> int:
    """Parse the optional page size; default when omitted.

    Anything that is not a strict integer in 1..100 fails closed with a
    generic, content-free 422.
    """
    if value is None:
        return _DEFAULT_HISTORY_LIMIT
    if not isinstance(value, str) or not value.strip():
        raise _InvalidHistoryRequest("invalid history request")
    try:
        parsed = int(value)
    except ValueError:
        raise _InvalidHistoryRequest("invalid history request") from None
    if not 1 <= parsed <= _MAX_HISTORY_LIMIT:
        raise _InvalidHistoryRequest("invalid history request")
    return parsed


def _parse_history_version(value: object) -> int | None:
    """Parse the optional profile version; None when omitted.

    Anything that is not a strict positive integer within the SQLite
    range fails closed with a generic, content-free 422.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise _InvalidHistoryRequest("invalid history request")
    try:
        parsed = int(value)
    except ValueError:
        raise _InvalidHistoryRequest("invalid history request") from None
    if not 1 <= parsed <= _MAX_SQLITE_INTEGER:
        raise _InvalidHistoryRequest("invalid history request")
    return parsed


class _Controller:
    """One local, single-learner, single-process active sitting."""

    def __init__(
        self,
        definitions: Mapping[str, MockDefinition]
        | Callable[[str], MockDefinition | None],
        clock: Callable[[], datetime],
        connection_factory: Callable[[], object],
    ) -> None:
        # A trusted mapping is snapshotted defensively at build time so the
        # controller owns an immutable view of the registry; a caller
        # mutating its own dict afterwards cannot shrink what start/list
        # agree on. A callable provider cannot be snapshotted or enumerated;
        # it is consulted per start exactly as before.
        if isinstance(definitions, Mapping):
            self._mapping = MappingProxyType(dict(definitions))
            self._callable: Callable[[str], MockDefinition | None] | None = None
        else:
            self._mapping = None
            self._callable = definitions
        self._clock = clock
        self._connection_factory = connection_factory
        self._lock = threading.RLock()
        self._sittings: dict[str, _Sitting] = {}
        self._active_id: str | None = None

    # --- database resource lifecycle ------------------------------------

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """Open one caller-factory resource and always release it.

        The factory may return a fresh ``sqlite3.Connection`` (closed here) or
        a context manager (entered/exited here). A shared connection is never
        cached by this module.
        """
        resource = self._connection_factory()
        if isinstance(resource, sqlite3.Connection):
            try:
                yield resource
            finally:
                resource.close()
            return

        enter = getattr(resource, "__enter__", None)
        exit_ = getattr(resource, "__exit__", None)
        if not callable(enter) or not callable(exit_):
            raise TypeError(
                "connection_factory must return a sqlite3.Connection or "
                "a context manager"
            )
        with resource as conn:  # type: ignore[union-attr]
            yield conn

    def _archived(self, session_id: str) -> dict[str, Any] | None:
        try:
            with self._db() as conn:
                return get_submission(conn, session_id)
        except Exception as exc:
            raise _ArchiveUnavailable(
                "could not read the mock archive"
            ) from exc

    # --- definition lookup / identity -----------------------------------

    def _lookup(self, definition_id: str) -> MockDefinition | None:
        if self._callable is not None:
            found = self._callable(definition_id)
        else:
            assert self._mapping is not None
            found = self._mapping.get(definition_id)
        if found is None:
            return None
        if not isinstance(found, MockDefinition):
            raise MockDefinitionError(
                "definition provider returned an invalid definition"
            )
        if found.definition_id != definition_id:
            raise MockDefinitionError(
                "definition provider returned a definition with a different id"
            )
        return found

    def _mint_session_id(self) -> str:
        for _ in range(_ID_ATTEMPTS):
            candidate = f"{SESSION_PREFIX}{secrets.token_urlsafe(_SECRET_BYTES)}"
            if candidate not in self._sittings:
                return candidate
        raise MockDefinitionError("could not mint a unique mock session id")

    def list_definitions(self) -> dict[str, Any]:
        """Return the privacy-whitelist metadata for the trusted registry.

        Pure read: it never starts a sitting, never opens the archive and
        never grants mastery. A callable provider cannot be enumerated, so it
        answers with an empty item list and ``enumerable: False``; starting
        by a known id still works through the provider.
        """
        if self._callable is not None:
            return {"items": [], "enumerable": False}
        assert self._mapping is not None
        items = [
            _metadata_view(self._mapping[definition_id])
            for definition_id in sorted(self._mapping)
        ]
        return {"items": items, "enumerable": True}

    # --- trusted server time ──────────────────────────────────────────────

    def _trusted_server_now(self):
        """One trusted clock reading or ``None`` when it cannot be used.

        Never raises: a bad trusted clock degrades the view to explicit nulls
        instead of a 500 or a fabricated timestamp. The caller treats a None
        value as "time unavailable" and must not derive expiry or remaining
        time from the client clock.
        """
        try:
            now = self._clock()
            if not isinstance(now, datetime):
                return None
            offset = now.utcoffset()
            if offset is None or offset != timedelta(0):
                return None
            return now.astimezone(timezone.utc)
        except Exception:
            return None

    def _remaining_seconds(self, sitting: _Sitting, now) -> int | None:
        """Whole seconds until the deadline, trusted; ``None`` if unknown."""
        if now is None:
            return None
        try:
            remaining = (sitting.session.deadline - now).total_seconds()
        except Exception:
            return None
        if remaining < 0:
            return 0
        return int(remaining)

    # --- views ────────────────────────────────────────────────────────--

    def _active_view(self, sitting: _Sitting) -> dict[str, Any]:
        session = sitting.session
        definition = sitting.definition
        drafts = dict(session.answers)
        items = []
        for item in definition.exam.items:
            prompt = definition.prompts[item.item_id]
            items.append(
                {
                    "item_id": item.item_id,
                    "topic": item.topic,
                    "prompt": prompt.text,
                    "origin": prompt.origin,
                    "source": prompt.source or None,
                    "marks": _fraction_text(item.marks),
                    "rule": _rule_view(item.rule),
                    "draft": drafts.get(item.item_id),
                }
            )
        server_now = self._trusted_server_now()
        return {
            "session_id": sitting.session_id,
            "status": "active",
            "definition_id": definition.definition_id,
            "definition": {
                "id": definition.definition_id,
                "title": definition.title,
                "profile": {
                    "id": definition.profile_id,
                    "version": definition.profile_version,
                },
                "duration_seconds": definition.duration_seconds,
                "partial_syllabus": definition.partial_syllabus,
                "syllabus_disclosure": definition.syllabus_disclosure,
            },
            "started_at": _utc_text(session.started_at),
            "deadline": _utc_text(session.deadline),
            "hints": "off",
            "server_now": _utc_text(server_now) if server_now is not None else None,
            "remaining_seconds": self._remaining_seconds(sitting, server_now),
            "items": items,
            "drafts": drafts,
        }

    # --- public controller operations -----------------------------------

    def start(self, definition_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                definition = self._lookup(definition_id)
            except Exception as exc:
                raise _InternalFailure(
                    "could not load the mock definition"
                ) from exc
            if definition is None:
                raise _UnknownDefinition(
                    f"unknown mock definition {definition_id!r}"
                )

            if self._active_id is not None:
                current = self._sittings.get(self._active_id)
                if current is not None and current.archived is None:
                    raise _SessionConflict("a mock session is already active")
                self._active_id = None

            try:
                session = TimedMockSession(
                    definition.exam,
                    definition.answer_specs,
                    definition.duration_seconds,
                    self._clock,
                )
            except TimedMockError as exc:
                raise _InternalFailure(
                    "could not start the trusted mock definition"
                ) from exc
            except Exception as exc:
                # Defensive transport guard: a trusted-clock/provider fault
                # must never become an HTTP traceback.
                raise _InternalFailure(
                    "could not start the trusted mock definition"
                ) from exc

            try:
                session_id = self._mint_session_id()
            except MockDefinitionError as exc:
                raise _InternalFailure() from exc

            sitting = _Sitting(
                session_id=session_id,
                definition=definition,
                session=session,
            )
            self._sittings[session_id] = sitting
            self._active_id = session_id
            return self._active_view(sitting)

    def active(self) -> dict[str, Any]:
        with self._lock:
            if self._active_id is None:
                raise _NoActiveSession("no active mock session")
            sitting = self._sittings.get(self._active_id)
            if sitting is None or sitting.archived is not None:
                raise _NoActiveSession("no active mock session")
            if sitting.session.is_finished:
                raise _SessionConflict(
                    "the mock session is finished; retry finish"
                )
            return self._active_view(sitting)

    def save(self, session_id: str, item_id: str, text: str) -> dict[str, Any]:
        with self._lock:
            sitting = self._sittings.get(session_id)
            if sitting is None:
                if self._archived(session_id) is not None:
                    raise _SessionConflict(
                        "the mock session is already finished"
                    )
                raise _UnknownSession(f"unknown mock session {session_id!r}")
            try:
                sitting.session.save_answer(item_id, text)
            except TimedMockStateError as exc:
                raise _SessionConflict(
                    "the mock session is not open for edits"
                ) from exc
            except TimedMockAnswerError as exc:
                raise _InvalidDraft(str(exc)) from exc
            except TimedMockClockError as exc:
                raise _InternalFailure("the mock clock is invalid") from exc
            return self._active_view(sitting)

    def clear(self, session_id: str, item_id: str) -> dict[str, Any]:
        with self._lock:
            sitting = self._sittings.get(session_id)
            if sitting is None:
                if self._archived(session_id) is not None:
                    raise _SessionConflict(
                        "the mock session is already finished"
                    )
                raise _UnknownSession(f"unknown mock session {session_id!r}")
            try:
                sitting.session.clear_answer(item_id)
            except TimedMockStateError as exc:
                raise _SessionConflict(
                    "the mock session is not open for edits"
                ) from exc
            except TimedMockAnswerError as exc:
                raise _InvalidDraft(str(exc)) from exc
            except TimedMockClockError as exc:
                raise _InternalFailure("the mock clock is invalid") from exc
            return self._active_view(sitting)

    def finish(
        self,
        session_id: str,
        *,
        only_if_expired: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            sitting = self._sittings.get(session_id)
            if sitting is None:
                # Idempotent retry path: a sitting whose archive entry exists
                # returns the same stored result; nothing is re-graded.
                stored = self._archived(session_id)
                if stored is None:
                    raise _UnknownSession(
                        f"unknown mock session {session_id!r}"
                    )
                return stored

            if sitting.archived is not None:
                # Idempotent retry: archived results are returned as-is.
                return sitting.archived

            if only_if_expired and sitting.session.receipt is None:
                # Deadline-conditional path: the trusted server clock is read
                # under the same lock before any grading or archive write.
                # While the sitting is still open the answer is 409 with no
                # side effects; the caller refreshes and retries.
                now = self._trusted_server_now()
                if now is None:
                    raise _InternalFailure(
                        "could not read the trusted server clock"
                    )
                if now < sitting.session.deadline:
                    raise _SittingStillOpen(
                        "the sitting is still open"
                    )

            try:
                sitting.session.finish()
            except (TimedMockError, ExamSubmissionError) as exc:
                raise _InternalFailure(
                    "could not finalise the mock session"
                ) from exc
            except Exception as exc:
                raise _InternalFailure(
                    "could not finalise the mock session"
                ) from exc

            try:
                with self._db() as conn:
                    stored = save_finished_submission(
                        conn,
                        sitting.session,
                        submission_id=sitting.session_id,
                        profile_id=sitting.definition.profile_id,
                        profile_version=sitting.definition.profile_version,
                    )
            except MockArchiveConflictError as exc:
                raise _ArchiveConflict(
                    "the mock result conflicts with an existing archive entry"
                ) from exc
            except _ControllerError:
                raise
            except Exception as exc:
                raise _ArchiveUnavailable(
                    "could not archive the mock result; retry finish"
                ) from exc

            sitting.archived = stored
            if self._active_id == session_id:
                self._active_id = None
            return stored

    def result(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sitting = self._sittings.get(session_id)
            if sitting is not None:
                if sitting.archived is not None:
                    return sitting.archived
                raise _ResultNotReady(
                    "the mock result is not archived yet"
                )

            stored = self._archived(session_id)
            if stored is not None:
                return stored
            raise _UnknownSession(f"unknown mock session {session_id!r}")

    def history(
        self,
        *,
        limit: object,
        cursor: object,
        profile_id: object,
        profile_version: object,
    ) -> dict[str, Any]:
        """Return one bounded page of privacy-safe history summaries.

        Pure read: never starts a sitting, never writes to the archive,
        never caches the connection (the connection is released by the
        ``_db()`` block even on error) and never touches sitting state.
        Only the existing ``list_history_page`` summary fields and
        ``next_cursor`` are returned - no raw answers, keys, scores or
        mastery data.
        """
        parsed_limit = _parse_history_limit(limit)
        parsed_version = _parse_history_version(profile_version)
        try:
            with self._db() as conn:
                return list_history_page(
                    conn,
                    limit=parsed_limit,
                    cursor=cursor,
                    profile_id=profile_id,
                    profile_version=parsed_version,
                )
        except MockArchiveUsageError as exc:
            raise _InvalidHistoryRequest("invalid history request") from exc
        except Exception as exc:
            raise _ArchiveUnavailable("could not read the mock history") from exc


# --- router factory ---------------------------------------------------------


def _validate_registry(
    definitions: Mapping[str, MockDefinition]
    | Callable[[str], MockDefinition | None],
) -> None:
    if isinstance(definitions, Mapping):
        for key, definition in definitions.items():
            if not isinstance(key, str) or not key:
                raise MockDefinitionError(
                    "definition registry keys must be non-empty strings"
                )
            if not isinstance(definition, MockDefinition):
                raise MockDefinitionError(
                    f"definition {key!r} is not a MockDefinition"
                )
            if definition.definition_id != key:
                raise MockDefinitionError(
                    f"definition key {key!r} does not match its id "
                    f"{definition.definition_id!r}"
                )
        return
    if not callable(definitions):
        raise MockDefinitionError(
            "definitions must be a mapping or a callable provider"
        )


def _error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": detail})


def create_mock_router(
    definitions: Mapping[str, MockDefinition]
    | Callable[[str], MockDefinition | None],
    clock: Callable[[], datetime],
    connection_factory: Callable[[], object],
    *,
    prefix: str = "",
) -> APIRouter:
    """Build an independent FastAPI router for one local mock controller.

    ``definitions`` is trusted server configuration: a mapping keyed by
    definition id or a callable returning one definition or ``None`` for an
    unknown id. It is never populated from a request. ``clock`` must return
    aware UTC datetimes. ``connection_factory`` supplies one fresh SQLite
    connection (or a context manager yielding one) per operation; this module
    never opens a database itself and never keeps a connection or default
    path.

    The router is intentionally not mounted in the production app here. Mount
    it with ``app.include_router(router, prefix=...)``.
    """
    if not callable(clock):
        raise MockDefinitionError("clock must be callable")
    if not callable(connection_factory):
        raise MockDefinitionError("connection_factory must be callable")
    if not isinstance(prefix, str):
        raise MockDefinitionError("prefix must be a string")
    if prefix and (not prefix.startswith("/") or prefix.endswith("/")):
        raise MockDefinitionError(
            "prefix must start with '/' and must not end with '/'"
        )
    _validate_registry(definitions)

    controller = _Controller(definitions, clock, connection_factory)
    router = APIRouter(
        prefix=prefix,
        tags=["mock-exams"],
        max_body_size=_MAX_BODY_BYTES,  # pyright: ignore[reportCallIssue]
    )

    @router.get("/definitions")
    def list_definitions():
        try:
            return controller.list_definitions()
        except Exception:
            return _error(500, "internal mock exam error")

    @router.post("/sessions", status_code=201)
    def start_sitting(body: _StartRequest):
        try:
            return controller.start(body.definition_id)
        except _ControllerError as exc:
            return _error(exc.status_code, exc.detail)
        except Exception:
            return _error(500, "internal mock exam error")

    @router.get("/sessions/active")
    def read_active():
        try:
            return controller.active()
        except _ControllerError as exc:
            return _error(exc.status_code, exc.detail)
        except Exception:
            return _error(500, "internal mock exam error")

    @router.put("/sessions/{session_id}/answers/{item_id}")
    def save_draft(
        session_id: SessionId,
        item_id: ItemId,
        body: _DraftRequest,
    ):
        try:
            return controller.save(session_id, item_id, body.text)
        except _ControllerError as exc:
            return _error(exc.status_code, exc.detail)
        except Exception:
            return _error(500, "internal mock exam error")

    @router.delete("/sessions/{session_id}/answers/{item_id}")
    def clear_draft(session_id: SessionId, item_id: ItemId):
        try:
            return controller.clear(session_id, item_id)
        except _ControllerError as exc:
            return _error(exc.status_code, exc.detail)
        except Exception:
            return _error(500, "internal mock exam error")

    @router.post("/sessions/{session_id}/finish")
    def finish_sitting(
        session_id: SessionId,
        body: _FinishRequest | None = None,
    ):
        try:
            return controller.finish(
                session_id,
                only_if_expired=body.only_if_expired if body is not None else False,
            )
        except _ControllerError as exc:
            return _error(exc.status_code, exc.detail)
        except Exception:
            return _error(500, "internal mock exam error")

    @router.get("/sessions/{session_id}/result")
    def read_result(session_id: SessionId):
        try:
            return controller.result(session_id)
        except _ControllerError as exc:
            return _error(exc.status_code, exc.detail)
        except Exception:
            return _error(500, "internal mock exam error")

    @router.get("/history")
    def read_history(
        limit: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        profile_id: str | None = Query(default=None),
        profile_version: str | None = Query(default=None),
    ):
        try:
            return controller.history(
                limit=limit,
                cursor=cursor,
                profile_id=profile_id,
                profile_version=profile_version,
            )
        except _ControllerError as exc:
            return _error(exc.status_code, exc.detail)
        except Exception:
            return _error(500, "internal mock exam error")

    return router
