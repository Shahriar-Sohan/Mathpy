"""TDD tests for the EXAM04 durable finished-mock journal.

Contract under test:
* a caller-owned ``sqlite3.Connection`` is the only storage handle; the
  module never opens a database, uses a default path or imports the store;
* only a *finished* :class:`TimedMockSession` can be archived; an unfinished
  session is rejected before any schema is created;
* the journal stores the explicit submission id, profile id/version, the
  saved raw answer snapshot and the frozen receipt (item/topic statuses,
  exact marks, UTC timing and reason) as a versioned JSON-safe payload with
  canonical rational strings (never floats or pickles);
* private answer keys / ``AnswerSpec`` values never reach the journal;
* save is atomic via a savepoint in the caller's connection and never
  commits or rolls back the caller's unrelated writes;
* replaying the same id with the same payload is idempotent; reusing the id
  with a different payload raises and never overwrites;
* read-back and history listing are deterministic (newest finish first,
  submission id ascending as the tie-break) and survive a real reconnect;
* unsupported schema or payload versions and malformed rows fail closed;
* ``PRAGMA user_version`` and unrelated caller tables are never touched.
"""
import inspect
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from mathmentor import mock_archive as mock_archive_module
from mathmentor.contracts import AnswerSpec
from mathmentor.exam_scoring import Exam, ExamItem, MarkingRule, RubricCriterion
from mathmentor.mock_archive import (
    PAYLOAD_VERSION,
    MockArchiveConflictError,
    MockArchivePayloadError,
    MockArchiveSchemaError,
    MockArchiveUnfinishedError,
    MockArchiveUsageError,
    get_submission,
    list_history,
    save_finished_submission,
)
from mathmentor.timed_mock import (
    FINISH_SUBMITTED,
    FINISH_TIMED_OUT,
    TimedMockSession,
)

UTC = timezone.utc
START = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)
PROFILE = "cbse-041-2026-27"
SUBMISSIONS = "mathmentor_mock_archive_submissions"
META = "mathmentor_mock_archive_meta"

# Distinct synthetic private-key sentinels. None is a submitted answer.
SENTINEL_KEYS = (
    "(x + 7)^2",
    "817263/509183",
    "555000111",
    "123450987",
    "777888999",
)


# --- fixtures / helpers -----------------------------------------------------

class FakeClock:
    def __init__(self, now=START):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


def _rubric_rule():
    return MarkingRule.rubric(
        (
            RubricCriterion("method", 2),
            RubricCriterion("answer", 2),
            RubricCriterion("presentation", 1),
        )
    )


_EXAM = Exam(
    (
        ExamItem("q1", "algebra", 2, MarkingRule.full_credit()),
        ExamItem("q2", "algebra", 2, MarkingRule.penalty("1/3")),
        ExamItem("q3", "calculus", "5/2", MarkingRule.full_credit()),
        ExamItem("q4", "proof", 5, _rubric_rule()),
        ExamItem("q5", "geometry", 1, MarkingRule.full_credit()),
        ExamItem("q6", "geometry", 1, MarkingRule.full_credit()),
    )
)

_SPECS = {
    "q1": AnswerSpec("expression", SENTINEL_KEYS[0]),
    "q2": AnswerSpec("fraction", SENTINEL_KEYS[1]),
    "q3": AnswerSpec("integer", SENTINEL_KEYS[2]),
    "q5": AnswerSpec("integer", SENTINEL_KEYS[3]),
    "q6": AnswerSpec("integer", SENTINEL_KEYS[4]),
}

# q1 verified with an equivalent expression, q2 incorrect, q3/q4 unverified,
# q5 explicitly saved blank (unanswered), q6 never saved (unanswered).
ANSWERS = {
    "q1": "x^2 + 14*x + 49",
    "q2": "1/4",
    "q3": "1e3",
    "q4": "A written proof.",
    "q5": "",
}


def _session(*, start=START, duration=7200, answers=None):
    clock = FakeClock(start)
    session = TimedMockSession(_EXAM, _SPECS, duration, clock)
    for item_id, text in (ANSWERS if answers is None else answers).items():
        session.save_answer(item_id, text)
    return session, clock


