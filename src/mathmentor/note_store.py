"""Caller-transaction storage for notebook notes (NOTES-02A/B/C).

Scope
-----
This is the persistence slice for learner notebook notes: create one note
under an explicit caller-supplied id, read one note by that id, replace one
note's title/body under a revision-checked compare-and-swap, and list bounded
pages of note summaries for a future notebook UI. A list never selects or
returns the body. There is no delete operation, no application wiring, no
schema creation, no migration runner and no schema version yet. A version
bump is deliberately deferred because it has to be coordinated with
backup/export.

Table contract
--------------
The caller owns the schema and must already have created::

    learner_notes(
        note_id TEXT PRIMARY KEY NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 1)
    )

This module never creates, alters or drops that table or any other table.
On a database without the table, SQLite's own ``no such table`` error
propagates unchanged.

Identity
--------
``note_id`` is caller-supplied and must already be the exact canonical
lower-case UUID v4 text (``xxxxxxxx-xxxx-4xxx-[89ab]xxx-xxxxxxxxxxxx``).
Uppercase, braced, ``urn:uuid:``, hyphenless and non-v4 values are rejected
with :class:`NoteIdError`; nothing is normalized or rewritten.

Fields and revision
-------------------
Titles and bodies are validated and normalized by
:func:`mathmentor.note_fields.validate_note_fields`: the title is trimmed of
surrounding whitespace, CRLF and bare CR in the body become LF, and all
other text is stored exactly as supplied. A
:class:`mathmentor.note_fields.NoteFieldsError` propagates unchanged. A newly
created note starts at ``revision = 1``; revisions are positive integers no
greater than :data:`MAX_REVISION` (``2**53 - 1``). Stored rows are decoded
under the same contract: a stored ``note_id`` that is not canonical or a
stored revision outside that range raises :class:`NoteCorruptError` with a
fixed message that echoes no stored value.

Revision-checked updates
------------------------
:func:`update_note` replaces the validated title/body only when the stored
row is still at ``expected_revision``. ``expected_revision`` must be a real
``int`` (``bool`` is rejected) in ``INITIAL_REVISION..MAX_REVISION``. A
successful change increments the revision by exactly one and returns the new
record. Repeating the call with a payload that normalizes to the stored
values is a no-op that returns the unchanged record. A different stored
revision raises :class:`NoteConflictError` even when the payload is
identical, a missing id returns ``None``, and a differing payload at
:data:`MAX_REVISION` raises :class:`NoteUsageError` because the revision
cannot be incremented. The write is one parameterized
``UPDATE ... RETURNING`` statement guarded by both the note id and the
expected revision, so a stale call never overwrites a newer row.

Bounded summary listing
----------------------
:func:`list_notes` returns a frozen :class:`NotePage` of at most ``limit``
:class:`NoteSummary` records ordered by ascending binary ``note_id``. It
selects only ``note_id``, ``title`` and ``revision``: the body is never
selected or returned and no count query runs. ``limit`` is a strict ``int``
in ``1..50`` (``bool`` is rejected) and defaults to
:data:`DEFAULT_LIST_LIMIT`. ``after_id`` is ``None`` for the first page or
must be the canonical id of the last summary already shown; the next page
contains only rows with a strictly greater ``note_id``. The query reads one
row beyond the page: ``next_after_id`` is the last returned id exactly when
that extra row exists, otherwise ``None``. Every fetched row is validated
like a detail read and a malformed row raises :class:`NoteCorruptError`
without echoing stored text. The read is a plain ``SELECT`` and creates no
schema.

Idempotency and conflicts (create)
----------------------------------
Creating the same ``note_id`` with the same validated title and body is
idempotent: the targeted ``INSERT ... ON CONFLICT(note_id) DO NOTHING``
writes nothing and the stored record is returned. Reusing the id with any
different validated title or body raises :class:`NoteConflictError` and
never overwrites the row. Only a ``note_id`` conflict is absorbed;
unrelated SQLite constraint errors propagate untouched.

Transaction ownership
---------------------
``conn`` is the caller's open :class:`sqlite3.Connection`. This module never
opens a database, never commits, rolls back, closes or changes the isolation
level of that connection. Writes join the caller's transaction and become
durable only when the caller commits; a caller rollback removes them. Reads
are plain ``SELECT`` statements that create no schema.

Reads decode rows by column position, so they behave the same whether
``conn.row_factory`` is the default tuple factory or :class:`sqlite3.Row`.
"""
from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from typing import cast

