"""TDD tests for the NOTES-02A/B/C caller-transaction note store.

Contract under test:
* the only storage handle is a caller-owned ``sqlite3.Connection``; the store
  never opens a database, commits, rolls back, closes the connection or
  creates the ``learner_notes`` schema;
* ``create_note`` validates a canonical lower-case UUID v4 note id and the
  title/body pair through ``mathmentor.note_fields``;
* ``update_note`` replaces a validated payload only when the stored
  revision still equals ``expected_revision``, increments the revision by
  exactly one, treats an identical normalized payload as a no-op, rejects
  a stale revision with ``NoteConflictError``, returns ``None`` for a
  missing id, and refuses to increment past ``MAX_REVISION``;
* a new note is stored with ``revision = 1`` and read back as a frozen
  ``NoteRecord(note_id, title, body, revision)``;
* the exact normalized plain text (trimmed title, LF-only body, every other
  character preserved) survives a real close/reopen;
* repeating the same id and validated payload is idempotent, while a changed
  validated payload raises ``NoteConflictError`` and never overwrites;
* only the targeted ``note_id`` conflict is absorbed: unrelated SQLite
  constraint errors propagate unchanged;
* a caller rollback removes the note because the store never commits;
* reads use explicit columns and positional decoding, so they work with both
  the default tuple factory and ``sqlite3.Row``;
* a missing table is not created by either operation;
* ``list_notes`` returns at most ``limit`` frozen ``NoteSummary`` rows in
  ascending binary ``note_id`` order with a keyset ``after_id`` cursor,
  reads no body, runs no count query and never mutates SQL;
* a list cursor is the last returned id exactly when another row exists;
  strict ``int`` limits outside 1..50 and non-canonical cursors are rejected;
* a malformed selected summary row fails closed with ``NoteCorruptError``
  without echoing stored content;
* synthetic fixtures only, on a disposable ``tmp_path`` database.
"""
from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from dataclasses import FrozenInstanceError, fields

import pytest

from mathmentor import note_store
from mathmentor.note_fields import NoteFieldsError
from mathmentor.note_store import (
    MAX_REVISION,
    NoteConflictError,
    NoteCorruptError,
    NoteIdError,
    NoteRecord,
    NoteUsageError,
    create_note,
    get_note,
    update_note,
)

SCHEMA = """
CREATE TABLE learner_notes (
    note_id TEXT PRIMARY KEY NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 1)
)
"""

TITLE = "Synthetic note"
BODY = "Synthetic body."


def _note_id(value: int) -> str:
    """Return a deterministic canonical lower-case UUID v4 string."""
    return str(uuid.UUID(int=value, version=4))


def _count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM learner_notes").fetchone()[0]


def _raw_row(conn: sqlite3.Connection, note_id: str):
    return conn.execute(
        "SELECT note_id, title, body, revision FROM learner_notes"
        " WHERE note_id = ?",
        (note_id,),
    ).fetchone()


def _insert_raw(
    conn: sqlite3.Connection,
    note_id: str,
    title: str,
    body: str,
    revision: int,
) -> None:
    """Seed a row directly, as a caller that owns the schema may do."""
    conn.execute(
        "INSERT INTO learner_notes (note_id, title, body, revision)"
        " VALUES (?, ?, ?, ?)",
        (note_id, title, body, revision),
    )


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "learner-notes.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.execute(SCHEMA)
        connection.commit()
        yield connection
    finally:
        connection.close()


# --- create and read model ---------------------------------------------------

def test_create_note_returns_frozen_record_with_initial_revision(conn):
    note_id = _note_id(1)

    record = create_note(conn, note_id, "  First note  ", "Line one\nLine two")

    assert record == NoteRecord(
        note_id=note_id,
        title="First note",
        body="Line one\nLine two",
        revision=1,
    )
    assert record.revision == 1
    assert get_note(conn, note_id) == record

    with pytest.raises(FrozenInstanceError):
        record.title = "changed"  # type: ignore[misc]


def test_get_note_returns_none_for_an_absent_id(conn):
    assert get_note(conn, _note_id(9)) is None


def test_get_note_fails_closed_on_a_stored_revision_above_max_revision(conn):
    note_id = _note_id(1)
    _insert_raw(
        conn,
        note_id,
        "SECRET-TITLE",
        "SECRET-BODY-CONTENT",
        MAX_REVISION + 1,
    )

    with pytest.raises(NoteCorruptError) as excinfo:
        get_note(conn, note_id)

    message = str(excinfo.value)
    assert "SECRET" not in message
    assert note_id not in message
    assert str(MAX_REVISION + 1) not in message
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None