def _finished(*, start=START, elapsed=90, duration=7200, answers=None):
    session, clock = _session(start=start, duration=duration, answers=answers)
    clock.advance(elapsed)
    receipt = session.finish()
    return session, receipt


def _save(conn, session, submission_id="sub-1", profile_id=PROFILE,
          profile_version=1):
    return save_finished_submission(
        conn,
        session,
        submission_id=submission_id,
        profile_id=profile_id,
        profile_version=profile_version,
    )


def _tables(conn):
    return {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def _ids(models):
    return [model["submission_id"] for model in models]


def _scalars(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _scalars(item)
    elif isinstance(value, list):
        for item in value:
            yield from _scalars(item)
    else:
        yield value


# --- unfinished rejection ---------------------------------------------------

def test_unfinished_session_is_rejected_before_any_schema_is_created():
    conn = sqlite3.connect(":memory:")
    session, _ = _session()

    with pytest.raises(MockArchiveUnfinishedError):
        _save(conn, session)

    assert _tables(conn) == set()
    assert get_submission(conn, "sub-1") is None


# --- exact round-trip across a real reconnect -------------------------------

def test_finished_mock_round_trips_exactly_across_disk_reconnect(tmp_path):
    db_path = tmp_path / "exam04-archive.db"

    conn = sqlite3.connect(str(db_path))
    try:
        session, receipt = _finished()
        saved = _save(conn, session, submission_id="sub-roundtrip",
                      profile_version=3)
        assert saved == _save(conn, session, submission_id="sub-roundtrip",
                              profile_version=3)
    finally:
        conn.close()

    # Distinct private-key sentinels must not appear anywhere on disk.
    raw = db_path.read_bytes()
    for sentinel in SENTINEL_KEYS:
        assert sentinel.encode("utf-8") not in raw

    conn = sqlite3.connect(str(db_path))
    try:
        loaded = get_submission(conn, "sub-roundtrip")
        history = list_history(conn)
        user_version = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()

    assert loaded == saved
    assert history == [loaded]
    assert user_version == 0

    assert set(loaded) == {
        "payload_version", "submission_id", "profile", "timing",
        "answers", "score",
    }
    assert loaded["payload_version"] == PAYLOAD_VERSION
    assert loaded["submission_id"] == "sub-roundtrip"
    assert loaded["profile"] == {"id": PROFILE, "version": 3}

    assert loaded["timing"] == {
        "reason": FINISH_SUBMITTED,
        "started_at": "2026-03-01T09:00:00.000000+00:00",
        "deadline": "2026-03-01T11:00:00.000000+00:00",
        "finished_at": "2026-03-01T09:01:30.000000+00:00",
        "elapsed_seconds": 90,
    }

    # Blank saved draft is present; the never-saved item is absent. Both are
    # graded "unanswered", so the read model preserves unknown vs unanswered
    # through the answer snapshot plus explicit statuses.
    assert loaded["answers"] == ANSWERS
    assert "q6" not in loaded["answers"]

    score = loaded["score"]
    assert score["available_marks"] == "27/2"
    assert score["awarded_marks"] == "5/3"
    assert score["item_count"] == 6
    assert score["verified_count"] == 1
    assert score["partial_count"] == 0
    assert score["incorrect_count"] == 1
    assert score["unanswered_count"] == 2
    assert score["unverified_count"] == 2
    assert score["unverified_marks"] == "15/2"

    assert score["items"] == [
        {"item_id": "q1", "topic": "algebra", "status": "verified",
         "available_marks": "2", "awarded_marks": "2"},
        {"item_id": "q2", "topic": "algebra", "status": "incorrect",
         "available_marks": "2", "awarded_marks": "-1/3"},
        {"item_id": "q3", "topic": "calculus", "status": "unverified",
         "available_marks": "5/2", "awarded_marks": "0"},
        {"item_id": "q4", "topic": "proof", "status": "unverified",
         "available_marks": "5", "awarded_marks": "0"},
        {"item_id": "q5", "topic": "geometry", "status": "unanswered",
         "available_marks": "1", "awarded_marks": "0"},
        {"item_id": "q6", "topic": "geometry", "status": "unanswered",
         "available_marks": "1", "awarded_marks": "0"},
    ]
    assert score["topics"] == [
        {"topic": "algebra", "available_marks": "4", "awarded_marks": "5/3",
         "item_count": 2, "verified_count": 1, "partial_count": 0,
         "incorrect_count": 1, "unanswered_count": 0, "unverified_count": 0,
         "unverified_marks": "0"},
        {"topic": "calculus", "available_marks": "5/2",
         "awarded_marks": "0", "item_count": 1, "verified_count": 0,
         "partial_count": 0, "incorrect_count": 0, "unanswered_count": 0,
         "unverified_count": 1, "unverified_marks": "5/2"},
        {"topic": "geometry", "available_marks": "2", "awarded_marks": "0",
         "item_count": 2, "verified_count": 0, "partial_count": 0,
         "incorrect_count": 0, "unanswered_count": 2, "unverified_count": 0,
         "unverified_marks": "0"},
        {"topic": "proof", "available_marks": "5", "awarded_marks": "0",
         "item_count": 1, "verified_count": 0, "partial_count": 0,
         "incorrect_count": 0, "unanswered_count": 0, "unverified_count": 1,
         "unverified_marks": "5"},
    ]

    # JSON-safe read model: no float anywhere, and no sentinel key text.
    assert all(not isinstance(value, float) for value in _scalars(loaded))
    serialized = json.dumps(loaded)
    for sentinel in SENTINEL_KEYS:
        assert sentinel not in serialized


def test_timed_out_receipt_persists_reason_and_fixed_deadline_timing():
    conn = sqlite3.connect(":memory:")
    session, receipt = _finished(
        elapsed=60, duration=60, answers={"q1": "x^2 + 14*x + 49"}
    )
    assert receipt.reason == FINISH_TIMED_OUT

    loaded = _save(conn, session, submission_id="sub-timeout")

    assert loaded["timing"]["reason"] == FINISH_TIMED_OUT
    assert loaded["timing"]["finished_at"] == "2026-03-01T09:01:00.000000+00:00"
    assert loaded["timing"]["deadline"] == loaded["timing"]["finished_at"]
    assert loaded["timing"]["elapsed_seconds"] == 60
    assert loaded["score"]["items"][0]["status"] == "verified"


# --- in-memory connection isolation -----------------------------------------

def test_in_memory_journals_are_isolated_per_connection():
    conn_a = sqlite3.connect(":memory:")
    conn_b = sqlite3.connect(":memory:")
    session, _ = _finished()

    saved = _save(conn_a, session, submission_id="sub-mem")

    assert get_submission(conn_a, "sub-mem") == saved
    assert get_submission(conn_b, "sub-mem") is None
    assert list_history(conn_b) == []
    assert _tables(conn_b) == set()


# --- idempotency and conflicts ---------------------------------------------

def test_identical_replay_is_idempotent_and_stores_one_row():
    conn = sqlite3.connect(":memory:")
    first_session, _ = _finished()
    first = _save(conn, first_session, submission_id="sub-replay")

    # A second, independently built session with the same payload replays.
    second_session, _ = _finished()
    second = _save(conn, second_session, submission_id="sub-replay")

    assert second == first
    assert conn.execute(
        f"SELECT COUNT(*) FROM {SUBMISSIONS}"
    ).fetchone()[0] == 1


def test_conflicting_reuse_is_rejected_and_never_overwrites():
    conn = sqlite3.connect(":memory:")
    original_session, _ = _finished()
    original = _save(conn, original_session, submission_id="sub-conflict")

    different_session, _ = _finished(answers={"q1": "not equivalent"})
    with pytest.raises(MockArchiveConflictError):
        _save(conn, different_session, submission_id="sub-conflict")

    assert get_submission(conn, "sub-conflict") == original
    assert conn.execute(
        f"SELECT COUNT(*) FROM {SUBMISSIONS}"
    ).fetchone()[0] == 1


# --- transaction ownership / atomicity -------------------------------------

def test_save_without_a_caller_transaction_commits_only_its_row(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "journal.db"))
    session, _ = _finished()

    assert conn.in_transaction is False
    model = _save(conn, session)
    assert conn.in_transaction is False

    reader = sqlite3.connect(str(tmp_path / "journal.db"))
    assert get_submission(reader, "sub-1") == model


def test_save_inside_caller_transaction_never_commits_it(tmp_path):
    db_path = tmp_path / "caller-txn.db"
    writer = sqlite3.connect(str(db_path))
    writer.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    writer.execute("INSERT INTO caller_notes(note) VALUES ('kept')")
    writer.commit()

    writer.execute("INSERT INTO caller_notes(note) VALUES ('pending')")
    assert writer.in_transaction is True

    session, _ = _finished()
    model = _save(writer, session)

    # The journal write joined the caller's transaction; the committed row
    # is visible, but neither the pending caller row nor the journal is.
    assert writer.in_transaction is True
    reader = sqlite3.connect(str(db_path))
    assert reader.execute("SELECT note FROM caller_notes").fetchall() == [("kept",)]
    assert reader.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name = ?", (SUBMISSIONS,)
    ).fetchone()[0] == 0

    writer.commit()
    assert reader.execute(
        "SELECT note FROM caller_notes ORDER BY id"
    ).fetchall() == [("kept",), ("pending",)]
    assert get_submission(reader, "sub-1") == model


