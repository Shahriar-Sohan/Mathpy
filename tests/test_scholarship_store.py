"""TDD tests for the AWARD03 scholarship award deadline store.

Contract under test:
* a caller-owned ``sqlite3.Connection`` is the only storage handle; the module
  never opens a database, uses a default path, imports the store, commits,
  rolls back or closes the connection;
* the namespaced tables are the whole schema — ``user_version``,
  ``schema_migrations`` and unrelated caller tables are never touched, and no
  migration files are read or modified;
* records carry the award id, the display name, the precision (``unknown``,
  ``date`` or ``instant``), the original ISO value (retained verbatim, with
  the offset for instants) and an optional source reference;
* plain dates are validated as plain dates, aware datetimes as aware instants,
  and known deadlines (``date``/``instant``) require a source;
* unknown records carry no ISO value and no deadline;
* no computed status or eligibility is persisted, no default or selected
  award exists, and reads are keyed by an explicit award id;
* identical writes are idempotent, conflicting same-id writes are rejected,
  and no row is ever silently overwritten;
* saves run inside a uniquely named savepoint in the caller's connection;
  a caller rollback also rolls the write back;
* an empty database reads as empty without schema creation;
* stored rows fail closed on read;
* round-trip across a real reconnect preserves the offset and the source.
"""
import json
import sqlite3
from datetime import date, datetime, timezone, timedelta

import pytest

from mathmentor.scholarship_criteria import ScholarshipCriteriaError, SourceReference
from mathmentor.scholarship_store import (
    PAYLOAD_VERSION,
    AwardDeadlineConflictError,
    AwardDeadlinePayloadError,
    AwardDeadlineSchemaError,
    AwardDeadlineUsageError,
    get_award_deadline,
    list_award_deadlines,
    save_award_deadline,
)

UTC = timezone.utc
CET = timezone(timedelta(hours=1))
IST = timezone(timedelta(hours=5, minutes=30))
REF = SourceReference("Awards Handbook", "2026.1")

META_TABLE = "mathmentor_scholarship_deadline_meta"
RECORDS_TABLE = "mathmentor_scholarship_deadline_records"


# --- helpers ────────────────────────────────────────────────────────────────

def _save_date(conn, award_id="gamma", display_name="Gamma Award",
               deadline=date(2026, 6, 1), source=REF):
    return save_award_deadline(
        conn,
        award_id=award_id,
        display_name=display_name,
        precision="date",
        deadline=deadline,
        source=source,
    )


def _save_instant(conn, award_id="gamma", display_name="Gamma Award",
                  deadline=datetime(2026, 6, 1, 13, 30, tzinfo=IST), source=REF):
    return save_award_deadline(
        conn,
        award_id=award_id,
        display_name=display_name,
        precision="instant",
        deadline=deadline,
        source=source,
    )


def _save_unknown(conn, award_id="gamma", display_name="Gamma Award", source=None):
    return save_award_deadline(
        conn,
        award_id=award_id,
        display_name=display_name,
        precision="unknown",
        source=source,
    )


def _tables(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'mathmentor_scholarship_deadline_%'"
    ).fetchall()
    return {row[0] for row in rows}


def _record_count(conn, award_id=None):
    if award_id is None:
        return conn.execute(f"SELECT COUNT(*) FROM {RECORDS_TABLE}").fetchone()[0]
    return conn.execute(
        f"SELECT COUNT(*) FROM {RECORDS_TABLE} WHERE award_id = ?", (award_id,)
    ).fetchone()[0]


def _row_values(conn, award_id):
    row = conn.execute(
        f"SELECT precision, iso_value, source_reference, source_version,"
        f" payload_version FROM {RECORDS_TABLE} WHERE award_id = ?",
        (award_id,),
    ).fetchone()
    return row


# --- round-trip reads ───────────────────────────────────────────────────────