def test_get_note_fails_closed_on_a_non_canonical_stored_id(tmp_path):
    path = tmp_path / "nocase-detail.sqlite3"
    stored_id = _valid_id().upper()

    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "CREATE TABLE learner_notes ("
            " note_id TEXT PRIMARY KEY NOT NULL COLLATE NOCASE,"
            " title TEXT NOT NULL,"
            " body TEXT NOT NULL,"
            " revision INTEGER NOT NULL CHECK (revision >= 1)"
            ")"
        )
        _insert_raw(conn, stored_id, "SECRET-TITLE", "SECRET-BODY-CONTENT", 1)

        with pytest.raises(NoteCorruptError) as excinfo:
            get_note(conn, stored_id.lower())

    message = str(excinfo.value)
    assert "SECRET" not in message
    assert stored_id not in message
    assert stored_id.lower() not in message
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None


# --- exact normalized plain text across a real reopen ------------------------

def test_note_survives_reopen_with_exact_normalized_plaintext(tmp_path):
    path = tmp_path / "reopened.sqlite3"
    note_id = _note_id(1)
    title = "  Équations différentielles — 微分方程式  "
    body = (
        "Résumé:\r\n"
        "π ≈ 3.14159\r"
        "数学 📐\n"
        "\tindented  \n"
        "<b>&amp;</b>\r\n"
    )
    expected_title = "Équations différentielles — 微分方程式"
    expected_body = (
        "Résumé:\n"
        "π ≈ 3.14159\n"
        "数学 📐\n"
        "\tindented  \n"
        "<b>&amp;</b>\n"
    )

    with closing(sqlite3.connect(path)) as first:
        first.execute(SCHEMA)
        first.commit()
        created = create_note(first, note_id, title, body)
        first.commit()

    assert created.title == expected_title
    assert created.body == expected_body
    assert created.revision == 1

    with closing(sqlite3.connect(path)) as reopened:
        assert get_note(reopened, note_id) == created
        assert _raw_row(reopened, note_id) == (
            note_id,
            expected_title,
            expected_body,
            1,
        )


def test_body_keeps_leading_trailing_whitespace_and_tabs(conn):
    note_id = _note_id(1)
    body = "  leading\n\n\ttabbed line\ntrailing  \n"

    created = create_note(conn, note_id, TITLE, body)
    stored = get_note(conn, note_id)

    assert created.body == body
    assert stored is not None
    assert stored.body == body


# --- idempotency -------------------------------------------------------------

def test_same_id_with_same_validated_payload_is_idempotent(conn):
    note_id = _note_id(1)

    first = create_note(conn, note_id, "  Same title  ", "one\r\ntwo")
    second = create_note(conn, note_id, "Same title", "one\ntwo")

    assert second == first
    assert second.revision == 1
    assert _count(conn) == 1
    assert _raw_row(conn, note_id) == (
        note_id,
        "Same title",
        "one\ntwo",
        1,
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"title": "Different title"},
        {"body": "Different body."},
        {"title": "Different title", "body": "Different body."},
    ],
)
def test_same_id_with_changed_payload_raises_conflict(conn, changed):
    note_id = _note_id(1)
    original = create_note(conn, note_id, TITLE, BODY)
    payload = {"title": TITLE, "body": BODY, **changed}

    with pytest.raises(NoteConflictError):
        create_note(conn, note_id, payload["title"], payload["body"])

    assert get_note(conn, note_id) == original
    assert _count(conn) == 1


def test_idempotency_and_conflict_survive_a_reopen(tmp_path):
    path = tmp_path / "reopen-conflict.sqlite3"
    note_id = _note_id(1)

    with closing(sqlite3.connect(path)) as first:
        first.execute(SCHEMA)
        first.commit()
        created = create_note(first, note_id, TITLE, BODY)
        first.commit()

    with closing(sqlite3.connect(path)) as reopened:
        assert create_note(reopened, note_id, TITLE, BODY) == created

        with pytest.raises(NoteConflictError):
            create_note(reopened, note_id, "Changed title", BODY)

        assert get_note(reopened, note_id) == created


# --- caller-owned transaction ------------------------------------------------

def test_caller_rollback_removes_the_created_note(conn):
    note_id = _note_id(1)

    created = create_note(conn, note_id, TITLE, BODY)
    assert get_note(conn, note_id) == created

    conn.rollback()

    assert get_note(conn, note_id) is None
    assert _count(conn) == 0


class _NoTransactionConnection(sqlite3.Connection):
    def commit(self) -> None:
        raise AssertionError("note_store must not commit")

    def rollback(self) -> None:
        raise AssertionError("note_store must not roll back")


def test_store_never_calls_commit_or_rollback(tmp_path):
    path = tmp_path / "no-transaction-calls.sqlite3"
    note_id = _note_id(1)

    with closing(
        sqlite3.connect(
            path,
            factory=_NoTransactionConnection,
            isolation_level=None,
        )
    ) as conn:
        conn.execute(SCHEMA)
        created = create_note(conn, note_id, TITLE, BODY)
        assert get_note(conn, note_id) == created