def test_caller_rollback_also_rolls_back_the_archive_write(tmp_path):
    db_path = tmp_path / "caller-rollback.db"
    writer = sqlite3.connect(str(db_path))
    writer.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    writer.execute("INSERT INTO caller_notes(note) VALUES ('pending')")
    session, _ = _finished()

    _save(writer, session)
    assert get_submission(writer, "sub-1") is not None
    writer.rollback()

    assert writer.in_transaction is False
    assert get_submission(writer, "sub-1") is None
    assert writer.execute("SELECT COUNT(*) FROM caller_notes").fetchone()[0] == 0


def test_failed_save_rolls_back_only_its_own_writes(tmp_path):
    db_path = tmp_path / "atomic.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    conn.execute("INSERT INTO caller_notes(note) VALUES ('kept')")
    conn.commit()

    session, _ = _finished()
    original = _save(conn, session, submission_id="sub-keep")
    conn.commit()

    conn.execute("INSERT INTO caller_notes(note) VALUES ('pending')")
    assert conn.in_transaction is True

    # A trigger aborts the journal insert after the savepoint opened.
    conn.execute(
        f"""
        CREATE TRIGGER exam04_block_bad
        BEFORE INSERT ON {SUBMISSIONS}
        WHEN NEW.submission_id = 'sub-bad'
        BEGIN
            SELECT RAISE(ABORT, 'exam04 blocked insert');
        END
        """
    )
    blocked_session, _ = _finished(answers={"q1": "x^2 + 14*x + 49"})
    with pytest.raises(sqlite3.IntegrityError):
        _save(conn, blocked_session, submission_id="sub-bad")

    # Only the failed insert was rolled back; the caller's pending row and
    # the previously archived submission are intact.
    assert conn.in_transaction is True
    assert [row[0] for row in conn.execute(
        "SELECT note FROM caller_notes ORDER BY id"
    )] == ["kept", "pending"]
    assert get_submission(conn, "sub-bad") is None
    assert get_submission(conn, "sub-keep") == original

    conn.commit()
    reader = sqlite3.connect(str(db_path))
    assert [row[0] for row in reader.execute(
        "SELECT note FROM caller_notes ORDER BY id"
    )] == ["kept", "pending"]
    assert get_submission(reader, "sub-keep") == original
    assert get_submission(reader, "sub-bad") is None