from .note_fields import validate_note_fields

__all__ = [
    "DEFAULT_LIST_LIMIT",
    "INITIAL_REVISION",
    "MAX_LIST_LIMIT",
    "MAX_REVISION",
    "NoteConflictError",
    "NoteCorruptError",
    "NoteIdError",
    "NotePage",
    "NoteRecord",
    "NoteStoreError",
    "NoteSummary",
    "NoteUsageError",
    "create_note",
    "get_note",
    "list_notes",
    "update_note",
]

#: Revision assigned to a newly created note.
INITIAL_REVISION = 1

#: Largest accepted revision and therefore the largest value ``revision + 1``
#: may reach: ``2**53 - 1``, the largest exactly representable JSON number.
MAX_REVISION = 9007199254740991

#: Default number of summaries returned by :func:`list_notes`.
DEFAULT_LIST_LIMIT = 20

#: Largest accepted ``limit`` for :func:`list_notes`.
MAX_LIST_LIMIT = 50

_TABLE = "learner_notes"
_COLUMNS = "note_id, title, body, revision"
_SUMMARY_COLUMNS = "note_id, title, revision"

_UPDATE_SQL = (
    f"UPDATE {_TABLE}"
    " SET title = ?, body = ?, revision = revision + 1"
    " WHERE note_id = ? AND revision = ?"
    " AND (title <> ? OR body <> ?)"
    " AND revision < ?"
    f" RETURNING {_COLUMNS}"
)

_LIST_FIRST_SQL = (
    f"SELECT {_SUMMARY_COLUMNS} FROM {_TABLE}"
    " ORDER BY note_id COLLATE BINARY ASC"
    " LIMIT ?"
)

_LIST_AFTER_SQL = (
    f"SELECT {_SUMMARY_COLUMNS} FROM {_TABLE}"
    " WHERE note_id COLLATE BINARY > ?"
    " ORDER BY note_id COLLATE BINARY ASC"
    " LIMIT ?"
)


class NoteStoreError(ValueError):
    """Base error for notebook note storage misuse or corrupt stored data."""


class NoteUsageError(NoteStoreError):
    """The connection or an argument is invalid."""


class NoteIdError(NoteUsageError):
    """The note id is not an exact canonical lower-case UUID v4."""


class NoteConflictError(NoteStoreError):
    """An existing note is at a different revision or has a different payload."""


class NoteCorruptError(NoteStoreError):
    """A stored ``learner_notes`` row is malformed.

    Raised for a wrong-typed column, a stored id that is not a canonical
    lower-case UUID v4 or a stored revision outside
    ``INITIAL_REVISION..MAX_REVISION``. The message is fixed and never echoes
    stored content, and no underlying parsing exception is chained.
    """


@dataclass(frozen=True)
class NoteRecord:
    """One immutable learner notebook note as stored.

    ``revision`` is the stored row revision; it starts at
    :data:`INITIAL_REVISION` for a newly created note.
    """

    note_id: str
    title: str
    body: str
    revision: int


@dataclass(frozen=True)
class NoteSummary:
    """One immutable notebook listing row: id, title and revision.

    The body is deliberately absent: a summary is all that a list page
    returns and all that a listing SQL statement selects.
    """

    note_id: str
    title: str
    revision: int


@dataclass(frozen=True)
class NotePage:
    """One immutable page of notebook summaries.

    ``next_after_id`` is the ``note_id`` of the last returned summary exactly
    when another stored row exists beyond this page; otherwise it is ``None``.
    """

    items: tuple[NoteSummary, ...]
    next_after_id: str | None


# --- validation helpers ------------------------------------------------------

def _require_connection(conn: object) -> sqlite3.Connection:
    if not isinstance(conn, sqlite3.Connection):
        raise NoteUsageError(
            "conn must be a caller-owned sqlite3.Connection"
        )
    return conn


def _is_canonical_note_id(value: object) -> bool:
    """Return whether ``value`` is exactly a canonical lower-case UUID v4.

    Parsing failures are contained in this predicate so callers can raise a
    content-free error without an underlying parsing exception in the chain.
    """
    if not isinstance(value, str):
        return False
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return (
        parsed.version == 4
        and parsed.variant == uuid.RFC_4122
        and str(parsed) == value
    )