# --- targeted conflict handling ---------------------------------------------

def test_unrelated_unique_constraint_error_is_not_swallowed(conn):
    conn.execute(
        "CREATE UNIQUE INDEX learner_notes_title_unique"
        " ON learner_notes(title)"
    )
    first_id = _note_id(1)
    second_id = _note_id(2)
    create_note(conn, first_id, "Shared title", "First body.")

    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        create_note(conn, second_id, "Shared title", "Second body.")

    assert not isinstance(excinfo.value, NoteConflictError)
    assert get_note(conn, second_id) is None
    first_stored = get_note(conn, first_id)
    assert first_stored is not None
    assert first_stored.body == "First body."


def test_unrelated_trigger_constraint_error_is_not_swallowed(conn):
    conn.execute(
        "CREATE TRIGGER learner_notes_reject_blocked"
        " BEFORE INSERT ON learner_notes"
        " WHEN NEW.body = 'blocked body'"
        " BEGIN SELECT RAISE(ABORT, 'blocked body'); END"
    )
    note_id = _note_id(1)

    with pytest.raises(sqlite3.IntegrityError, match="blocked body"):
        create_note(conn, note_id, TITLE, "blocked body")

    assert get_note(conn, note_id) is None
    assert _count(conn) == 0


def test_missing_schema_is_never_created(tmp_path):
    path = tmp_path / "empty.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with pytest.raises(sqlite3.OperationalError):
            get_note(conn, _note_id(1))
        with pytest.raises(sqlite3.OperationalError):
            create_note(conn, _note_id(1), TITLE, BODY)

        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        assert tables == []


# --- read model and row factory ---------------------------------------------

def test_create_and_read_work_with_either_row_factory(conn):
    first_id = _note_id(1)
    created = create_note(conn, first_id, TITLE, BODY)

    conn.row_factory = sqlite3.Row
    assert get_note(conn, first_id) == created
    assert create_note(conn, first_id, TITLE, BODY) == created

    second_id = _note_id(2)
    second = create_note(conn, second_id, "Second note", "Second body.")
    assert second.revision == 1
    assert get_note(conn, second_id) == second


# --- invalid ids -------------------------------------------------------------

def _valid_id() -> str:
    # Contains hex letters so that an upper-case variant really differs.
    return _note_id(0xDEADBEEF)


def _with_character_at(value: str, index: int, character: str) -> str:
    return value[:index] + character + value[index + 1 :]


INVALID_IDS = [
    None,
    True,
    7,
    1.5,
    b"00000000-0000-4000-8000-000000000001",
    object(),
    "",
    "   ",
    "not-a-uuid",
    str(uuid.uuid1()),
    _valid_id().upper(),
    "{" + _valid_id() + "}",
    _valid_id().replace("-", ""),
    "urn:uuid:" + _valid_id(),
    _valid_id() + " ",
    _valid_id() + "\n",
    # Same shape, but the version nibble is not 4.
    _with_character_at(_valid_id(), 14, "5"),
    # Same version, but the RFC 4122 variant nibble is not 8/9/a/b.
    _with_character_at(_valid_id(), 19, "0"),
]


@pytest.mark.parametrize("bad_id", INVALID_IDS)
def test_invalid_note_ids_are_rejected_before_any_write(conn, bad_id):
    with pytest.raises(NoteIdError):
        create_note(conn, bad_id, TITLE, BODY)
    with pytest.raises(NoteIdError):
        get_note(conn, bad_id)

    assert _count(conn) == 0


# --- field validation --------------------------------------------------------

@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("two\nlines", BODY),
        ("", BODY),
        ("   ", BODY),
        (TITLE, ""),
        (TITLE, " \r\n\t"),
        (TITLE, "before\x00after"),
    ],
)
def test_invalid_fields_raise_note_fields_error_without_writing(conn, title, body):
    with pytest.raises(NoteFieldsError):
        create_note(conn, _note_id(1), title, body)

    assert _count(conn) == 0


# --- revision-checked update (NOTES-02B) -------------------------------------
#
# ``MAX_REVISION`` is the store's inclusive upper bound: 2**53 - 1, the
# largest integer that a JSON/JavaScript number can represent exactly.

def test_update_changes_payload_and_increments_revision_exactly_once(conn):
    note_id = _note_id(1)
    other_id = _note_id(2)
    created = create_note(conn, note_id, TITLE, BODY)
    other = create_note(conn, other_id, "Other note", "Other body.")
    before = conn.total_changes

    updated = update_note(
        conn,
        note_id,
        created.revision,
        "  Revised title  ",
        "Revised\r\nbody.",
    )

    assert updated == NoteRecord(
        note_id=note_id,
        title="Revised title",
        body="Revised\nbody.",
        revision=2,
    )
    assert conn.total_changes == before + 1
    assert get_note(conn, note_id) == updated
    assert get_note(conn, other_id) == other
    assert _raw_row(conn, note_id) == (
        note_id,
        "Revised title",
        "Revised\nbody.",
        2,
    )