def test_unknown_round_trips_without_iso_value():
    conn = sqlite3.connect(":memory:")
    model = _save_unknown(conn)
    assert model["precision"] == "unknown"
    assert model["iso_value"] is None
    assert model["source"] is None
    assert get_award_deadline(conn, "gamma") == model
    assert _record_count(conn) == 1


def test_unknown_may_carry_a_source():
    conn = sqlite3.connect(":memory:")
    model = _save_unknown(conn, source=REF)
    assert model["source"] == {"reference": "Awards Handbook", "version": "2026.1"}
    assert get_award_deadline(conn, "gamma") == model


def test_date_round_trips_with_canonical_iso():
    conn = sqlite3.connect(":memory:")
    model = _save_date(conn)
    assert model["precision"] == "date"
    assert model["iso_value"] == "2026-06-01"
    assert model["source"] == {"reference": "Awards Handbook", "version": "2026.1"}
    assert get_award_deadline(conn, "gamma") == model


def test_instant_round_trips_with_offset_and_source_retained():
    conn = sqlite3.connect(":memory:")
    model = _save_instant(conn)
    assert model["precision"] == "instant"
    assert model["iso_value"] == "2026-06-01T13:30:00+05:30"
    assert model["source"] == {"reference": "Awards Handbook", "version": "2026.1"}
    assert get_award_deadline(conn, "gamma") == model


def test_instant_retains_microseconds_verbatim():
    conn = sqlite3.connect(":memory:")
    model = save_award_deadline(
        conn,
        award_id="micro",
        display_name="Micro Award",
        precision="instant",
        deadline=datetime(2026, 3, 15, 12, 0, 0, 123456, tzinfo=UTC),
        source=REF,
    )
    assert model["iso_value"] == "2026-03-15T12:00:00.123456+00:00"
    assert get_award_deadline(conn, "micro") == model


def test_instant_with_utc_keeps_explicit_zero_offset():
    conn = sqlite3.connect(":memory:")
    model = save_award_deadline(
        conn,
        award_id="utc",
        display_name="UTC Award",
        precision="instant",
        deadline=datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC),
        source=REF,
    )
    assert model["iso_value"] == "2026-06-01T12:00:00+00:00"


def test_instant_with_different_offset_round_trips_its_own_offset():
    conn = sqlite3.connect(":memory:")
    model = save_award_deadline(
        conn,
        award_id="cet",
        display_name="CET Award",
        precision="instant",
        deadline=datetime(2026, 6, 1, 12, 0, 0, tzinfo=CET),
        source=REF,
    )
    assert model["iso_value"] == "2026-06-01T12:00:00+01:00"
    assert get_award_deadline(conn, "cet") == model


def test_get_missing_record_returns_none():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    assert get_award_deadline(conn, "nonexistent") is None


def test_read_model_contains_only_the_stored_record():
    conn = sqlite3.connect(":memory:")
    model = _save_instant(conn)
    assert set(model) == {
        "award_id",
        "display_name",
        "precision",
        "iso_value",
        "source",
        "payload_version",
    }
    assert model["award_id"] == "gamma"
    assert model["display_name"] == "Gamma Award"
    # No computed status or eligibility is persisted.
    for key in model:
        assert key not in {"status", "eligibility", "verdict", "outcome"}


# --- idempotency and conflict ───────────────────────────────────────────────

def test_identical_write_is_idempotent_and_stays_single_row():
    conn = sqlite3.connect(":memory:")
    model = _save_date(conn)
    assert _record_count(conn) == 1
    again = _save_date(conn)
    assert again == model
    assert _record_count(conn) == 1


def test_identical_write_for_instant_is_idempotent():
    conn = sqlite3.connect(":memory:")
    model = _save_instant(conn)
    again = _save_instant(conn)
    assert again == model
    assert _record_count(conn) == 1


def test_conflicting_same_id_is_rejected_without_overwrite():
    conn = sqlite3.connect(":memory:")
    original = _save_unknown(conn, source=REF)
    with pytest.raises(AwardDeadlineConflictError):
        _save_date(conn, source=REF)  # same id, different precision/value
    assert get_award_deadline(conn, "gamma") == original
    assert _record_count(conn) == 1