def _canonical_note_id(value: object) -> str:
    """Return ``value`` unchanged when it is a canonical lower-case UUID v4.

    No repair or normalization is attempted: the parsed UUID's canonical
    text must match the input character for character.
    """
    if not isinstance(value, str):
        raise NoteIdError(
            "note_id must be a string containing a canonical lower-case UUID v4"
        )
    if not _is_canonical_note_id(value):
        raise NoteIdError(
            f"note_id {value!r} is not a canonical lower-case UUID v4"
        )
    return value


def _require_revision(value: object) -> int:
    """Return ``value`` as a strict ``int`` in ``1..MAX_REVISION``.

    ``bool`` is a subclass of ``int`` but is not a valid revision, so it is
    rejected explicitly.
    """
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < INITIAL_REVISION
        or value > MAX_REVISION
    ):
        raise NoteUsageError(
            "expected_revision must be an int in "
            f"{INITIAL_REVISION}..{MAX_REVISION}, got {value!r}"
        )
    return value


def _require_limit(value: object) -> int:
    """Return ``value`` as a strict ``int`` in ``1..MAX_LIST_LIMIT``.

    ``bool`` is a subclass of ``int`` but is not a valid page size, so it is
    rejected explicitly.
    """
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 1
        or value > MAX_LIST_LIMIT
    ):
        raise NoteUsageError(
            f"limit must be an int in 1..{MAX_LIST_LIMIT}, got {value!r}"
        )
    return value


# --- row decoding ------------------------------------------------------------

_STORED_CORRUPT_MESSAGE = "stored learner note row is malformed"


def _decode_stored_identity(
    note_id: object,
    revision: object,
) -> tuple[str, int]:
    """Decode the stored id and revision shared by records and summaries.

    A stored row must satisfy the same identity contract as caller input: an
    exact canonical lower-case UUID v4 ``note_id`` and a strict ``int``
    revision in ``INITIAL_REVISION..MAX_REVISION``. Any violation raises
    :class:`NoteCorruptError` with a fixed message that echoes no stored value
    and chains no parsing exception.
    """
    if not _is_canonical_note_id(note_id):
        raise NoteCorruptError(_STORED_CORRUPT_MESSAGE)
    if (
        isinstance(revision, bool)
        or not isinstance(revision, int)
        or revision < INITIAL_REVISION
        or revision > MAX_REVISION
    ):
        raise NoteCorruptError(_STORED_CORRUPT_MESSAGE)
    return cast(str, note_id), revision


def _record_from_row(row: tuple[object, ...] | sqlite3.Row) -> NoteRecord:
    """Decode one ``(note_id, title, body, revision)`` row by position.

    Positional access deliberately does not depend on the connection's
    ``row_factory``: both a plain tuple and :class:`sqlite3.Row` support it.
    """
    note_id, revision = _decode_stored_identity(row[0], row[3])
    title = row[1]
    body = row[2]

    if not isinstance(title, str) or not isinstance(body, str):
        raise NoteCorruptError("stored learner note has non-text columns")
    return NoteRecord(
        note_id=note_id,
        title=title,
        body=body,
        revision=revision,
    )


def _summary_from_row(
    row: tuple[object, ...] | sqlite3.Row,
) -> NoteSummary:
    """Decode one ``(note_id, title, revision)`` row by position.

    The id and revision checks are shared with :func:`_record_from_row`; only
    the body, which a summary never selects, is omitted. Error messages name
    the malformed columns and never echo the stored title or id.
    """
    note_id, revision = _decode_stored_identity(row[0], row[2])
    title = row[1]

    if not isinstance(title, str):
        raise NoteCorruptError(
            "stored learner note summary has non-text columns"
        )
    return NoteSummary(
        note_id=note_id,
        title=title,
        revision=revision,
    )


def _read_note(
    conn: sqlite3.Connection, note_id: str
) -> NoteRecord | None:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM {_TABLE} WHERE note_id = ?",
        (note_id,),
    ).fetchone()
    if row is None:
        return None
    return _record_from_row(row)


# --- public API --------------------------------------------------------------