# --- deterministic history --------------------------------------------------

def test_history_is_deterministic_with_finish_time_then_id_tiebreak():
    conn = sqlite3.connect(":memory:")

    def archive(submission_id, start, elapsed):
        session, _ = _finished(start=start, elapsed=elapsed)
        _save(conn, session, submission_id=submission_id)

    archive("sub-z", datetime(2026, 3, 1, 9, 0, tzinfo=UTC), 3600)   # 10:00
    archive("sub-b", datetime(2026, 3, 1, 10, 0, tzinfo=UTC), 3600)  # 11:00
    archive("sub-a", datetime(2026, 3, 1, 10, 0, tzinfo=UTC), 3600)  # 11:00

    first = list_history(conn)
    second = list_history(conn)

    assert _ids(first) == ["sub-a", "sub-b", "sub-z"]
    assert first == second
    assert first == [
        get_submission(conn, submission_id)
        for submission_id in ("sub-a", "sub-b", "sub-z")
    ]


def test_history_filters_by_profile_and_unknown_ids_read_as_none():
    conn = sqlite3.connect(":memory:")

    def archive(submission_id, profile_id, profile_version):
        session, _ = _finished()
        _save(conn, session, submission_id=submission_id,
              profile_id=profile_id, profile_version=profile_version)

    archive("sub-a", "profile-a", 1)
    archive("sub-b", "profile-b", 2)
    archive("sub-c", "profile-a", 2)

    assert _ids(list_history(conn, profile_id="profile-a")) == ["sub-a", "sub-c"]
    assert _ids(list_history(conn, profile_id="profile-a",
                             profile_version=2)) == ["sub-c"]
    assert list_history(conn, profile_id="profile-b", profile_version=1) == []
    assert get_submission(conn, "ghost") is None