def test_conflicting_display_name_and_source_are_rejected():
    conn = sqlite3.connect(":memory:")
    original = _save_date(conn)
    with pytest.raises(AwardDeadlineConflictError):
        _save_date(conn, display_name="Different Award")
    other_ref = SourceReference("Other Rules", "2027.0")
    with pytest.raises(AwardDeadlineConflictError):
        _save_date(conn, source=other_ref)
    assert get_award_deadline(conn, "gamma") == original
    assert _record_count(conn) == 1


def test_conflict_with_same_award_id_and_same_precision_is_rejected():
    conn = sqlite3.connect(":memory:")
    original = _save_date(conn, deadline=date(2026, 6, 1))
    with pytest.raises(AwardDeadlineConflictError):
        _save_date(conn, deadline=date(2026, 7, 1))
    assert get_award_deadline(conn, "gamma") == original


# --- precision validation ───────────────────────────────────────────────────

def test_unknown_precision_rejects_a_deadline_value():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="unknown",
            deadline=date(2026, 6, 1),
        )
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="unknown",
            deadline=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        )


def test_unknown_precision_rejects_a_string_deadline():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="unknown",
            deadline="2026-06-01",
        )


def test_date_precision_rejects_naive_and_aware_datetimes():
    conn = sqlite3.connect(":memory:")
    for bad_value in (
        datetime(2026, 6, 1, 12, 0, 0),
        datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC),
    ):
        with pytest.raises(AwardDeadlineUsageError):
            save_award_deadline(
                conn, award_id="x", display_name="X", precision="date",
                deadline=bad_value, source=REF,
            )


def test_date_precision_rejects_string_value():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="date",
            deadline="2026-06-01", source=REF,
        )


def test_date_precision_requires_a_deadline():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="date",
            source=REF,
        )


def test_date_precision_requires_a_source():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="date",
            deadline=date(2026, 6, 1), source=None,
        )


def test_instant_precision_rejects_naive_datetime():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="instant",
            deadline=datetime(2026, 6, 1, 12, 0, 0), source=REF,
        )


def test_instant_precision_rejects_plain_date():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="instant",
            deadline=date(2026, 6, 1), source=REF,
        )


def test_instant_precision_rejects_string_value():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="instant",
            deadline="2026-06-01T12:00:00+00:00", source=REF,
        )


def test_instant_precision_requires_a_deadline():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="instant",
            source=REF,
        )


def test_instant_precision_requires_a_source():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="instant",
            deadline=datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC), source=None,
        )


def test_instant_precision_rejects_bad_timezone_object():
    import datetime as temporal

    class _BadTz(temporal.tzinfo):
        def utcoffset(self, dt):
            return None

        def dst(self, dt):
            return None

    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="instant",
            deadline=datetime(2026, 6, 1, tzinfo=_BadTz()), source=REF,
        )


@pytest.mark.parametrize(
    "deadline",
    [
        datetime.max.replace(tzinfo=timezone(timedelta(hours=-1))),
        datetime.min.replace(tzinfo=timezone(timedelta(hours=1))),
    ],
    ids=("utc-overflow", "utc-underflow"),
)
def test_instant_precision_rejects_datetimes_that_overflow_utc(deadline):
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="instant",
            deadline=deadline, source=REF,
        )
    # Rejected before any schema or record write.
    assert _tables(conn) == set()
    assert conn.in_transaction is False


def test_bad_precision_is_rejected():
    conn = sqlite3.connect(":memory:")
    for bad in ("later", "", None, 1, 1.5, True):
        with pytest.raises(AwardDeadlineUsageError):
            save_award_deadline(
                conn, award_id="x", display_name="X", precision=bad,
                deadline=None,
            )


