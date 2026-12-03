"""Durable journal of finished timed mock submissions (EXAM04).

Only a *finished* :class:`~mathmentor.timed_mock.TimedMockSession` is
archived. The caller supplies the explicit submission identity (a unique
``submission_id`` plus the curriculum ``profile_id`` / ``profile_version``);
this module snapshots the session's saved raw answers and its frozen
:class:`~mathmentor.timed_mock.TimedMockReceipt` (reason, UTC timing and the
exact item/topic score). Private answer keys and ``AnswerSpec`` objects are
never accepted or stored.

Storage handle and transaction ownership
-----------------------------------------
The caller owns one open ``sqlite3.Connection``. This module never opens a
database, never chooses a path or default location, never imports the store,
never changes the connection's isolation level and never closes it.

Every save runs inside a uniquely named SQLite ``SAVEPOINT``. A successful
save releases that savepoint; a failed save rolls back to it and re-raises.
This module never invokes the connection's commit or rollback methods. When
the caller already has a transaction open, the archive write joins it and
becomes durable only when the caller commits; a caller rollback also rolls
the archive write back. When no caller transaction is open, releasing the
outermost savepoint commits only this module's statements. Reads are plain
``SELECT`` statements.

Schema isolation
----------------
The namespaced tables ``mathmentor_mock_archive_meta`` (holding
``schema_version``) and ``mathmentor_mock_archive_submissions`` are the whole
schema. The global SQLite ``user_version`` pragma, any ``schema_migrations``
table and all unrelated tables are left untouched. An absent journal schema
reads as empty; a partial, unversioned, malformed or newer schema raises
:class:`MockArchiveSchemaError`.

Read model
----------
Reads return the same versioned, JSON-safe mapping stored on disk. All marks
are canonical exact rational strings (for example ``"5/3"``), timestamps are
fixed-format UTC strings, and item statuses ``unverified`` (unknown) and
``unanswered`` stay distinct. A saved blank draft remains ``""`` in
``answers``; a never-saved item is simply absent.

Idempotency
-----------
Saving the same ``submission_id`` with the same canonical payload returns the
stored read model without writing. Reusing an id with any different payload
raises :class:`MockArchiveConflictError`; a row is never overwritten.

History
-------
:func:`list_history` orders submissions by UTC finish time newest first and
breaks exact ties by ``submission_id`` ascending, so the order is total and
deterministic. :func:`list_history_page` exposes the same total order as a
bounded, keyset-paginated page of privacy-safe summary rows.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from typing import Any, Iterator

from .exam_scoring import OUTCOME_STATUSES, ExamScore
from .exam_submission import MAX_RESPONSE_CHARS
from .timed_mock import (
    FINISH_SUBMITTED,
    FINISH_TIMED_OUT,
    TimedMockReceipt,
    TimedMockSession,
)

__all__ = [
    "PAYLOAD_VERSION",
    "SCHEMA_VERSION",
    "MockArchiveConflictError",
    "MockArchiveError",
    "MockArchivePayloadError",
    "MockArchiveSchemaError",
    "MockArchiveUnfinishedError",
    "MockArchiveUsageError",
    "get_submission",
    "list_history",
    "list_history_page",
    "save_finished_submission",
]

#: Stored payload layout understood by this build.
PAYLOAD_VERSION = 1
#: Namespaced journal schema version understood by this build.
SCHEMA_VERSION = 1

_META_TABLE = "mathmentor_mock_archive_meta"
_SUBMISSIONS_TABLE = "mathmentor_mock_archive_submissions"
_SCHEMA_KEY = "schema_version"
_SAVEPOINT = "mathmentor_mock_archive_exam04"
_MAX_ID_CHARS = 512
_MAX_SQLITE_INTEGER = 2**63 - 1
_DEFAULT_PAGE_LIMIT = 20
_MAX_PAGE_LIMIT = 100
_CURSOR_VERSION = 1
_CURSOR_KEYS = frozenset({"v", "t", "s", "f"})
# Two max-length ids can expand to ~12k JSON chars (6-char \\uXXXX escapes)
# before base64, so this bound never rejects a cursor this module emitted.
_MAX_CURSOR_CHARS = 32_768

_UTC_TEXT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$")
_FRACTION_TEXT = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:/[1-9][0-9]*)?$")

_PAYLOAD_KEYS = frozenset(
    {"payload_version", "submission_id", "profile", "timing", "answers", "score"}
)
_PROFILE_KEYS = frozenset({"id", "version"})
_TIMING_KEYS = frozenset(
    {"reason", "started_at", "deadline", "finished_at", "elapsed_seconds"}
)
_SCORE_KEYS = frozenset(
    {
        "items",
        "topics",
        "available_marks",
        "awarded_marks",
        "item_count",
        "verified_count",
        "partial_count",
        "incorrect_count",
        "unanswered_count",
        "unverified_count",
        "unverified_marks",
    }
)
_ITEM_KEYS = frozenset(
    {"item_id", "topic", "status", "available_marks", "awarded_marks"}
)
_TOPIC_KEYS = frozenset(
    {
        "topic",
        "available_marks",
        "awarded_marks",
        "item_count",
        "verified_count",
        "partial_count",
        "incorrect_count",
        "unanswered_count",
        "unverified_count",
        "unverified_marks",
    }
)
_COUNT_KEYS = (
    "item_count",
    "verified_count",
    "partial_count",
    "incorrect_count",
    "unanswered_count",
    "unverified_count",
)


class MockArchiveError(ValueError):
    """Base error for finished-mock journal misuse or corruption."""


class MockArchiveUsageError(MockArchiveError):
    """The connection, paging arguments, id or profile metadata is invalid."""


class MockArchiveUnfinishedError(MockArchiveError):
    """The session has not been finalised and cannot be archived."""


class MockArchiveConflictError(MockArchiveError):
    """An existing submission id was reused with a different payload."""


class MockArchiveSchemaError(MockArchiveError):
    """The namespaced journal schema is incomplete, malformed or newer."""


class MockArchivePayloadError(MockArchiveError):
    """A stored payload is unsupported, corrupt or inconsistent."""


# --- small validation helpers ----------------------------------------------

def _text(value: object, what: str, error: type[MockArchiveError], *,
          max_chars: int | None = None, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise error(f"{what} must be a string")
    if not allow_blank and not value.strip():
        raise error(f"{what} must be a non-empty string")
    if max_chars is not None and len(value) > max_chars:
        raise error(f"{what} exceeds {max_chars} characters")
    return value


def _integer(value: object, what: str, error: type[MockArchiveError], *,
             minimum: int = 0, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise error(f"{what} must be an integer >= {minimum}")
    if maximum is not None and value > maximum:
        raise error(f"{what} must be an integer <= {maximum}")
    return value


def _exact_text(value: object, what: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, Fraction)):
        raise MockArchiveUsageError(f"{what} must be an exact int/Fraction")
    return str(Fraction(value))


def _fraction_value(text: object, what: str,
                    error: type[MockArchiveError]) -> Fraction:
    if (
        not isinstance(text, str)
        or len(text) > 64
        or _FRACTION_TEXT.fullmatch(text) is None
    ):
        raise error(f"{what} must be a canonical exact fraction string")
    value = Fraction(text)
    if str(value) != text:
        raise error(f"{what} must be a canonical exact fraction string")
    return value


def _utc_text(value: object, what: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise MockArchiveUsageError(f"{what} must be an aware UTC datetime")
    try:
        offset = value.utcoffset()
    except (TypeError, ValueError, OverflowError) as exc:
        raise MockArchiveUsageError(
            f"{what} must be an aware UTC datetime"
        ) from exc
    if offset != timedelta(0):
        raise MockArchiveUsageError(f"{what} must be an aware UTC datetime")
    try:
        normalized = value.astimezone(timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise MockArchiveUsageError(
            f"{what} must be an aware UTC datetime"
        ) from exc
    return (
        f"{normalized.year:04d}-{normalized.month:02d}-{normalized.day:02d}"
        f"T{normalized.hour:02d}:{normalized.minute:02d}:"
        f"{normalized.second:02d}.{normalized.microsecond:06d}+00:00"
    )


def _utc_value(text: object, what: str,
               error: type[MockArchiveError]) -> datetime:
    if not isinstance(text, str) or _UTC_TEXT.fullmatch(text) is None:
        raise error(f"{what} must be a canonical UTC timestamp")
    try:
        value = datetime.fromisoformat(text)
    except ValueError as exc:
        raise error(f"{what} must be a canonical UTC timestamp") from exc
    if value.utcoffset() != timedelta(0):
        raise error(f"{what} must be a canonical UTC timestamp")
    return value.astimezone(timezone.utc)


def _require_keys(value: object, keys: frozenset[str], what: str,
                  error: type[MockArchiveError]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise error(f"{what} must be an object")
    if not all(isinstance(key, str) for key in value):
        raise error(f"{what} has a non-string field name")
    if set(value) != keys:
        missing = sorted(keys - set(value))
        extra = sorted(set(value) - keys)
        raise error(
            f"{what} has unsupported fields "
            f"(missing={missing!r}, extra={extra!r})"
        )
    return value


def _canonical_json(payload: dict[str, Any]) -> str:
    try:
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise MockArchiveUsageError("payload is not JSON-safe") from exc


# --- payload construction ---------------------------------------------------

def _build_payload(
    session: TimedMockSession,
    submission_id: str,
    profile_id: str,
    profile_version: int,
) -> dict[str, Any]:
    if not isinstance(session, TimedMockSession):
        raise MockArchiveUsageError("session must be a TimedMockSession")
    receipt = session.receipt
    if not session.is_finished or receipt is None:
        raise MockArchiveUnfinishedError(
            "only a finished timed mock can be archived"
        )
    if not isinstance(receipt, TimedMockReceipt):
        raise MockArchiveUsageError("session receipt is not a TimedMockReceipt")
    score = receipt.score
    if not isinstance(score, ExamScore):
        raise MockArchiveUsageError("session receipt has no ExamScore")

    return {
        "payload_version": PAYLOAD_VERSION,
        "submission_id": submission_id,
        "profile": {"id": profile_id, "version": profile_version},
        "timing": {
            "reason": receipt.reason,
            "started_at": _utc_text(receipt.started_at, "receipt.started_at"),
            "deadline": _utc_text(receipt.deadline, "receipt.deadline"),
            "finished_at": _utc_text(receipt.finished_at, "receipt.finished_at"),
            "elapsed_seconds": receipt.elapsed_seconds,
        },
        "answers": dict(session.answers),
        "score": {
            "items": [
                {
                    "item_id": item.item_id,
                    "topic": item.topic,
                    "status": item.status,
                    "available_marks": _exact_text(
                        item.available_marks, "item.available_marks"
                    ),
                    "awarded_marks": _exact_text(
                        item.awarded_marks, "item.awarded_marks"
                    ),
                }
                for item in score.items
            ],
            "topics": [
                {
                    "topic": topic.topic,
                    "available_marks": _exact_text(
                        topic.available_marks, "topic.available_marks"
                    ),
                    "awarded_marks": _exact_text(
                        topic.awarded_marks, "topic.awarded_marks"
                    ),
                    "item_count": topic.item_count,
                    "verified_count": topic.verified_count,
                    "partial_count": topic.partial_count,
                    "incorrect_count": topic.incorrect_count,
                    "unanswered_count": topic.unanswered_count,
                    "unverified_count": topic.unverified_count,
                    "unverified_marks": _exact_text(
                        topic.unverified_marks, "topic.unverified_marks"
                    ),
                }
                for topic in score.topics
            ],
            "available_marks": _exact_text(
                score.available_marks, "score.available_marks"
            ),
            "awarded_marks": _exact_text(
                score.awarded_marks, "score.awarded_marks"
            ),
            "item_count": score.item_count,
            "verified_count": score.verified_count,
            "partial_count": score.partial_count,
            "incorrect_count": score.incorrect_count,
            "unanswered_count": score.unanswered_count,
            "unverified_count": score.unverified_count,
            "unverified_marks": _exact_text(
                score.unverified_marks, "score.unverified_marks"
            ),
        },
    }


# --- payload validation (shared by write and read) --------------------------

def _validate_payload(payload: object,
                      error: type[MockArchiveError]) -> None:
    payload = _require_keys(payload, _PAYLOAD_KEYS, "payload", error)

    version = payload["payload_version"]
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version != PAYLOAD_VERSION
    ):
        raise error(
            f"unsupported payload version {version!r}; "
            f"this build supports {PAYLOAD_VERSION}"
        )
    _text(payload["submission_id"], "payload submission_id", error,
          max_chars=_MAX_ID_CHARS)

    profile = _require_keys(payload["profile"], _PROFILE_KEYS,
                            "payload profile", error)
    _text(profile["id"], "payload profile id", error,
          max_chars=_MAX_ID_CHARS)
    _integer(profile["version"], "payload profile version", error,
             minimum=1, maximum=_MAX_SQLITE_INTEGER)

    timing = _require_keys(payload["timing"], _TIMING_KEYS,
                           "payload timing", error)
    reason = timing["reason"]
    if reason not in (FINISH_SUBMITTED, FINISH_TIMED_OUT):
        raise error(f"unsupported finish reason {reason!r}")
    started = _utc_value(timing["started_at"], "timing started_at", error)
    deadline = _utc_value(timing["deadline"], "timing deadline", error)
    finished = _utc_value(timing["finished_at"], "timing finished_at", error)
    _integer(timing["elapsed_seconds"], "timing elapsed_seconds", error)
    delta = finished - started
    if delta.days < 0 or timing["elapsed_seconds"] != (
        delta.days * 86400 + delta.seconds
    ):
        raise error("timing elapsed_seconds does not match the receipt times")
    if reason == FINISH_TIMED_OUT:
        if finished != deadline:
            raise error("a timed-out receipt must finish exactly at its deadline")
    elif not (started <= finished < deadline):
        raise error("a submitted receipt must finish inside its sitting")

    answers = payload["answers"]
    if not isinstance(answers, dict):
        raise error("payload answers must be an object")
    for item_id, text in answers.items():
        _text(item_id, "saved answer item id", error)
        _text(text, "saved answer text", error, max_chars=MAX_RESPONSE_CHARS,
              allow_blank=True)

    item_ids = _validate_score(payload["score"], error)
    unknown = sorted(set(answers) - item_ids)
    if unknown:
        raise error(f"answers reference unknown scored item ids: {unknown!r}")
    for entry in payload["score"]["items"]:
        answered = bool(answers.get(entry["item_id"], "").strip())
        if (entry["status"] == "unanswered") == answered:
            raise error(
                f"item {entry['item_id']!r} status does not match its saved answer"
            )


def _validate_score(score: object,
                    error: type[MockArchiveError]) -> set[str]:
    score = _require_keys(score, _SCORE_KEYS, "payload score", error)

    items = score["items"]
    if not isinstance(items, list):
        raise error("payload score items must be a list")
    if not items:
        raise error("payload score must contain at least one item")
    item_ids: set[str] = set()
    by_topic: dict[str, list[dict[str, Any]]] = {}
    counts = {status: 0 for status in OUTCOME_STATUSES}
    available_sum = Fraction(0)
    awarded_sum = Fraction(0)
    for entry in items:
        entry = _require_keys(entry, _ITEM_KEYS, "payload score item", error)
        item_id = _text(entry["item_id"], "score item id", error)
        if item_id in item_ids:
            raise error(f"duplicate scored item id {item_id!r}")
        item_ids.add(item_id)
        topic = _text(entry["topic"], "score item topic", error)
        status = entry["status"]
        if status not in OUTCOME_STATUSES:
            raise error(f"unsupported item status {status!r}")
        counts[status] += 1
        available = _fraction_value(
            entry["available_marks"], "item available_marks", error
        )
        awarded = _fraction_value(
            entry["awarded_marks"], "item awarded_marks", error
        )
        if available <= 0:
            raise error(f"item {item_id!r} available marks must be positive")
        available_sum += available
        awarded_sum += awarded
        by_topic.setdefault(topic, []).append(entry)

    for key in _COUNT_KEYS:
        _integer(score[key], f"score {key}", error)
    if score["item_count"] != len(items):
        raise error("score item_count does not match its item list")
    for status, expected in counts.items():
        if score[f"{status}_count"] != expected:
            raise error(f"score {status}_count does not match its items")
    if _fraction_value(score["available_marks"], "score available_marks",
                       error) != available_sum:
        raise error("score available_marks does not match its items")
    if _fraction_value(score["awarded_marks"], "score awarded_marks",
                       error) != awarded_sum:
        raise error("score awarded_marks does not match its items")
    unverified_available = sum(
        (
            _fraction_value(entry["available_marks"],
                            "item available_marks", error)
            for entry in items
            if entry["status"] == "unverified"
        ),
        Fraction(0),
    )
    if _fraction_value(score["unverified_marks"], "score unverified_marks",
                       error) != unverified_available:
        raise error("score unverified_marks does not match its items")

    topics = score["topics"]
    if not isinstance(topics, list):
        raise error("payload score topics must be a list")
    names: list[str] = []
    for topic in topics:
        if not isinstance(topic, dict):
            raise error("each payload score topic must be an object")
        name = topic.get("topic")
        if not isinstance(name, str):
            raise error("each payload score topic needs a string name")
        names.append(name)
    if names != sorted(by_topic):
        raise error("score topics must cover each topic once in sorted order")
    for entry in topics:
        entry = _require_keys(entry, _TOPIC_KEYS, "payload score topic", error)
        name = entry["topic"]
        group = by_topic[name]
        for key in _COUNT_KEYS:
            _integer(entry[key], f"topic {key}", error)
        if entry["item_count"] != len(group):
            raise error(f"topic {name!r} item_count does not match its items")
        for status in OUTCOME_STATUSES:
            expected = sum(1 for item in group if item["status"] == status)
            if entry[f"{status}_count"] != expected:
                raise error(f"topic {name!r} {status}_count is inconsistent")
        if _fraction_value(entry["available_marks"],
                           "topic available_marks", error) != sum(
            (_fraction_value(item["available_marks"],
                             "item available_marks", error) for item in group),
            Fraction(0),
        ):
            raise error(f"topic {name!r} available marks are inconsistent")
        if _fraction_value(entry["awarded_marks"],
                           "topic awarded_marks", error) != sum(
            (_fraction_value(item["awarded_marks"],
                             "item awarded_marks", error) for item in group),
            Fraction(0),
        ):
            raise error(f"topic {name!r} awarded marks are inconsistent")
        if _fraction_value(entry["unverified_marks"],
                           "topic unverified_marks", error) != sum(
            (
                _fraction_value(item["available_marks"],
                                "item available_marks", error)
                for item in group
                if item["status"] == "unverified"
            ),
            Fraction(0),
        ):
            raise error(f"topic {name!r} unverified marks are inconsistent")
    return item_ids


# --- namespaced schema ------------------------------------------------------

def _require_connection(conn: object) -> None:
    if not isinstance(conn, sqlite3.Connection):
        raise MockArchiveUsageError(
            "conn must be a caller-owned sqlite3.Connection"
        )


def _journal_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN (?, ?)",
        (_META_TABLE, _SUBMISSIONS_TABLE),
    ).fetchall()
    return {row[0] for row in rows}


def _schema_state(conn: sqlite3.Connection) -> int | None:
    """Return the schema version, ``None`` when absent, else fail closed."""
    names = _journal_tables(conn)
    if not names:
        return None
    if names != {_META_TABLE, _SUBMISSIONS_TABLE}:
        raise MockArchiveSchemaError(
            "incomplete mock archive schema; both namespaced tables are required"
        )
    try:
        row = conn.execute(
            f"SELECT value FROM {_META_TABLE} WHERE key = ?", (_SCHEMA_KEY,)
        ).fetchone()
    except sqlite3.DatabaseError as exc:
        raise MockArchiveSchemaError(
            "mock archive schema version is unreadable"
        ) from exc
    if row is None:
        raise MockArchiveSchemaError(
            "mock archive schema version is missing"
        )
    raw = row[0]
    try:
        version = int(raw)
    except (TypeError, ValueError) as exc:
        raise MockArchiveSchemaError(
            "mock archive schema version is malformed"
        ) from exc
    if raw != str(version) or version != SCHEMA_VERSION:
        raise MockArchiveSchemaError(
            f"unsupported mock archive schema version {raw!r}; "
            f"this build supports {SCHEMA_VERSION}"
        )
    return version


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"CREATE TABLE {_META_TABLE} ("
        "  key TEXT PRIMARY KEY,"
        "  value TEXT NOT NULL"
        ") WITHOUT ROWID"
    )
    conn.execute(
        f"CREATE TABLE {_SUBMISSIONS_TABLE} ("
        "  submission_id TEXT PRIMARY KEY,"
        "  profile_id TEXT NOT NULL,"
        "  profile_version INTEGER NOT NULL,"
        "  finished_at_utc TEXT NOT NULL,"
        "  reason TEXT NOT NULL,"
        "  payload_version INTEGER NOT NULL,"
        "  payload_json TEXT NOT NULL"
        ") WITHOUT ROWID"
    )
    conn.execute(
        f"INSERT INTO {_META_TABLE}(key, value) VALUES (?, ?)",
        (_SCHEMA_KEY, str(SCHEMA_VERSION)),
    )


@contextmanager
def _savepoint(conn: sqlite3.Connection) -> Iterator[None]:
    """Run one atomic unit inside a caller-owned connection.

    Never commits or rolls back the connection itself: releasing this
    savepoint cannot commit a caller's unrelated open transaction, and a
    failure only undoes statements issued inside this savepoint.
    """
    conn.execute(f"SAVEPOINT {_SAVEPOINT}")
    try:
        yield
    except BaseException:
        try:
            conn.execute(f"ROLLBACK TO SAVEPOINT {_SAVEPOINT}")
        finally:
            conn.execute(f"RELEASE SAVEPOINT {_SAVEPOINT}")
        raise
    else:
        conn.execute(f"RELEASE SAVEPOINT {_SAVEPOINT}")


# --- row decode -------------------------------------------------------------

def _model_from_row(row: tuple) -> dict[str, Any]:
    (submission_id, profile_id, profile_version, finished_at_utc, reason,
     payload_version, payload_json) = row
    if (
        isinstance(payload_version, bool)
        or not isinstance(payload_version, int)
        or payload_version != PAYLOAD_VERSION
    ):
        raise MockArchivePayloadError(
            f"unsupported stored payload version {payload_version!r}; "
            f"this build supports {PAYLOAD_VERSION}"
        )
    if not isinstance(payload_json, str):
        raise MockArchivePayloadError("stored payload is not text")
    try:
        payload = json.loads(payload_json)
    except (TypeError, ValueError) as exc:
        raise MockArchivePayloadError("stored payload is not valid JSON") from exc
    _validate_payload(payload, MockArchivePayloadError)
    try:
        canonical = _canonical_json(payload)
    except MockArchiveUsageError as exc:
        raise MockArchivePayloadError("stored payload is not JSON-safe") from exc
    if canonical != payload_json:
        raise MockArchivePayloadError("stored payload is not canonical JSON")

    if payload["submission_id"] != submission_id:
        raise MockArchivePayloadError("stored submission id does not match its row")
    profile = payload["profile"]
    if (
        not isinstance(profile_version, int)
        or isinstance(profile_version, bool)
        or profile["id"] != profile_id
        or profile["version"] != profile_version
    ):
        raise MockArchivePayloadError("stored profile does not match its row")
    timing = payload["timing"]
    if timing["finished_at"] != finished_at_utc or timing["reason"] != reason:
        raise MockArchivePayloadError("stored timing does not match its row")
    return payload


def _read_submission(
    conn: sqlite3.Connection, submission_id: str
) -> dict[str, Any] | None:
    try:
        row = conn.execute(
            f"SELECT submission_id, profile_id, profile_version,"
            f" finished_at_utc, reason, payload_version, payload_json"
            f" FROM {_SUBMISSIONS_TABLE} WHERE submission_id = ?",
            (submission_id,),
        ).fetchone()
    except sqlite3.DatabaseError as exc:
        raise MockArchiveSchemaError(
            "mock archive submissions table is unreadable"
        ) from exc
    if row is None:
        return None
    return _model_from_row(row)


# --- bounded history page helpers ------------------------------------------

def _encode_history_cursor(
    finished_at: str,
    submission_id: str,
    profile_id: str | None,
    profile_version: int | None,
) -> str:
    """Encode one keyset position plus its exact filter binding as a token."""
    payload = {
        "v": _CURSOR_VERSION,
        "t": finished_at,
        "s": submission_id,
        "f": [profile_id, profile_version],
    }
    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_history_cursor(
    cursor: object,
    profile_id: str | None,
    profile_version: int | None,
) -> tuple[str, str]:
    """Validate an opaque cursor and return its ``(finished_at, id)`` position.

    A cursor is a versioned, canonical base64url JSON object holding only the
    last returned UTC finish time, the last returned submission id and the
    active profile filter binding. Unknown versions/shapes, non-canonical
    encodings, invalid values and a filter mismatch fail closed. No learner
    answer material is representable.
    """
    if not isinstance(cursor, str):
        raise MockArchiveUsageError("cursor must be an opaque string")
    if not cursor or len(cursor) > _MAX_CURSOR_CHARS:
        raise MockArchiveUsageError("cursor is empty or too long")
    try:
        encoded = cursor.encode("ascii")
    except UnicodeEncodeError as exc:
        raise MockArchiveUsageError("cursor is not valid") from exc
    padded = encoded + b"=" * (-len(encoded) % 4)
    try:
        raw = base64.b64decode(padded, altchars=b"-_", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MockArchiveUsageError("cursor is not valid") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise MockArchiveUsageError("cursor is not valid") from exc
    if not isinstance(payload, dict) or set(payload) != _CURSOR_KEYS:
        raise MockArchiveUsageError("cursor is not valid")

    version = payload["v"]
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version != _CURSOR_VERSION
    ):
        raise MockArchiveUsageError("cursor is not valid")
    finished_at = payload["t"]
    _utc_value(finished_at, "cursor finished_at", MockArchiveUsageError)
    submission_id = _text(
        payload["s"], "cursor submission_id", MockArchiveUsageError,
        max_chars=_MAX_ID_CHARS,
    )

    filters = payload["f"]
    if not isinstance(filters, list) or len(filters) != 2:
        raise MockArchiveUsageError("cursor filter binding is malformed")
    cursor_profile_id, cursor_profile_version = filters
    if cursor_profile_id is not None:
        _text(cursor_profile_id, "cursor profile_id", MockArchiveUsageError,
              max_chars=_MAX_ID_CHARS)
    if cursor_profile_version is not None:
        _integer(
            cursor_profile_version, "cursor profile_version",
            MockArchiveUsageError, minimum=1,
            maximum=_MAX_SQLITE_INTEGER,
        )
    if (cursor_profile_id, cursor_profile_version) != (
        profile_id, profile_version
    ):
        raise MockArchiveUsageError(
            "cursor does not match the active history filters"
        )

    # Accept only the exact canonical token this module would emit, so
    # padding, alternate case or trailing junk cannot change its meaning.
    if _encode_history_cursor(
        finished_at,
        submission_id,
        cursor_profile_id,
        cursor_profile_version,
    ) != cursor:
        raise MockArchiveUsageError("cursor is not valid")
    return finished_at, submission_id


def _history_summary(model: dict[str, Any]) -> dict[str, Any]:
    """Project one validated archive model onto privacy-safe summary fields."""
    timing = model["timing"]
    score = model["score"]
    return {
        "submission_id": model["submission_id"],
        "profile_id": model["profile"]["id"],
        "profile_version": model["profile"]["version"],
        "finished_at": timing["finished_at"],
        "reason": timing["reason"],
        "elapsed_seconds": timing["elapsed_seconds"],
        "available_marks": score["available_marks"],
        "awarded_marks": score["awarded_marks"],
        "unverified_marks": score["unverified_marks"],
    }


# --- public API -------------------------------------------------------------

def save_finished_submission(
    conn: sqlite3.Connection,
    session: TimedMockSession,
    *,
    submission_id: str,
    profile_id: str,
    profile_version: int,
) -> dict[str, Any]:
    """Atomically archive one finished timed mock and return its read model.

    ``submission_id`` is the explicit, caller-owned unique identity. ``profile_id``
    and the positive integer ``profile_version`` record the curriculum profile
    the sitting belongs to. The saved raw answers and the frozen receipt are
    snapshotted; private answer keys are never read from the session.

    Replaying the same id with the same canonical payload is idempotent and
    returns the stored read model. Any different payload for the same id
    raises :class:`MockArchiveConflictError` without overwriting the row.

    The caller owns the connection and its transaction; see the module
    docstring for savepoint/durability semantics.
    """
    _require_connection(conn)
    _text(submission_id, "submission_id", MockArchiveUsageError,
          max_chars=_MAX_ID_CHARS)
    _text(profile_id, "profile_id", MockArchiveUsageError,
          max_chars=_MAX_ID_CHARS)
    _integer(profile_version, "profile_version", MockArchiveUsageError,
             minimum=1, maximum=_MAX_SQLITE_INTEGER)

    payload = _build_payload(
        session, submission_id, profile_id, profile_version
    )
    _validate_payload(payload, MockArchiveUsageError)
    payload_json = _canonical_json(payload)
    finished_at_utc = payload["timing"]["finished_at"]

    with _savepoint(conn):
        if _schema_state(conn) is None:
            _create_schema(conn)

        existing = conn.execute(
            f"SELECT payload_json FROM {_SUBMISSIONS_TABLE}"
            " WHERE submission_id = ?",
            (submission_id,),
        ).fetchone()
        if existing is not None:
            if existing[0] != payload_json:
                raise MockArchiveConflictError(
                    f"submission {submission_id!r} already exists with a "
                    "different payload"
                )
            stored = _read_submission(conn, submission_id)
            if stored is None:
                raise MockArchiveSchemaError(
                    "existing submission could not be read back"
                )
            return stored

        try:
            conn.execute(
                f"INSERT INTO {_SUBMISSIONS_TABLE} ("
                "  submission_id, profile_id, profile_version,"
                "  finished_at_utc, reason, payload_version, payload_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    submission_id,
                    profile_id,
                    profile_version,
                    finished_at_utc,
                    payload["timing"]["reason"],
                    PAYLOAD_VERSION,
                    payload_json,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raced = conn.execute(
                f"SELECT payload_json FROM {_SUBMISSIONS_TABLE}"
                " WHERE submission_id = ?",
                (submission_id,),
            ).fetchone()
            if raced is not None:
                if raced[0] == payload_json:
                    stored = _read_submission(conn, submission_id)
                    if stored is not None:
                        return stored
                    raise MockArchiveSchemaError(
                        "replayed submission could not be read back"
                    ) from exc
                raise MockArchiveConflictError(
                    f"submission {submission_id!r} already exists with a "
                    "different payload"
                ) from exc
            raise

        stored = _read_submission(conn, submission_id)
        if stored is None:
            raise MockArchiveSchemaError(
                "archived submission could not be read back"
            )
        return stored


def get_submission(
    conn: sqlite3.Connection, submission_id: str
) -> dict[str, Any] | None:
    """Return one archived read model, or ``None`` when it is not archived."""
    _require_connection(conn)
    _text(submission_id, "submission_id", MockArchiveUsageError,
          max_chars=_MAX_ID_CHARS)
    if _schema_state(conn) is None:
        return None
    return _read_submission(conn, submission_id)


def list_history(
    conn: sqlite3.Connection,
    *,
    profile_id: str | None = None,
    profile_version: int | None = None,
) -> list[dict[str, Any]]:
    """Return archived submissions in deterministic history order.

    Newest ``finished_at`` first; exact ties are ordered by ``submission_id``
    ascending. Optional profile filters are exact matches. An absent journal
    schema yields an empty list.
    """
    _require_connection(conn)
    if profile_id is not None:
        _text(profile_id, "profile_id", MockArchiveUsageError,
              max_chars=_MAX_ID_CHARS)
    if profile_version is not None:
        _integer(profile_version, "profile_version", MockArchiveUsageError,
                 minimum=1, maximum=_MAX_SQLITE_INTEGER)
    if _schema_state(conn) is None:
        return []

    sql = (
        "SELECT submission_id, profile_id, profile_version, finished_at_utc,"
        f" reason, payload_version, payload_json FROM {_SUBMISSIONS_TABLE}"
    )
    clauses: list[str] = []
    parameters: list[object] = []
    if profile_id is not None:
        clauses.append("profile_id = ?")
        parameters.append(profile_id)
    if profile_version is not None:
        clauses.append("profile_version = ?")
        parameters.append(profile_version)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY finished_at_utc DESC, submission_id ASC"

    try:
        rows = conn.execute(sql, parameters).fetchall()
    except sqlite3.DatabaseError as exc:
        raise MockArchiveSchemaError(
            "mock archive history is unreadable"
        ) from exc
    return [_model_from_row(row) for row in rows]


def list_history_page(
    conn: sqlite3.Connection,
    *,
    limit: int = _DEFAULT_PAGE_LIMIT,
    cursor: str | None = None,
    profile_id: str | None = None,
    profile_version: int | None = None,
) -> dict[str, Any]:
    """Return one bounded, keyset-paginated page of history summaries.

    ``limit`` must be an integer in ``1..100`` (``bool`` is not an integer
    here) and defaults to 20. Ordering is exactly :func:`list_history`'s total
    order: ``finished_at_utc`` newest first, then ``submission_id`` ascending.

    ``cursor`` is the opaque ``next_cursor`` returned by the previous page. It
    carries only the last returned finish time/id and a binding to the exact
    ``profile_id`` / ``profile_version`` filters that produced it; a cursor
    presented with different filters is rejected. The journal query is bounded
    by ``LIMIT limit + 1`` and continuation uses that keyset position, so no
    whole-history load or offset slicing occurs.

    Every returned item contains only ``submission_id``, profile id/version,
    finish time/reason, elapsed seconds and the canonical exact
    available/awarded/unverified marks. Raw answers, item ids, score lists and
    mastery data are never returned.

    This is a read-only helper: it creates no journal schema when none exists,
    issues plain ``SELECT`` statements and never commits, rolls back or closes
    the caller-owned connection. An absent journal reads as an empty page.
    """
    _require_connection(conn)
    limit = _integer(
        limit, "limit", MockArchiveUsageError,
        minimum=1, maximum=_MAX_PAGE_LIMIT,
    )
    if profile_id is not None:
        _text(profile_id, "profile_id", MockArchiveUsageError,
              max_chars=_MAX_ID_CHARS)
    if profile_version is not None:
        _integer(profile_version, "profile_version", MockArchiveUsageError,
                 minimum=1, maximum=_MAX_SQLITE_INTEGER)
    after = None
    if cursor is not None:
        after = _decode_history_cursor(cursor, profile_id, profile_version)

    if _schema_state(conn) is None:
        return {"items": [], "next_cursor": None}

    sql = (
        "SELECT submission_id, profile_id, profile_version, finished_at_utc,"
        f" reason, payload_version, payload_json FROM {_SUBMISSIONS_TABLE}"
    )
    clauses: list[str] = []
    parameters: list[object] = []
    if profile_id is not None:
        clauses.append("profile_id = ?")
        parameters.append(profile_id)
    if profile_version is not None:
        clauses.append("profile_version = ?")
        parameters.append(profile_version)
    if after is not None:
        finished_at, submission_id = after
        clauses.append(
            "(finished_at_utc < ? OR"
            " (finished_at_utc = ? AND submission_id > ?))"
        )
        parameters.extend((finished_at, finished_at, submission_id))
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY finished_at_utc DESC, submission_id ASC LIMIT ?"
    parameters.append(limit + 1)

    try:
        rows = conn.execute(sql, parameters).fetchall()
    except sqlite3.DatabaseError as exc:
        raise MockArchiveSchemaError(
            "mock archive history page is unreadable"
        ) from exc

    # At most limit+1 rows were fetched. Only the requested page is decoded;
    # the extra row exists solely to prove a continuation is available and to
    # anchor it on the last *returned* position.
    models = [_model_from_row(row) for row in rows[:limit]]
    items = [_history_summary(model) for model in models]
    next_cursor = None
    if len(rows) > limit:
        last = models[-1]
        next_cursor = _encode_history_cursor(
            last["timing"]["finished_at"],
            last["submission_id"],
            profile_id,
            profile_version,
        )
    return {"items": items, "next_cursor": next_cursor}