# --- fail-closed schema / payload validation --------------------------------

def test_newer_schema_version_fails_closed_without_repair_or_overwrite():
    conn = sqlite3.connect(":memory:")
    session, _ = _finished()
    original = _save(conn, session, submission_id="sub-schema")

    conn.execute(f"UPDATE {META} SET value = '2' WHERE key = 'schema_version'")

    with pytest.raises(MockArchiveSchemaError):
        get_submission(conn, "sub-schema")
    with pytest.raises(MockArchiveSchemaError):
        list_history(conn)

    new_session, _ = _finished(answers={"q1": "x^2 + 14*x + 49"})
    with pytest.raises(MockArchiveSchemaError):
        _save(conn, new_session, submission_id="sub-new")

    # The version marker was not silently repaired and no row was added.
    assert conn.execute(
        f"SELECT value FROM {META} WHERE key = 'schema_version'"
    ).fetchone()[0] == "2"
    assert conn.execute(
        f"SELECT COUNT(*) FROM {SUBMISSIONS}"
    ).fetchone()[0] == 1
    assert conn.execute(
        f"SELECT payload_json FROM {SUBMISSIONS} WHERE submission_id = 'sub-schema'"
    ).fetchone()[0] == mock_archive_module._canonical_json(original)


def test_incomplete_or_unversioned_journal_schema_fails_closed():
    partial = sqlite3.connect(":memory:")
    partial.execute(f"CREATE TABLE {SUBMISSIONS} (submission_id TEXT PRIMARY KEY)")
    with pytest.raises(MockArchiveSchemaError):
        get_submission(partial, "sub-1")
    with pytest.raises(MockArchiveSchemaError):
        list_history(partial)
    session, _ = _finished()
    with pytest.raises(MockArchiveSchemaError):
        _save(partial, session)

    unversioned = sqlite3.connect(":memory:")
    unversioned.execute(f"CREATE TABLE {META} (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    unversioned.execute(
        f"CREATE TABLE {SUBMISSIONS} (submission_id TEXT PRIMARY KEY)"
    )
    with pytest.raises(MockArchiveSchemaError):
        get_submission(unversioned, "sub-1")

    malformed = sqlite3.connect(":memory:")
    malformed.execute(f"CREATE TABLE {META} (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    malformed.execute(
        f"CREATE TABLE {SUBMISSIONS} (submission_id TEXT PRIMARY KEY)"
    )
    malformed.execute(
        f"INSERT INTO {META}(key, value) VALUES ('schema_version', '01')"
    )
    with pytest.raises(MockArchiveSchemaError):
        get_submission(malformed, "sub-1")