def test_bad_award_id_is_rejected():
    conn = sqlite3.connect(":memory:")
    for bad in ("", "   ", None, 1, True, "x" * 513):
        with pytest.raises(AwardDeadlineUsageError):
            save_award_deadline(
                conn, award_id=bad, display_name="X", precision="unknown",
            )


def test_bad_display_name_is_rejected():
    conn = sqlite3.connect(":memory:")
    for bad in ("", "   ", None, 7, True, "n" * 513):
        with pytest.raises(AwardDeadlineUsageError):
            save_award_deadline(
                conn, award_id="ok", display_name=bad, precision="unknown",
            )


def test_bad_source_is_rejected():
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="date",
            deadline=date(2026, 6, 1), source="reference-text",
        )
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            conn, award_id="x", display_name="X", precision="unknown",
            source={"reference": "r", "version": "v"},
        )


def test_get_rejects_bad_award_id():
    conn = sqlite3.connect(":memory:")
    for bad in ("", "   ", None, 5):
        with pytest.raises(AwardDeadlineUsageError):
            get_award_deadline(conn, bad)


def test_source_reference_construction_rejects_blank_reference():
    with pytest.raises(ScholarshipCriteriaError):
        SourceReference("", "2026.1")
    with pytest.raises(ScholarshipCriteriaError):
        SourceReference("Awards Handbook", " ")


def test_bad_connection_is_rejected():
    with pytest.raises(AwardDeadlineUsageError):
        get_award_deadline(None, "x")
    with pytest.raises(AwardDeadlineUsageError):
        save_award_deadline(
            None, award_id="x", display_name="X", precision="unknown",
        )


# --- caller-owned transaction semantics ──────────────────────────────────────

def test_empty_db_reads_empty_without_schema_creation():
    conn = sqlite3.connect(":memory:")
    assert get_award_deadline(conn, "gamma") is None
    assert _tables(conn) == set()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0


def test_save_without_caller_transaction_commits_only_its_record(tmp_path):
    db_path = tmp_path / "award03.db"
    conn = sqlite3.connect(str(db_path))
    assert conn.in_transaction is False
    model = _save_date(conn)
    assert conn.in_transaction is False

    reader = sqlite3.connect(str(db_path))
    assert get_award_deadline(reader, "gamma") == model
    assert reader.execute("PRAGMA user_version").fetchone()[0] == 0


def test_save_inside_caller_transaction_becomes_durable_only_at_commit(tmp_path):
    db_path = tmp_path / "caller-txn.db"
    writer = sqlite3.connect(str(db_path))
    writer.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    writer.execute("INSERT INTO caller_notes(note) VALUES ('kept')")
    writer.commit()

    writer.execute("INSERT INTO caller_notes(note) VALUES ('pending')")
    assert writer.in_transaction is True

    model = _save_date(writer)
    assert writer.in_transaction is True

    reader = sqlite3.connect(str(db_path))
    # The caller's pending row and the write are invisible to other connections.
    assert reader.execute("SELECT note FROM caller_notes").fetchall() == [("kept",)]
    assert get_award_deadline(reader, "gamma") is None
    assert _tables(reader) == set()

    writer.commit()
    assert writer.in_transaction is False
    reader2 = sqlite3.connect(str(db_path))
    assert get_award_deadline(reader2, "gamma") == model
    assert reader2.execute("SELECT note FROM caller_notes").fetchall() == [
        ("kept",),
        ("pending",),
    ]


def test_caller_rollback_also_rolls_back_the_write(tmp_path):
    db_path = tmp_path / "caller-rollback.db"
    writer = sqlite3.connect(str(db_path))
    writer.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    writer.execute("INSERT INTO caller_notes(note) VALUES ('pending')")

    _save_date(writer)
    assert get_award_deadline(writer, "gamma") is not None
    writer.rollback()

    assert writer.in_transaction is False
    assert get_award_deadline(writer, "gamma") is None
    assert _tables(writer) == set()
    assert writer.execute("SELECT COUNT(*) FROM caller_notes").fetchone()[0] == 0
    # Other connections also observe the rolled-back state.
    reader = sqlite3.connect(str(db_path))
    assert get_award_deadline(reader, "gamma") is None
    assert _tables(reader) == set()