def create_note(
    conn: sqlite3.Connection,
    note_id: str,
    title: str,
    body: str,
) -> NoteRecord:
    """Create one notebook note and return the stored record.

    ``note_id`` must be exactly a canonical lower-case UUID v4 and is used
    verbatim as the primary key. ``title`` and ``body`` are validated and
    normalized by :func:`mathmentor.note_fields.validate_note_fields` before
    any SQL runs. A new note is stored with ``revision = 1``.

    Repeating the call with the same id and the same validated title/body is
    idempotent and returns the existing stored record without modifying it.
    Any different validated title or body raises :class:`NoteConflictError`;
    the existing row is left untouched. Only ``note_id`` uniqueness is
    absorbed by the targeted ``ON CONFLICT`` clause — unrelated SQLite
    errors (including other constraint failures) propagate unchanged.

    The caller owns the connection, the schema and the transaction. This
    function never commits, rolls back or closes ``conn`` and never creates
    the table.

    Raises:
        NoteUsageError: when ``conn`` is not a :class:`sqlite3.Connection`.
        NoteIdError: when ``note_id`` is not an exact canonical lower-case
            UUID v4.
        mathmentor.note_fields.NoteFieldsError: when the title or body is
            invalid.
        NoteConflictError: when the id already exists with a different
            validated payload.
        NoteCorruptError: when the stored row read back is malformed.
        sqlite3.Error: for schema or unrelated database failures, including
            a missing ``learner_notes`` table.
    """
    _require_connection(conn)
    canonical_id = _canonical_note_id(note_id)
    fields = validate_note_fields(title, body)

    conn.execute(
        f"INSERT INTO {_TABLE} ({_COLUMNS}) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(note_id) DO NOTHING",
        (canonical_id, fields.title, fields.body, INITIAL_REVISION),
    )

    stored = _read_note(conn, canonical_id)
    if stored is None:
        raise NoteStoreError(
            "learner note was not readable immediately after create; "
            "the caller-owned schema is inconsistent"
        )
    if stored.title != fields.title or stored.body != fields.body:
        raise NoteConflictError(
            f"learner note {canonical_id!r} already exists with a "
            "different payload"
        )
    return stored


def get_note(
    conn: sqlite3.Connection,
    note_id: str,
) -> NoteRecord | None:
    """Return one stored notebook note, or ``None`` when the id is absent.

    ``note_id`` must be exactly a canonical lower-case UUID v4; it is used
    verbatim in a parameterized ``SELECT``. The read is independent of
    ``conn.row_factory`` and creates no schema. The caller owns the
    connection and its transaction; this function never commits, rolls back
    or closes ``conn``.

    Raises:
        NoteUsageError: when ``conn`` is not a :class:`sqlite3.Connection`.
        NoteIdError: when ``note_id`` is not an exact canonical lower-case
            UUID v4.
        NoteCorruptError: when the stored row is malformed.
        sqlite3.Error: for schema or unrelated database failures, including
            a missing ``learner_notes`` table.
    """
    _require_connection(conn)
    canonical_id = _canonical_note_id(note_id)
    return _read_note(conn, canonical_id)