def test_update_increments_from_the_expected_revision_not_from_one(conn):
    note_id = _note_id(1)
    _insert_raw(conn, note_id, TITLE, BODY, 7)
    before = conn.total_changes

    updated = update_note(conn, note_id, 7, "Seventh title", "Seventh body.")

    assert updated.revision == 8
    assert conn.total_changes == before + 1
    assert _raw_row(conn, note_id) == (
        note_id,
        "Seventh title",
        "Seventh body.",
        8,
    )


def test_update_with_identical_normalized_payload_returns_unchanged_record(conn):
    note_id = _note_id(1)
    created = create_note(conn, note_id, "Same title", "one\ntwo")
    before = conn.total_changes

    unchanged = update_note(conn, note_id, 1, "  Same title  ", "one\r\ntwo")

    assert unchanged == created
    assert unchanged.revision == 1
    assert conn.total_changes == before
    assert _raw_row(conn, note_id) == (note_id, "Same title", "one\ntwo", 1)


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("Current title", "Current body."),
        ("Changed title", "Changed body."),
    ],
)
def test_update_with_stale_revision_raises_conflict_without_writing(
    conn, title, body
):
    note_id = _note_id(1)
    create_note(conn, note_id, TITLE, BODY)
    current = update_note(conn, note_id, 1, "Current title", "Current body.")
    before = conn.total_changes

    with pytest.raises(NoteConflictError):
        update_note(conn, note_id, 1, title, body)

    assert conn.total_changes == before
    assert get_note(conn, note_id) == current


@pytest.mark.parametrize("expected_revision", [1, MAX_REVISION])
def test_update_of_a_missing_note_returns_none_without_writing(
    conn, expected_revision
):
    before = conn.total_changes

    assert (
        update_note(conn, _note_id(2), expected_revision, TITLE, BODY) is None
    )

    assert conn.total_changes == before
    assert _count(conn) == 0


def test_update_at_max_revision_with_a_change_raises_usage_error_without_writing(
    conn,
):
    note_id = _note_id(1)
    _insert_raw(conn, note_id, TITLE, BODY, MAX_REVISION)
    before = conn.total_changes

    with pytest.raises(NoteUsageError):
        update_note(conn, note_id, MAX_REVISION, "Changed title", "Changed body.")

    assert conn.total_changes == before
    assert get_note(conn, note_id) == NoteRecord(
        note_id=note_id,
        title=TITLE,
        body=BODY,
        revision=MAX_REVISION,
    )


def test_update_at_max_revision_with_identical_normalized_payload_is_unchanged(
    conn,
):
    note_id = _note_id(1)
    _insert_raw(conn, note_id, "Max title", "one\ntwo", MAX_REVISION)
    before = conn.total_changes

    unchanged = update_note(
        conn, note_id, MAX_REVISION, "  Max title  ", "one\r\ntwo"
    )

    assert unchanged == NoteRecord(
        note_id=note_id,
        title="Max title",
        body="one\ntwo",
        revision=MAX_REVISION,
    )
    assert conn.total_changes == before


def test_update_can_reach_max_revision_then_refuses_to_exceed_it(conn):
    note_id = _note_id(1)
    _insert_raw(conn, note_id, TITLE, BODY, MAX_REVISION - 1)

    reached = update_note(
        conn, note_id, MAX_REVISION - 1, "Last title", "Last body."
    )
    assert reached.revision == MAX_REVISION

    before = conn.total_changes
    with pytest.raises(NoteUsageError):
        update_note(conn, note_id, MAX_REVISION, "Overflow title", "Overflow body.")

    assert conn.total_changes == before
    assert get_note(conn, note_id) == reached


INVALID_REVISIONS = [
    None,
    True,
    False,
    0,
    -1,
    1.0,
    1.5,
    "1",
    b"1",
    object(),
    MAX_REVISION + 1,
    2**53,
    2**63 - 1,
]


@pytest.mark.parametrize("bad_revision", INVALID_REVISIONS)
def test_invalid_expected_revisions_are_rejected_before_any_write(
    conn, bad_revision
):
    note_id = _note_id(1)
    created = create_note(conn, note_id, TITLE, BODY)
    before = conn.total_changes

    with pytest.raises(NoteUsageError):
        update_note(conn, note_id, bad_revision, "Changed title", "Changed body.")

    assert conn.total_changes == before
    assert get_note(conn, note_id) == created


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("two\nlines", BODY),
        ("", BODY),
        ("   ", BODY),
        (TITLE, ""),
        (TITLE, " \r\n\t"),
        (TITLE, "before\x00after"),
    ],
)
def test_update_invalid_fields_raise_note_fields_error_without_writing(
    conn, title, body
):
    note_id = _note_id(1)
    created = create_note(conn, note_id, TITLE, BODY)
    before = conn.total_changes

    with pytest.raises(NoteFieldsError):
        update_note(conn, note_id, 1, title, body)

    assert conn.total_changes == before
    assert get_note(conn, note_id) == created