def test_failed_save_rolls_back_only_its_own_writes():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    conn.execute("INSERT INTO caller_notes(note) VALUES ('kept')")
    conn.commit()

    kept = _save_date(conn, award_id="kept")
    conn.execute("INSERT INTO caller_notes(note) VALUES ('pending')")
    assert conn.in_transaction is True

    conn.execute(
        f"""
        CREATE TRIGGER block_award_deadline
        BEFORE INSERT ON {RECORDS_TABLE}
        WHEN NEW.award_id = 'blocked'
        BEGIN
            SELECT RAISE(ABORT, 'scholarship deadline insert blocked');
        END
        """
    )
    with pytest.raises(sqlite3.IntegrityError):
        _save_date(conn, award_id="blocked")

    # Only the failed insert was rolled back; the caller's pending row and
    # the previously saved record are intact.
    assert conn.in_transaction is True
    assert [row[0] for row in conn.execute("SELECT note FROM caller_notes ORDER BY id")] == [
        "kept",
        "pending",
    ]
    assert get_award_deadline(conn, "blocked") is None
    assert get_award_deadline(conn, "kept") == kept

    conn.rollback()
    assert get_award_deadline(conn, "kept") == kept  # committed record survives


# --- fail-closed schema and stored-row validation ───────────────────────────

def test_absent_every_schema_reads_none_and_creates_nothing():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    assert _tables(conn) == {META_TABLE, RECORDS_TABLE}
    # The namespaced tables exist only because a save created them.
    fresh = sqlite3.connect(":memory:")
    assert get_award_deadline(fresh, "gamma") is None
    assert _tables(fresh) == set()


def test_incomplete_schema_raises_schema_error():
    meta_only = sqlite3.connect(":memory:")
    meta_only.execute(
        f"CREATE TABLE {META_TABLE} (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID"
    )
    meta_only.execute(
        f"INSERT INTO {META_TABLE}(key, value) VALUES ('schema_version', '1')"
    )
    with pytest.raises(AwardDeadlineSchemaError):
        get_award_deadline(meta_only, "gamma")

    records_only = sqlite3.connect(":memory:")
    records_only.execute(
        f"CREATE TABLE {RECORDS_TABLE} ("
        " award_id TEXT PRIMARY KEY, precision TEXT NOT NULL, iso_value TEXT,"
        " source_reference TEXT, source_version TEXT,"
        " payload_version INTEGER NOT NULL, payload_json TEXT NOT NULL"
        ") WITHOUT ROWID"
    )
    with pytest.raises(AwardDeadlineSchemaError):
        get_award_deadline(records_only, "gamma")


def test_missing_meta_row_raises_schema_error():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    conn.execute(f"DELETE FROM {META_TABLE} WHERE key = 'schema_version'")
    with pytest.raises(AwardDeadlineSchemaError):
        get_award_deadline(conn, "gamma")


def test_newer_schema_version_raises_schema_error():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    conn.execute(
        f"UPDATE {META_TABLE} SET value = '2' WHERE key = 'schema_version'"
    )
    with pytest.raises(AwardDeadlineSchemaError):
        get_award_deadline(conn, "gamma")


def test_malformed_schema_version_raises_schema_error():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    conn.execute(
        f"UPDATE {META_TABLE} SET value = 'banana' WHERE key = 'schema_version'"
    )
    with pytest.raises(AwardDeadlineSchemaError):
        get_award_deadline(conn, "gamma")


def test_newer_payload_version_fails_closed():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    conn.execute(
        f"UPDATE {RECORDS_TABLE} SET payload_version = 2 WHERE award_id = 'gamma'"
    )
    with pytest.raises(AwardDeadlinePayloadError):
        get_award_deadline(conn, "gamma")