def update_note(
    conn: sqlite3.Connection,
    note_id: str,
    expected_revision: int,
    title: str,
    body: str,
) -> NoteRecord | None:
    """Replace a note's validated title/body at an expected revision.

    The title and body are validated and normalized by
    :func:`mathmentor.note_fields.validate_note_fields` before any SQL runs.
    ``expected_revision`` must be a real ``int`` (not ``bool``) in
    ``INITIAL_REVISION..MAX_REVISION``.

    The update is an atomic compare-and-swap: one parameterized
    ``UPDATE ... RETURNING`` statement changes the row only when ``note_id``
    exists *and* is still at ``expected_revision`` and the normalized payload
    differs. A changed note is returned with ``revision + 1``.

    An identical normalized payload at the expected revision is a no-op that
    returns the unchanged stored record. An existing note at any other
    revision raises :class:`NoteConflictError` even when the payload is
    identical; a stale call never writes. A missing id returns ``None``. A
    changed payload when the stored revision is already :data:`MAX_REVISION`
    raises :class:`NoteUsageError` rather than inventing an out-of-range
    revision. An identical payload at :data:`MAX_REVISION` still returns the
    unchanged record.

    The caller owns the connection, the schema and the transaction. This
    function never commits, rolls back or closes ``conn`` and never creates
    the table.

    Raises:
        NoteUsageError: when ``conn`` is not a :class:`sqlite3.Connection`,
            when ``expected_revision`` is not a strict ``int`` in
            ``1..MAX_REVISION``, or when a differing payload cannot be
            stored because the note is at :data:`MAX_REVISION`.
        NoteIdError: when ``note_id`` is not an exact canonical lower-case
            UUID v4.
        mathmentor.note_fields.NoteFieldsError: when the title or body is
            invalid.
        NoteConflictError: when the stored note revision differs from
            ``expected_revision``.
        NoteCorruptError: when the stored row is malformed.
        sqlite3.Error: for schema or unrelated database failures, including
            a missing ``learner_notes`` table or a trigger that aborts the
            update.
    """
    _require_connection(conn)
    canonical_id = _canonical_note_id(note_id)
    revision = _require_revision(expected_revision)
    fields = validate_note_fields(title, body)

    row = conn.execute(
        _UPDATE_SQL,
        (
            fields.title,
            fields.body,
            canonical_id,
            revision,
            fields.title,
            fields.body,
            MAX_REVISION,
        ),
    ).fetchone()
    if row is not None:
        return _record_from_row(row)

    current = _read_note(conn, canonical_id)
    if current is None:
        return None
    if current.revision != revision:
        raise NoteConflictError(
            f"learner note {canonical_id!r} is at revision "
            f"{current.revision}, not the expected revision {revision}"
        )
    if current.title == fields.title and current.body == fields.body:
        return current
    if revision >= MAX_REVISION:
        raise NoteUsageError(
            f"learner note {canonical_id!r} is at the maximum revision "
            f"{MAX_REVISION}; a changed payload cannot be stored"
        )
    raise NoteStoreError(
        f"learner note {canonical_id!r} did not change at revision "
        f"{revision}; the caller-owned schema or a trigger prevented the update"
    )


def list_notes(
    conn: sqlite3.Connection,
    *,
    limit: int = DEFAULT_LIST_LIMIT,
    after_id: str | None = None,
) -> NotePage:
    """Return one bounded page of notebook summaries in ascending id order.

    ``limit`` must be a strict ``int`` (``bool`` is rejected) in
    ``1..MAX_LIST_LIMIT`` and defaults to :data:`DEFAULT_LIST_LIMIT`.
    ``after_id`` is ``None`` for the first page or exactly a canonical
    lower-case UUID v4; it is the last ``next_after_id`` already shown and is
    excluded from the result. The read is a keyset query over ascending
    binary ``note_id``, so an unknown but canonical cursor is valid.

    The statement selects only ``note_id``, ``title`` and ``revision``. No
    body is selected or returned, no count query runs and no SQL mutates the
    database. One extra row is fetched: ``next_after_id`` is the last returned
    id exactly when that extra row exists, otherwise ``None``. Every fetched
    row is validated like a detail read; a malformed row raises
    :class:`NoteCorruptError` without echoing stored text.

    The caller owns the connection, the schema and the transaction. This
    function never commits, rolls back or closes ``conn`` and never creates
    the table.

    Raises:
        NoteUsageError: when ``conn`` is not a :class:`sqlite3.Connection` or
            ``limit`` is not a strict ``int`` in ``1..MAX_LIST_LIMIT``.
        NoteIdError: when ``after_id`` is neither ``None`` nor an exact
            canonical lower-case UUID v4.
        NoteCorruptError: when a fetched row is malformed.
        sqlite3.Error: for schema or unrelated database failures, including
            a missing ``learner_notes`` table.
    """
    _require_connection(conn)
    page_limit = _require_limit(limit)
    cursor = None if after_id is None else _canonical_note_id(after_id)

    if cursor is None:
        rows = conn.execute(_LIST_FIRST_SQL, (page_limit + 1,)).fetchall()
    else:
        rows = conn.execute(
            _LIST_AFTER_SQL,
            (cursor, page_limit + 1),
        ).fetchall()

    summaries = tuple(_summary_from_row(row) for row in rows)
    has_extra = len(summaries) > page_limit
    items = summaries[:page_limit]
    return NotePage(
        items=items,
        next_after_id=items[-1].note_id if has_extra else None,
    )