@pytest.mark.parametrize("bad_id", INVALID_IDS)
def test_update_invalid_note_ids_are_rejected_before_any_write(conn, bad_id):
    before = conn.total_changes

    with pytest.raises(NoteIdError):
        update_note(conn, bad_id, 1, TITLE, BODY)

    assert conn.total_changes == before
    assert _count(conn) == 0


def test_caller_rollback_undoes_an_update(conn):
    note_id = _note_id(1)
    created = create_note(conn, note_id, TITLE, BODY)
    conn.commit()

    updated = update_note(conn, note_id, 1, "Revised title", "Revised body.")
    assert updated.revision == 2

    conn.rollback()

    assert get_note(conn, note_id) == created


def test_update_never_calls_commit_or_rollback(tmp_path):
    path = tmp_path / "update-no-transaction-calls.sqlite3"
    note_id = _note_id(1)

    with closing(
        sqlite3.connect(
            path,
            factory=_NoTransactionConnection,
            isolation_level=None,
        )
    ) as conn:
        conn.execute(SCHEMA)
        create_note(conn, note_id, TITLE, BODY)
        updated = update_note(conn, note_id, 1, "Revised title", "Revised body.")
        assert updated.revision == 2
        assert get_note(conn, note_id) == updated


def test_two_connections_committed_first_edit_makes_second_stale(tmp_path):
    path = tmp_path / "two-connections-update.sqlite3"
    note_id = _note_id(1)

    with closing(sqlite3.connect(path)) as setup:
        setup.execute(SCHEMA)
        create_note(setup, note_id, TITLE, BODY)
        setup.commit()

    with closing(sqlite3.connect(path)) as first, closing(
        sqlite3.connect(path)
    ) as second:
        updated = update_note(first, note_id, 1, "First edit", "First body.")
        first.commit()

        with pytest.raises(NoteConflictError):
            update_note(second, note_id, 1, "Second edit", "Second body.")

        assert second.total_changes == 0
        assert get_note(second, note_id) == updated


def test_update_works_with_either_row_factory(conn):
    note_id = _note_id(1)
    create_note(conn, note_id, TITLE, BODY)

    first = update_note(conn, note_id, 1, "Tuple title", "Tuple body.")
    assert first == NoteRecord(
        note_id=note_id,
        title="Tuple title",
        body="Tuple body.",
        revision=2,
    )

    conn.row_factory = sqlite3.Row
    second = update_note(conn, note_id, 2, "Row title", "Row body.")
    assert second == NoteRecord(
        note_id=note_id,
        title="Row title",
        body="Row body.",
        revision=3,
    )
    assert get_note(conn, note_id) == second

    unchanged = update_note(conn, note_id, 3, "Row title", "Row body.")
    assert unchanged == second


def test_update_missing_schema_is_never_created(tmp_path):
    path = tmp_path / "empty-update.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with pytest.raises(sqlite3.OperationalError):
            update_note(conn, _note_id(1), 1, TITLE, BODY)

        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        assert tables == []


def test_update_treats_sql_metacharacters_as_plain_text(conn):
    note_id = _note_id(1)
    create_note(conn, note_id, TITLE, BODY)
    title = "x' OR '1'='1"
    body = "b'); DROP TABLE learner_notes; --"

    updated = update_note(conn, note_id, 1, title, body)

    assert updated.title == title
    assert updated.body == body
    assert _count(conn) == 1


def test_update_trigger_error_is_not_swallowed(conn):
    conn.execute(
        "CREATE TRIGGER learner_notes_reject_update"
        " BEFORE UPDATE ON learner_notes"
        " WHEN NEW.body = 'blocked body'"
        " BEGIN SELECT RAISE(ABORT, 'blocked body'); END"
    )
    note_id = _note_id(1)
    created = create_note(conn, note_id, TITLE, BODY)

    with pytest.raises(sqlite3.IntegrityError, match="blocked body"):
        update_note(conn, note_id, 1, TITLE, "blocked body")

    assert get_note(conn, note_id) == created


# --- bounded summary listing (NOTES-02C) -------------------------------------
#
# ``list_notes`` is the read-only adapter seam for the future notebook UI:
# a bounded page of frozen summaries in ascending binary ``note_id`` order,
# a keyset cursor that is the last returned id only when another row exists,
# and no body column read, count query or SQL mutation.

LIST_BODY = "Synthetic body that listing must never read or return."


def _seed_list_notes(conn, numbers):
    for number in numbers:
        _insert_raw(
            conn,
            _note_id(number),
            f"Listed note {number}",
            LIST_BODY,
            number,
        )