def test_malformed_stored_payload_fails_closed():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    conn.execute(
        f"UPDATE {RECORDS_TABLE} SET payload_json = ? WHERE award_id = 'gamma'",
        ('{"totally":"a different payload"}',),
    )
    with pytest.raises(AwardDeadlinePayloadError):
        get_award_deadline(conn, "gamma")


def test_corrupted_iso_value_fails_closed():
    conn = sqlite3.connect(":memory:")
    _save_instant(conn)
    payload = json.loads(
        conn.execute(
            f"SELECT payload_json FROM {RECORDS_TABLE} WHERE award_id = 'gamma'"
        ).fetchone()[0]
    )
    payload["iso_value"] = "2026-06-01T99:99:99"
    payload["payload_version"] = PAYLOAD_VERSION
    conn.execute(
        f"UPDATE {RECORDS_TABLE} SET payload_json = ?, iso_value = ? WHERE award_id = 'gamma'",
        (json.dumps(payload, sort_keys=True, separators=(",", ":")), "2026-06-01T99:99:99"),
    )
    with pytest.raises(AwardDeadlinePayloadError):
        get_award_deadline(conn, "gamma")


def test_row_column_mismatch_fails_closed():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    conn.execute(
        f"UPDATE {RECORDS_TABLE} SET iso_value = '2026-12-31' WHERE award_id = 'gamma'"
    )
    with pytest.raises(AwardDeadlinePayloadError):
        get_award_deadline(conn, "gamma")


def test_save_rejects_a_state_that_would_overwrite_a_conflicting_row():
    """A conflicting write must leave the existing row untouched."""
    conn = sqlite3.connect(":memory:")
    original = _save_date(conn)
    before = _row_values(conn, "gamma")
    with pytest.raises(AwardDeadlineConflictError):
        _save_date(conn, deadline=date(2026, 7, 1))
    assert get_award_deadline(conn, "gamma") == original
    assert _row_values(conn, "gamma") == before


# --- disk round-trip and cross-connection isolation ─────────────────────────

def test_round_trip_across_reopen_preserves_offset_and_source(tmp_path):
    db_path = tmp_path / "round-trip.db"
    conn = sqlite3.connect(str(db_path))
    unknown_model = _save_unknown(conn, award_id="unknown-award")
    date_model = _save_date(conn, award_id="date-award")
    instant_model = _save_instant(conn, award_id="instant-award")
    conn.close()

    reader = sqlite3.connect(str(db_path))
    assert get_award_deadline(reader, "unknown-award") == unknown_model
    assert get_award_deadline(reader, "date-award") == date_model
    assert get_award_deadline(reader, "instant-award") == instant_model
    # Offset and source survive a real reconnect.
    assert instant_model["iso_value"] == "2026-06-01T13:30:00+05:30"
    assert instant_model["source"] == {"reference": "Awards Handbook", "version": "2026.1"}
    assert _record_count(reader) == 3


def test_unrelated_caller_state_is_never_touched(tmp_path):
    db_path = tmp_path / "caller-state.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    conn.execute("INSERT INTO caller_notes(note) VALUES ('kept')")
    conn.commit()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0

    _save_date(conn)

    assert conn.execute("SELECT note FROM caller_notes").fetchall() == [("kept",)]
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    table_names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert "caller_notes" in table_names
    assert "schema_migrations" not in table_names
    assert _tables(conn) == {META_TABLE, RECORDS_TABLE}


def test_no_default_or_selected_award_exists():
    conn = sqlite3.connect(":memory:")
    model = _save_date(conn)
    # Only explicit reads by award id are supported; the read model carries
    # no default/selection mark.
    assert isinstance(model, dict)
    assert "default" not in model and "selected" not in model


# --- bounded listing --------------------------------------------------------

