"""Durable store for named award deadline records (AWARD03).

Each record captures one caller-supplied award deadline: an ``award_id`` and a
``display_name``, the ``precision`` the deadline is known at (``unknown``,
``date`` or ``instant``), and — when the deadline is known — the original ISO
value (retained verbatim, including the UTC offset for instants). A known
deadline (date or instant) requires a caller-supplied :class:`SourceReference`
(reference and version). An unknown deadline carries no ISO value and no
deadline, though it may carry a caller-supplied source.

Validation (precision boundary)
---------------------------------
``unknown`` means no known deadline: a value supplied with an ``unknown``
precision is rejected, and  ``iso_value`` is necessarily absent.
``date`` means a plain :class:`datetime.date` — ``datetime`` instances (a
``date`` subclass) are rejected, and the ISO value is exactly the plain date
(``YYYY-MM-DD``).
``instant`` means a timezone-aware :class:`datetime.datetime` — naive date
times, plain dates and text are rejected, and the ISO value retains the
supplied offset (``YYYY-MM-DDTHH:MM:SS+HH:MM`` form, e.g. ``+05:30`` — never
normalized to UTC).

The stored value is never interpreted further: no computed status, eligibility,
counting, day-after or similar verdict is ever persisted or derived here.
There is no default or selected award — every single-record read is keyed by
an explicit ``award_id``; the only collection read is a bounded, ascending
``award_id`` page (:func:`list_award_deadlines`).

Storage handle and transaction ownership
----------------------------------------
The caller owns one open ``sqlite3.Connection``. This module never opens a
database, never chooses a path or default location, never imports the store,
never changes the connection's isolation level and never closes it.

Every save runs inside a uniquely named SQLite ``SAVEPOINT``. A successful
save releases that savepoint; a failed save rolls back to it and re-raises.
This module never invokes the connection's commit or rollback methods. When
the caller already has a transaction open, the deadline write joins it and
becomes durable only when the caller commits; a caller rollback also rolls
the deadline write back. When no caller transaction is open, releasing the
outermost savepoint commits only this module's statements. Reads are plain
``SELECT`` statements and create no schema.

Schema isolation
----------------
The namespaced tables ``mathmentor_scholarship_deadline_meta`` (holding
``schema_version``) and ``mathmentor_scholarship_deadline_records`` are the
whole schema. The global SQLite ``user_version`` pragma, any
``schema_migrations`` table, other caller tables and all unrelated tables are
left untouched, and no migration files are read or modified. An absent schema
reads as empty; a partial, unversioned, malformed or newer schema raises
:class:`AwardDeadlineSchemaError`.

Read model
----------
Reads return exactly the stored record: ``award_id``, ``display_name``,
``precision``, ``iso_value``, ``source`` (``{"reference", "version"}`` or
``None``) and ``payload_version``. No status, eligibility or award
selection is derived or persisted.

Idempotency
-----------
Saving the same ``award_id`` with the same canonical payload returns the
stored read model without writing. Reusing an id with any different payload
raises :class:`AwardDeadlineConflictError`; a row is never overwritten.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Iterator

from .scholarship_criteria import SourceReference

__all__ = [
    "PAYLOAD_VERSION",
    "SCHEMA_VERSION",
    "PRECISION_DATE",
    "PRECISION_INSTANT",
    "PRECISION_UNKNOWN",
    "AWARD_DEADLINE_PRECISIONS",
    "AwardDeadlineError",
    "AwardDeadlineUsageError",
    "AwardDeadlineConflictError",
    "AwardDeadlineSchemaError",
    "AwardDeadlinePayloadError",
    "get_award_deadline",
    "list_award_deadlines",
    "save_award_deadline",
]

#: Stored payload layout understood by this build.
PAYLOAD_VERSION = 1
#: Namespaced schema version understood by this build.
SCHEMA_VERSION = 1

PRECISION_UNKNOWN = "unknown"
PRECISION_DATE = "date"
PRECISION_INSTANT = "instant"
AWARD_DEADLINE_PRECISIONS = frozenset(
    {PRECISION_UNKNOWN, PRECISION_DATE, PRECISION_INSTANT}
)

_META_TABLE = "mathmentor_scholarship_deadline_meta"
_RECORDS_TABLE = "mathmentor_scholarship_deadline_records"
_SCHEMA_KEY = "schema_version"
_SAVEPOINT = "mathmentor_scholarship_deadline_save"
_MAX_ID_CHARS = 512
_MAX_NAME_CHARS = 512
_DEFAULT_PAGE_LIMIT = 20
_MAX_PAGE_LIMIT = 50

_RECORD_COLUMNS = (
    "award_id, precision, iso_value, source_reference, source_version,"
    " payload_version, payload_json"
)

_PAYLOAD_KEYS = frozenset(
    {"award_id", "display_name", "precision", "iso_value", "source", "payload_version"}
)
_SOURCE_KEYS = frozenset({"reference", "version"})


class AwardDeadlineError(ValueError):
    """Base error for award deadline store misuse or corruption."""


class AwardDeadlineUsageError(AwardDeadlineError):
    """The connection, arguments or values are invalid."""


class AwardDeadlineConflictError(AwardDeadlineError):
    """An existing award id was reused with a different payload."""


class AwardDeadlineSchemaError(AwardDeadlineError):
    """The namespaced deadline schema is incomplete, malformed or newer."""


class AwardDeadlinePayloadError(AwardDeadlineError):
    """A stored deadline payload is unsupported, corrupt or inconsistent."""


# --- small validation helpers ----------------------------------------------

def _text(value: object, what: str, error: type[AwardDeadlineError], *,
          max_chars: int = _MAX_ID_CHARS) -> str:
    if not isinstance(value, str):
        raise error(f"{what} must be a string")
    if not value.strip():
        raise error(f"{what} must be a non-empty string")
    if len(value) > max_chars:
        raise error(f"{what} exceeds {max_chars} characters")
    return value


def _require_connection(conn: object) -> None:
    if not isinstance(conn, sqlite3.Connection):
        raise AwardDeadlineUsageError(
            "conn must be a caller-owned sqlite3.Connection"
        )


def _require_source(value: object, error: type[AwardDeadlineError]) -> SourceReference | None:
    if value is None:
        return None
    if not isinstance(value, SourceReference):
        raise error(
            "source must be a SourceReference or None; got "
            f"{type(value).__name__}"
        )
    return value


def _require_plain_date(value: object, what: str,
                       error: type[AwardDeadlineError]) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise error(
            f"{what} must be a plain datetime.date, not {type(value).__name__}"
        )
    return value


def _require_aware_instant(value: object, what: str,
                          error: type[AwardDeadlineError]) -> datetime:
    if not isinstance(value, datetime):
        raise error(
            f"{what} must be a timezone-aware datetime; got {type(value).__name__}"
        )
    try:
        offset = value.utcoffset()
    except (TypeError, ValueError, OverflowError) as exc:
        raise error(f"{what} has an unusable UTC offset") from exc
    if value.tzinfo is None or offset is None:
        raise error(
            f"{what} must be timezone-aware; naive datetimes are not instants"
        )
    try:
        value.astimezone(timezone.utc)
    except OverflowError as exc:
        raise error(
            f"{what} cannot be represented in UTC: {value!r}"
        ) from exc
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
        raise AwardDeadlineUsageError("payload is not JSON-safe") from exc


def _require_keys(value: object, keys: frozenset[str], what: str,
                  error: type[AwardDeadlineError]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise error(f"{what} must be an object")
    if not all(isinstance(key, str) for key in value):
        raise error(f"{what} has a non-string field name")
    if set(value) != keys:
        missing = sorted(keys - set(value))
        extra = sorted(set(value) - keys)
        raise error(
            f"{what} has unsupported fields (missing={missing!r}, extra={extra!r})"
        )
    return value


def _validate_source(source: object, error: type[AwardDeadlineError],
                     *, what: str) -> dict[str, str] | None:
    if source is None:
        return None
    source = _require_keys(source, _SOURCE_KEYS, what, error)
    reference = _text(source["reference"], f"{what} reference", error)
    version = _text(source["version"], f"{what} version", error)
    return {"reference": reference, "version": version}


def _validate_iso_value(value: object, precision: str, error: type[AwardDeadlineError]) -> str | None:
    if precision == PRECISION_UNKNOWN:
        if value is not None:
            raise error("an unknown deadline must not carry an ISO value")
        return None
    if precision == PRECISION_DATE:
        if not isinstance(value, str):
            raise error("a date deadline must carry an ISO date string")
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise error("a date deadline must carry an ISO date string") from exc
        if parsed.isoformat() != value:
            raise error("a date deadline must carry a canonical ISO date string")
        return value
    if precision == PRECISION_INSTANT:
        if not isinstance(value, str):
            raise error("an instant deadline must carry an ISO datetime string")
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise error("an instant deadline must carry an ISO datetime string") from exc
        _require_aware_instant(parsed, "instant deadline", error)
        if parsed.isoformat() != value:
            raise error("an instant deadline must carry a canonical ISO datetime string")
        return value
    raise error("unknown precision")


# --- payload construction and validation -----------------------------------

def _build_payload(award_id: str, display_name: str, precision: object,
                   deadline: object, source: object) -> dict[str, Any]:
    if not isinstance(precision, str) or precision not in AWARD_DEADLINE_PRECISIONS:
        raise AwardDeadlineUsageError(
            f"unsupported deadline precision {precision!r}; "
            f"expected one of {sorted(AWARD_DEADLINE_PRECISIONS)}"
        )

    _text(award_id, "award_id", AwardDeadlineUsageError)
    _text(display_name, "display_name", AwardDeadlineUsageError, max_chars=_MAX_NAME_CHARS)

    if precision == PRECISION_UNKNOWN:
        if deadline is not None:
            raise AwardDeadlineUsageError(
                "an unknown precision must not carry a deadline value"
            )
        iso_value = None
    elif precision == PRECISION_DATE:
        date_value = _require_plain_date(deadline, "deadline", AwardDeadlineUsageError)
        iso_value = date_value.isoformat()
    else:  # PRECISION_INSTANT
        instant_value = _require_aware_instant(deadline, "deadline", AwardDeadlineUsageError)
        iso_value = instant_value.isoformat()

    source_value = _require_source(source, AwardDeadlineUsageError)
    if precision in (PRECISION_DATE, PRECISION_INSTANT) and source_value is None:
        raise AwardDeadlineUsageError(
            "a known deadline requires a supplied SourceReference "
            "(reference and version)"
        )

    payload = {
        "award_id": award_id,
        "display_name": display_name,
        "precision": precision,
        "iso_value": iso_value,
        "source": (
            {"reference": source_value.reference, "version": source_value.version}
            if source_value is not None else None
        ),
        "payload_version": PAYLOAD_VERSION,
    }
    _validate_payload(payload, AwardDeadlineUsageError)
    return payload


def _validate_payload(payload: object, error: type[AwardDeadlineError]) -> None:
    payload = _require_keys(payload, _PAYLOAD_KEYS, "payload", error)

    version = payload["payload_version"]
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version != PAYLOAD_VERSION
    ):
        raise error(
            f"unsupported payload version {version!r}; this build supports {PAYLOAD_VERSION}"
        )

    _text(payload["award_id"], "payload award_id", error)
    _text(payload["display_name"], "payload display_name", error, max_chars=_MAX_NAME_CHARS)

    precision = payload["precision"]
    if not isinstance(precision, str) or precision not in AWARD_DEADLINE_PRECISIONS:
        raise error(f"unknown precision {precision!r}")

    iso_value = _validate_iso_value(payload["iso_value"], precision, error)

    source = _validate_source(payload["source"], error, what="payload source")

    if precision in (PRECISION_DATE, PRECISION_INSTANT) and source is None:
        raise error(
            "a known deadline requires a supplied SourceReference (reference and version)"
        )


# --- namespaced schema ------------------------------------------------------

def _journal_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN (?, ?)",
        (_META_TABLE, _RECORDS_TABLE),
    ).fetchall()
    return {row[0] for row in rows}


def _schema_state(conn: sqlite3.Connection) -> int | None:
    """Return the schema version, ``None`` when absent, else fail closed."""
    names = _journal_tables(conn)
    if not names:
        return None
    if names != {_META_TABLE, _RECORDS_TABLE}:
        raise AwardDeadlineSchemaError(
            "incomplete scholarship deadline schema; both namespaced tables are required"
        )
    try:
        row = conn.execute(
            f"SELECT value FROM {_META_TABLE} WHERE key = ?", (_SCHEMA_KEY,)
        ).fetchone()
    except sqlite3.DatabaseError as exc:
        raise AwardDeadlineSchemaError(
            "scholarship deadline schema version is unreadable"
        ) from exc
    if row is None:
        raise AwardDeadlineSchemaError("scholarship deadline schema version is missing")
    raw = row[0]
    if not isinstance(raw, str):
        raise AwardDeadlineSchemaError("scholarship deadline schema version is malformed")
    try:
        version = int(raw)
    except ValueError as exc:
        raise AwardDeadlineSchemaError("scholarship deadline schema version is malformed") from exc
    if raw != str(version) or version != SCHEMA_VERSION:
        raise AwardDeadlineSchemaError(
            f"unsupported scholarship deadline schema version {raw!r}; "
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
        f"CREATE TABLE {_RECORDS_TABLE} ("
        "  award_id TEXT PRIMARY KEY,"
        "  precision TEXT NOT NULL,"
        "  iso_value TEXT,"
        "  source_reference TEXT,"
        "  source_version TEXT,"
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
    (award_id, precision, iso_value, source_reference, source_version,
     payload_version, payload_json) = row
    if (
        isinstance(payload_version, bool)
        or not isinstance(payload_version, int)
        or payload_version != PAYLOAD_VERSION
    ):
        raise AwardDeadlinePayloadError(
            f"unsupported stored payload version {payload_version!r}; "
            f"this build supports {PAYLOAD_VERSION}"
        )
    if not isinstance(payload_json, str):
        raise AwardDeadlinePayloadError("stored payload is not text")
    try:
        payload = json.loads(payload_json)
    except (TypeError, ValueError) as exc:
        raise AwardDeadlinePayloadError("stored payload is not valid JSON") from exc
    _validate_payload(payload, AwardDeadlinePayloadError)
    try:
        canonical = _canonical_json(payload)
    except AwardDeadlineUsageError as exc:
        raise AwardDeadlinePayloadError("stored payload is not JSON-safe") from exc
    if canonical != payload_json:
        raise AwardDeadlinePayloadError("stored payload is not canonical JSON")

    if payload["award_id"] != award_id:
        raise AwardDeadlinePayloadError("stored award id does not match its row")
    if payload["precision"] != precision:
        raise AwardDeadlinePayloadError("stored precision does not match its row")
    if payload["iso_value"] != iso_value:
        raise AwardDeadlinePayloadError("stored ISO value does not match its row")
    source = payload["source"]
    if source is None:
        if source_reference is not None or source_version is not None:
            raise AwardDeadlinePayloadError("stored source does not match its row")
    else:
        if source_reference != source["reference"] or source_version != source["version"]:
            raise AwardDeadlinePayloadError("stored source does not match its row")
    return payload


def _read_record(
    conn: sqlite3.Connection, award_id: str
) -> dict[str, Any] | None:
    try:
        row = conn.execute(
            f"SELECT {_RECORD_COLUMNS}"
            f" FROM {_RECORDS_TABLE} WHERE award_id = ?",
            (award_id,),
        ).fetchone()
    except sqlite3.DatabaseError as exc:
        raise AwardDeadlineSchemaError(
            "scholarship deadline records are unreadable"
        ) from exc
    if row is None:
        return None
    return _model_from_row(row)


# --- public API -------------------------------------------------------------

def save_award_deadline(
    conn: sqlite3.Connection,
    *,
    award_id: str,
    display_name: str,
    precision: str,
    deadline: date | datetime | None = None,
    source: SourceReference | None = None,
) -> dict[str, Any]:
    """Atomically persist one award deadline record and return its read model.

    ``award_id`` is the explicit, caller-owned unique identity. ``display_name``
    is the award's human-readable display name. ``precision`` is exactly one of
    ``unknown`` (no known deadline: carries no value and no ISO), ``date``
    (a plain :class:`datetime.date`) or ``instant`` (a timezone-aware
    :class:`datetime.datetime`). For a known deadline, ``deadline`` is
    mandatory and must match the declared precision; the stored ``iso_value``
    is the original ISO value, retaining the supplied offset for instants.
    A known deadline requires a caller-supplied :class:`SourceReference`;
    an unknown deadline may carry no source.

    Re-saving the same ``award_id`` with the same canonical payload is
    idempotent and returns the stored read model without writing. Any
    different payload for the same id raises
    :class:`AwardDeadlineConflictError` without overwriting the row. No
    status, eligibility or award selection is computed or persisted.

    The caller owns the connection and its transaction; see the module
    docstring for savepoint/durability semantics.

    Raises:
        AwardDeadlineUsageError: for an invalid connection, argument or value.
        AwardDeadlineConflictError: for an id reused with a different payload.
        AwardDeadlineSchemaError: for an incomplete, malformed or newer
            namespaced schema.
    """
    _require_connection(conn)

    payload = _build_payload(award_id, display_name, precision, deadline, source)
    payload_json = _canonical_json(payload)

    with _savepoint(conn):
        if _schema_state(conn) is None:
            _create_schema(conn)

        existing = conn.execute(
            f"SELECT payload_json FROM {_RECORDS_TABLE} WHERE award_id = ?",
            (award_id,),
        ).fetchone()
        if existing is not None:
            if existing[0] != payload_json:
                raise AwardDeadlineConflictError(
                    f"award deadline {award_id!r} already exists with a "
                    "different payload"
                )
            stored = _read_record(conn, award_id)
            if stored is None:
                raise AwardDeadlineSchemaError(
                    "existing award deadline could not be read back"
                )
            return stored

        try:
            conn.execute(
                f"INSERT INTO {_RECORDS_TABLE} ("
                "  award_id, precision, iso_value, source_reference,"
                "  source_version, payload_version, payload_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    payload["award_id"],
                    payload["precision"],
                    payload["iso_value"],
                    payload["source"]["reference"] if payload["source"] else None,
                    payload["source"]["version"] if payload["source"] else None,
                    PAYLOAD_VERSION,
                    payload_json,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raced = conn.execute(
                f"SELECT payload_json FROM {_RECORDS_TABLE} WHERE award_id = ?",
                (award_id,),
            ).fetchone()
            if raced is not None:
                if raced[0] == payload_json:
                    stored = _read_record(conn, award_id)
                    if stored is not None:
                        return stored
                    raise AwardDeadlineSchemaError(
                        "replayed award deadline could not be read back"
                    ) from exc
                raise AwardDeadlineConflictError(
                    f"award deadline {award_id!r} already exists with a "
                    "different payload"
                ) from exc
            raise

        stored = _read_record(conn, award_id)
        if stored is None:
            raise AwardDeadlineSchemaError(
                "saved award deadline could not be read back"
            )
        return stored


def get_award_deadline(
    conn: sqlite3.Connection, award_id: str
) -> dict[str, Any] | None:
    """Return one stored award deadline read model, or ``None`` when absent.

    Reads are plain ``SELECT`` statements: they create no schema, never
    commit, roll back or close the caller-owned connection, and do not
    touch the global ``user_version`` pragma or any other table. An absent
    schema reads as ``None``.
    """
    _require_connection(conn)
    _text(award_id, "award_id", AwardDeadlineUsageError)
    if _schema_state(conn) is None:
        return None
    return _read_record(conn, award_id)


def list_award_deadlines(
    conn: sqlite3.Connection,
    *,
    limit: int = _DEFAULT_PAGE_LIMIT,
    after_award_id: str | None = None,
) -> dict[str, Any]:
    """Return one bounded page of stored award deadline read models.

    Items are ordered by ``award_id`` ascending, the same total order the
    keyset continuation uses. ``limit`` must be an integer in ``1..50``
    (``bool`` is not an integer here) and defaults to 20. When
    ``after_award_id`` is supplied, it is the last id of the previous page
    and only rows with a strictly greater ``award_id`` are read.
    ``next_after_award_id`` is the last returned id when another page
    exists, otherwise ``None``.

    Reads are plain ``SELECT`` statements: they create no schema, never
    commit, roll back or close the caller-owned connection, and do not
    touch the global ``user_version`` pragma or any other table. An absent
    schema reads as an empty page.
    """
    _require_connection(conn)
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= _MAX_PAGE_LIMIT
    ):
        raise AwardDeadlineUsageError(
            f"limit must be an integer in 1..{_MAX_PAGE_LIMIT}"
        )
    if after_award_id is not None:
        _text(after_award_id, "after_award_id", AwardDeadlineUsageError)

    if _schema_state(conn) is None:
        return {"items": [], "next_after_award_id": None}

    sql = f"SELECT {_RECORD_COLUMNS} FROM {_RECORDS_TABLE}"
    parameters: list[object] = []
    if after_award_id is not None:
        sql += " WHERE award_id > ?"
        parameters.append(after_award_id)
    sql += " ORDER BY award_id ASC LIMIT ?"
    parameters.append(limit + 1)

    try:
        rows = conn.execute(sql, parameters).fetchall()
    except sqlite3.DatabaseError as exc:
        raise AwardDeadlineSchemaError(
            "scholarship deadline records are unreadable"
        ) from exc

    # Only the requested page is decoded; the extra row exists solely to
    # prove a continuation is available and to anchor it on the last
    # *returned* position.
    items = [_model_from_row(row) for row in rows[:limit]]
    next_after_award_id = items[-1]["award_id"] if len(rows) > limit else None
    return {"items": items, "next_after_award_id": next_after_award_id}