def _page_ids(page):
    return [item.note_id for item in page.items]


def test_list_notes_paginates_in_ascending_id_order_with_an_exclusive_cursor(
    conn,
):
    _seed_list_notes(conn, [5, 1, 4, 2, 3])

    first = note_store.list_notes(conn, limit=2)

    assert first == note_store.NotePage(
        items=(
            note_store.NoteSummary(_note_id(1), "Listed note 1", 1),
            note_store.NoteSummary(_note_id(2), "Listed note 2", 2),
        ),
        next_after_id=_note_id(2),
    )
    assert all(
        isinstance(item, note_store.NoteSummary) for item in first.items
    )

    second = note_store.list_notes(conn, limit=2, after_id=first.next_after_id)
    assert _page_ids(second) == [_note_id(3), _note_id(4)]
    assert second.next_after_id == _note_id(4)

    third = note_store.list_notes(conn, limit=2, after_id=second.next_after_id)
    assert _page_ids(third) == [_note_id(5)]
    assert third.next_after_id is None


def test_list_notes_pages_cover_every_note_once_without_overlap(conn):
    numbers = [8, 3, 1, 7, 2, 6, 5, 4]
    _seed_list_notes(conn, numbers)
    expected = [_note_id(number) for number in sorted(numbers)]

    seen = []
    cursor = None
    for _ in range(10):
        page = note_store.list_notes(conn, limit=3, after_id=cursor)
        seen.extend(_page_ids(page))
        if page.next_after_id is not None:
            assert page.next_after_id == page.items[-1].note_id
        cursor = page.next_after_id
        if cursor is None:
            break
    else:
        pytest.fail("listing did not reach the end of the notebook")

    assert seen == expected
    assert len(seen) == len(set(seen))


def test_list_notes_defaults_to_twenty_and_cursor_points_at_last_returned(
    conn,
):
    _seed_list_notes(conn, range(1, 23))

    first = note_store.list_notes(conn)

    assert [item.note_id for item in first.items] == [
        _note_id(number) for number in range(1, 21)
    ]
    assert first.next_after_id == _note_id(20)

    second = note_store.list_notes(conn, after_id=first.next_after_id)
    assert _page_ids(second) == [_note_id(21), _note_id(22)]
    assert second.next_after_id is None


def test_list_notes_cursor_is_none_when_the_page_has_no_extra_row(conn):
    _seed_list_notes(conn, [1, 2, 3, 4])

    exact = note_store.list_notes(conn, limit=2, after_id=_note_id(2))

    assert _page_ids(exact) == [_note_id(3), _note_id(4)]
    assert exact.next_after_id is None

    short = note_store.list_notes(conn, limit=10)
    assert _page_ids(short) == [
        _note_id(1),
        _note_id(2),
        _note_id(3),
        _note_id(4),
    ]
    assert short.next_after_id is None


def test_list_notes_empty_table_returns_an_empty_page(conn):
    assert note_store.list_notes(conn) == note_store.NotePage(
        items=(),
        next_after_id=None,
    )


def test_list_notes_accepts_an_unknown_but_canonical_cursor(conn):
    _seed_list_notes(conn, [1, 2, 4, 5])

    after_unknown = note_store.list_notes(
        conn, limit=10, after_id=_note_id(3)
    )

    assert _page_ids(after_unknown) == [_note_id(4), _note_id(5)]
    assert after_unknown.next_after_id is None

    before_first = note_store.list_notes(
        conn, limit=10, after_id=_note_id(0)
    )
    assert _page_ids(before_first) == [
        _note_id(1),
        _note_id(2),
        _note_id(4),
        _note_id(5),
    ]

    past_end = note_store.list_notes(conn, limit=10, after_id=_note_id(99))
    assert past_end == note_store.NotePage(items=(), next_after_id=None)


def test_list_notes_accepts_the_exact_limit_boundaries(conn):
    _seed_list_notes(conn, range(1, 52))

    one = note_store.list_notes(conn, limit=1)
    assert _page_ids(one) == [_note_id(1)]
    assert one.next_after_id == _note_id(1)

    fifty = note_store.list_notes(conn, limit=50)
    assert len(fifty.items) == 50
    assert _page_ids(fifty) == [
        _note_id(number) for number in range(1, 51)
    ]
    assert fifty.next_after_id == _note_id(50)

    remainder = note_store.list_notes(
        conn, limit=50, after_id=fifty.next_after_id
    )
    assert _page_ids(remainder) == [_note_id(51)]
    assert remainder.next_after_id is None


INVALID_LIMITS = [
    0,
    -1,
    51,
    100,
    True,
    False,
    1.0,
    20.0,
    "20",
    b"20",
    None,
    object(),
]