def test_list_empty_schema_returns_empty_page_without_creation():
    conn = sqlite3.connect(":memory:")
    assert list_award_deadlines(conn) == {
        "items": [],
        "next_after_award_id": None,
    }
    assert list_award_deadlines(conn, limit=1, after_award_id="award-1") == {
        "items": [],
        "next_after_award_id": None,
    }
    assert _tables(conn) == set()
    assert conn.in_transaction is False


def test_list_exact_boundary_then_continuation():
    conn = sqlite3.connect(":memory:")
    models = [
        _save_unknown(conn, award_id="award-1", display_name="Award 1"),
        _save_date(
            conn, award_id="award-2", display_name="Award 2",
            deadline=date(2026, 6, 1),
        ),
        _save_instant(conn, award_id="award-3", display_name="Award 3"),
        _save_unknown(
            conn, award_id="award-4", display_name="Award 4", source=REF,
        ),
        _save_date(
            conn, award_id="award-5", display_name="Award 5",
            deadline=date(2026, 7, 1),
        ),
    ]

    exact = list_award_deadlines(conn, limit=5)
    assert [item["award_id"] for item in exact["items"]] == [
        "award-1", "award-2", "award-3", "award-4", "award-5",
    ]
    assert exact["items"] == models
    assert exact["next_after_award_id"] is None

    sixth = _save_unknown(conn, award_id="award-6", display_name="Award 6")
    page = list_award_deadlines(conn, limit=5)
    assert [item["award_id"] for item in page["items"]] == [
        "award-1", "award-2", "award-3", "award-4", "award-5",
    ]
    assert page["next_after_award_id"] == "award-5"

    tail = list_award_deadlines(
        conn, limit=5, after_award_id=page["next_after_award_id"],
    )
    assert tail["items"] == [sixth]
    assert tail["next_after_award_id"] is None

    exhausted = list_award_deadlines(conn, limit=5, after_award_id="award-6")
    assert exhausted == {"items": [], "next_after_award_id": None}


@pytest.mark.parametrize(
    "bad_limit",
    [0, -1, 51, 1000, True, False, 1.0, "5", None],
    ids=(
        "zero", "negative", "over-max", "far-over-max",
        "true", "false", "float", "text", "none",
    ),
)
def test_list_rejects_invalid_limit(bad_limit):
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        list_award_deadlines(conn, limit=bad_limit)
    assert _tables(conn) == set()


def test_list_accepts_limit_boundaries():
    conn = sqlite3.connect(":memory:")
    for limit in (1, 50):
        assert list_award_deadlines(conn, limit=limit) == {
            "items": [],
            "next_after_award_id": None,
        }


@pytest.mark.parametrize(
    "bad_after",
    ["", "   ", 5, True, 1.5, "x" * 513],
    ids=("empty", "blank", "int", "bool", "float", "over-long"),
)
def test_list_rejects_invalid_after_award_id(bad_after):
    conn = sqlite3.connect(":memory:")
    with pytest.raises(AwardDeadlineUsageError):
        list_award_deadlines(conn, after_award_id=bad_after)


def test_list_pages_have_no_duplicate_ids_and_cover_all_rows():
    conn = sqlite3.connect(":memory:")
    ids = [f"award-{n:02d}" for n in range(1, 8)]
    for n, award_id in enumerate(ids):
        _save_unknown(conn, award_id=award_id, display_name=f"Award {n}")

    seen = []
    after = None
    pages = 0
    while True:
        page = list_award_deadlines(conn, limit=3, after_award_id=after)
        seen.extend(item["award_id"] for item in page["items"])
        pages += 1
        after = page["next_after_award_id"]
        if after is None:
            break

    assert pages == 3
    assert seen == ids
    assert len(seen) == len(set(seen))


def test_list_reuses_stored_row_validation():
    conn = sqlite3.connect(":memory:")
    _save_date(conn)
    conn.execute(
        f"UPDATE {RECORDS_TABLE} SET iso_value = '2026-12-31' WHERE award_id = 'gamma'"
    )
    with pytest.raises(AwardDeadlinePayloadError):
        list_award_deadlines(conn)