def test_unsupported_payload_version_fails_closed():
    conn = sqlite3.connect(":memory:")
    session, _ = _finished()
    _save(conn, session, submission_id="sub-payload")

    conn.execute(
        f"UPDATE {SUBMISSIONS} SET payload_version = ?, payload_json = ?"
        " WHERE submission_id = ?",
        (2, '{"payload_version":2}', "sub-payload"),
    )

    with pytest.raises(MockArchivePayloadError):
        get_submission(conn, "sub-payload")
    with pytest.raises(MockArchivePayloadError):
        list_history(conn)


def test_corrupt_or_mismatched_payload_fails_closed():
    corrupt = sqlite3.connect(":memory:")
    session, _ = _finished()
    _save(corrupt, session, submission_id="sub-corrupt")
    corrupt.execute(
        f"UPDATE {SUBMISSIONS} SET payload_json = 'not-json'"
        " WHERE submission_id = 'sub-corrupt'"
    )
    with pytest.raises(MockArchivePayloadError):
        get_submission(corrupt, "sub-corrupt")

    mismatch = sqlite3.connect(":memory:")
    _save(mismatch, session, submission_id="sub-mismatch")
    mismatch.execute(
        f"UPDATE {SUBMISSIONS} SET profile_id = 'someone-else'"
        " WHERE submission_id = 'sub-mismatch'"
    )
    with pytest.raises(MockArchivePayloadError):
        get_submission(mismatch, "sub-mismatch")


# --- input validation / isolation from global state -------------------------

def test_ids_and_profile_metadata_are_validated_before_any_write():
    conn = sqlite3.connect(":memory:")
    session, _ = _finished()

    invalid = [
        dict(submission_id="", profile_id=PROFILE, profile_version=1),
        dict(submission_id="   ", profile_id=PROFILE, profile_version=1),
        dict(submission_id="sub-1", profile_id="", profile_version=1),
        dict(submission_id="sub-1", profile_id=PROFILE, profile_version=0),
        dict(submission_id="sub-1", profile_id=PROFILE, profile_version=True),
        dict(submission_id="sub-1", profile_id=PROFILE, profile_version="1"),
    ]
    for kwargs in invalid:
        with pytest.raises(MockArchiveUsageError):
            save_finished_submission(conn, session, **kwargs)

    with pytest.raises(MockArchiveUsageError):
        save_finished_submission("not-a-connection", session,
                                 submission_id="sub-1", profile_id=PROFILE,
                                 profile_version=1)
    with pytest.raises(MockArchiveUsageError):
        save_finished_submission(conn, object(), submission_id="sub-1",
                                 profile_id=PROFILE, profile_version=1)
    with pytest.raises(MockArchiveUsageError):
        get_submission(conn, "")
    with pytest.raises(MockArchiveUsageError):
        list_history(conn, profile_id="")

    assert _tables(conn) == set()


def test_unrelated_tables_and_global_sqlite_state_are_untouched(tmp_path):
    db_path = tmp_path / "unrelated.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    conn.execute("INSERT INTO caller_notes(note) VALUES ('keep me')")
    conn.commit()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0

    session, _ = _finished()
    _save(conn, session)

    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    assert conn.execute("SELECT note FROM caller_notes").fetchall() == [("keep me",)]
    tables = _tables(conn)
    assert "caller_notes" in tables
    assert "schema_migrations" not in tables
    assert SUBMISSIONS in tables
    assert META in tables


def test_module_does_not_open_databases_or_import_the_store():
    source = inspect.getsource(mock_archive_module)
    assert "sqlite3.connect" not in source
    assert "from .store" not in source
    assert "import store" not in source
    assert "Path(" not in source