@pytest.mark.parametrize("bad_limit", INVALID_LIMITS)
def test_list_notes_rejects_non_strict_or_out_of_range_limits_before_sql(
    tmp_path, bad_limit
):
    path = tmp_path / "limit-validation.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with pytest.raises(NoteUsageError):
            note_store.list_notes(conn, limit=bad_limit)

        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall() == []


INVALID_CURSORS = [value for value in INVALID_IDS if value is not None]


@pytest.mark.parametrize("bad_after", INVALID_CURSORS)
def test_list_notes_rejects_non_canonical_cursors_before_sql(
    tmp_path, bad_after
):
    path = tmp_path / "cursor-validation.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with pytest.raises(NoteIdError):
            note_store.list_notes(conn, after_id=bad_after)

        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall() == []


def test_list_notes_fails_closed_on_a_non_text_stored_title_without_leaking_content(
    conn,
):
    _insert_raw(conn, _note_id(1), "Visible title", "SECRET-BODY-CONTENT", 1)
    conn.execute(
        "INSERT INTO learner_notes (note_id, title, body, revision)"
        " VALUES (?, ?, ?, ?)",
        (_note_id(2), b"SECRET-TITLE-BYTES", "SECRET-BODY-CONTENT", 1),
    )

    with pytest.raises(NoteCorruptError) as excinfo:
        note_store.list_notes(conn, limit=50)

    message = str(excinfo.value)
    assert "SECRET" not in message
    assert _note_id(1) not in message
    assert _note_id(2) not in message


def test_list_notes_fails_closed_on_a_malformed_lookahead_row(conn):
    _seed_list_notes(conn, [1, 2])
    conn.execute(
        "INSERT INTO learner_notes (note_id, title, body, revision)"
        " VALUES (?, ?, ?, ?)",
        (_note_id(3), b"SECRET-TITLE-BYTES", "SECRET-BODY-CONTENT", 3),
    )

    with pytest.raises(NoteCorruptError) as excinfo:
        note_store.list_notes(conn, limit=2)

    assert "SECRET" not in str(excinfo.value)


def test_list_notes_fails_closed_on_a_non_canonical_stored_id_in_the_lookahead(
    conn,
):
    _seed_list_notes(conn, [1, 2])
    upper_id = _valid_id().upper()
    conn.execute(
        "INSERT INTO learner_notes (note_id, title, body, revision)"
        " VALUES (?, ?, ?, ?)",
        (upper_id, "SECRET-TITLE", "SECRET-BODY-CONTENT", 3),
    )

    with pytest.raises(NoteCorruptError) as excinfo:
        note_store.list_notes(conn, limit=2)

    message = str(excinfo.value)
    assert "SECRET" not in message
    assert upper_id not in message
    assert _note_id(1) not in message
    assert _note_id(2) not in message
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None


def test_list_notes_fails_closed_before_returning_an_invalid_cursor(conn):
    _seed_list_notes(conn, [1])
    upper_id = _valid_id().upper()
    conn.execute(
        "INSERT INTO learner_notes (note_id, title, body, revision)"
        " VALUES (?, ?, ?, ?)",
        (upper_id, "SECRET-TITLE", "SECRET-BODY-CONTENT", 1),
    )
    _seed_list_notes(conn, [0xDEADBEEF])

    with pytest.raises(NoteCorruptError) as excinfo:
        note_store.list_notes(conn, limit=2)

    message = str(excinfo.value)
    assert "SECRET" not in message
    assert upper_id not in message
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None


def test_list_notes_fails_closed_on_a_stored_revision_above_max_revision(conn):
    note_id = _note_id(1)
    _insert_raw(
        conn,
        note_id,
        "SECRET-TITLE",
        "SECRET-BODY-CONTENT",
        MAX_REVISION + 1,
    )

    with pytest.raises(NoteCorruptError) as excinfo:
        note_store.list_notes(conn, limit=50)

    message = str(excinfo.value)
    assert "SECRET" not in message
    assert note_id not in message
    assert str(MAX_REVISION + 1) not in message
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None


def test_list_notes_fails_closed_on_a_non_text_stored_id(conn):
    conn.execute(
        "INSERT INTO learner_notes (note_id, title, body, revision)"
        " VALUES (?, ?, ?, ?)",
        (b"SECRET-ID-BYTES", "Visible title", "SECRET-BODY-CONTENT", 1),
    )

    with pytest.raises(NoteCorruptError) as excinfo:
        note_store.list_notes(conn, limit=50)

    message = str(excinfo.value)
    assert "SECRET" not in message
    assert "Visible title" not in message


@pytest.mark.parametrize("bad_revision", [1.5, "one", 0, -1])
def test_list_notes_fails_closed_on_a_malformed_stored_revision(
    conn, bad_revision
):
    conn.execute("PRAGMA ignore_check_constraints = ON")
    try:
        _insert_raw(
            conn,
            _note_id(1),
            "SECRET-TITLE",
            "SECRET-BODY-CONTENT",
            bad_revision,
        )
    finally:
        conn.execute("PRAGMA ignore_check_constraints = OFF")

    with pytest.raises(NoteCorruptError) as excinfo:
        note_store.list_notes(conn, limit=50)

    message = str(excinfo.value)
    assert "SECRET" not in message
    assert _note_id(1) not in message


def test_list_notes_decodes_summaries_with_either_row_factory(conn):
    _seed_list_notes(conn, [3, 1, 2])

    tuple_page = note_store.list_notes(conn, limit=2)
    assert _page_ids(tuple_page) == [_note_id(1), _note_id(2)]

    conn.row_factory = sqlite3.Row
    row_page = note_store.list_notes(conn, limit=2)

    assert row_page == tuple_page
    assert all(
        isinstance(item, note_store.NoteSummary) for item in row_page.items
    )


def test_note_summary_and_page_are_frozen_and_never_expose_a_body(conn):
    _seed_list_notes(conn, [1])
    page = note_store.list_notes(conn)
    summary = page.items[0]

    assert [field.name for field in fields(note_store.NoteSummary)] == [
        "note_id",
        "title",
        "revision",
    ]
    assert [field.name for field in fields(note_store.NotePage)] == [
        "items",
        "next_after_id",
    ]
    assert isinstance(page.items, tuple)
    assert summary == note_store.NoteSummary(_note_id(1), "Listed note 1", 1)
    assert not hasattr(summary, "body")
    assert not hasattr(page, "body")

    with pytest.raises(FrozenInstanceError):
        summary.title = "changed"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        page.next_after_id = _note_id(2)  # type: ignore[misc]


def test_list_notes_never_reads_the_body_column(conn):
    _seed_list_notes(conn, [1, 2])
    body_reads = []

    def authorizer(action, arg1, arg2, database, trigger):
        if (
            action == sqlite3.SQLITE_READ
            and arg1 == "learner_notes"
            and arg2 == "body"
        ):
            body_reads.append(arg2)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(authorizer)
    try:
        page = note_store.list_notes(conn, limit=50)
    finally:
        conn.set_authorizer(None)

    assert body_reads == []
    assert _page_ids(page) == [_note_id(1), _note_id(2)]


def test_list_notes_runs_one_bounded_select_and_never_mutates(conn):
    _seed_list_notes(conn, [1, 2, 3])
    statements = []
    before = conn.total_changes
    conn.set_trace_callback(statements.append)
    try:
        page = note_store.list_notes(conn, limit=2)
    finally:
        conn.set_trace_callback(None)

    assert conn.total_changes == before
    assert len(statements) == 1
    sql = statements[0].strip()
    lowered = sql.lower()
    assert lowered.startswith("select")
    assert "collate binary" in lowered
    assert "count(" not in lowered
    assert "body" not in lowered
    assert "insert" not in lowered
    assert "update" not in lowered
    assert "delete" not in lowered
    assert _page_ids(page) == [_note_id(1), _note_id(2)]


def test_list_notes_missing_schema_is_never_created(tmp_path):
    path = tmp_path / "empty-list.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with pytest.raises(sqlite3.OperationalError):
            note_store.list_notes(conn)

        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        assert tables == []


def test_list_notes_never_calls_commit_or_rollback(tmp_path):
    path = tmp_path / "list-no-transaction-calls.sqlite3"

    with closing(
        sqlite3.connect(
            path,
            factory=_NoTransactionConnection,
            isolation_level=None,
        )
    ) as conn:
        conn.execute(SCHEMA)
        _insert_raw(conn, _note_id(1), TITLE, BODY, 1)

        page = note_store.list_notes(conn)

    assert _page_ids(page) == [_note_id(1)]


def test_list_notes_fails_closed_on_a_mixed_case_stored_id_on_a_nocase_column(
    tmp_path,
):
    path = tmp_path / "nocase-list.sqlite3"
    upper_id = "BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB"
    lower_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "CREATE TABLE learner_notes ("
            " note_id TEXT PRIMARY KEY NOT NULL COLLATE NOCASE,"
            " title TEXT NOT NULL,"
            " body TEXT NOT NULL,"
            " revision INTEGER NOT NULL CHECK (revision >= 1)"
            ")"
        )
        for stored_id in (upper_id, lower_id):
            conn.execute(
                "INSERT INTO learner_notes (note_id, title, body, revision)"
                " VALUES (?, ?, ?, ?)",
                (stored_id, f"Title {stored_id}", "body", 1),
            )

        # The explicit BINARY order fetches upper_id first; an upper-case
        # stored id is not canonical, so the page must fail closed instead of
        # returning a summary or cursor that no reader could accept.
        with pytest.raises(NoteCorruptError) as excinfo:
            note_store.list_notes(conn, limit=50)

    message = str(excinfo.value)
    assert upper_id not in message
    assert lower_id not in message
    assert "Title" not in message
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
