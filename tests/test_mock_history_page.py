"""TDD tests for EXAM07 bounded, keyset-paginated mock history summaries.

Contract under test:
* ``list_history_page`` reads only, reuses the EXAM04 caller-owned connection
  and namespaced schema, and never creates the journal on an empty read;
* page sizes are integers in 1..100 (bool excluded), defaulting to 20;
* ordering is exactly the existing total order: ``finished_at_utc`` DESC then
  ``submission_id`` ASC, including ties split across page boundaries;
* paging is keyset based (the SQL statement carries ``LIMIT limit + 1`` and a
  position predicate), not a whole-history fetch sliced in Python;
* a newer insert between pages never duplicates or reorders a continuation;
* optional profile id/version filters are exact and a cursor is bound to the
  exact filters that produced it;
* cursors are opaque, typed, strictly validated, and carry no learner answer
  material;
* summary rows expose only identity/timing/marks; raw answers, item ids,
  score JSON and mastery data never appear;
* the existing unpaginated ``list_history`` is unchanged.
"""
import base64
import inspect
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.exam_scoring import Exam, ExamItem, MarkingRule
from mathmentor.mock_archive import (
    MockArchivePayloadError,
    MockArchiveSchemaError,
    MockArchiveUsageError,
    list_history,
    list_history_page,
    save_finished_submission,
)
from mathmentor.timed_mock import FINISH_SUBMITTED, TimedMockSession

UTC = timezone.utc
BASE = datetime(2026, 4, 1, 9, 0, tzinfo=UTC)
PROFILE = "cbse-041-2026-27"
PRIVATE_ANSWER = "STUDENT-PRIVATE-ANSWER-do-not-leak-0f31c"
#: Distinct private item/test stimulus text that must never be summarised.
PRIVATE_ITEM_TEXT = "PRIVATE-ITEM-TEXT-never-in-history-7b2e"

_EXAM = Exam(
    (
        ExamItem("q-alpha", "algebra", 2, MarkingRule.full_credit()),
        ExamItem("q-beta", "calculus", 3, MarkingRule.full_credit()),
    )
)
_SPECS = {
    "q-alpha": AnswerSpec("integer", "17"),
    "q-beta": AnswerSpec("integer", "98765"),
}
#: q-alpha is verified (+2); the unparseable q-beta is unverified (3 marks).
_ANSWERS = {"q-alpha": "17", "q-beta": PRIVATE_ANSWER}

SUMMARY_KEYS = {
    "submission_id",
    "profile_id",
    "profile_version",
    "finished_at",
    "reason",
    "elapsed_seconds",
    "available_marks",
    "awarded_marks",
    "unverified_marks",
}


class FakeClock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


class RecordingConnection(sqlite3.Connection):
    """Records every executed statement so bounded retrieval is observable."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.statements = []

    def execute(self, sql, parameters=()):
        self.statements.append((" ".join(sql.split()), parameters))
        return super().execute(sql, parameters)


def _stamp(value):
    return (
        f"{value.year:04d}-{value.month:02d}-{value.day:02d}"
        f"T{value.hour:02d}:{value.minute:02d}:{value.second:02d}"
        f".{value.microsecond:06d}+00:00"
    )


def _archive(
    conn,
    submission_id,
    *,
    finished_at,
    profile_id=PROFILE,
    profile_version=1,
    answers=None,
):
    clock = FakeClock(finished_at - timedelta(seconds=60))
    session = TimedMockSession(_EXAM, _SPECS, 7200, clock)
    for item_id, text in (_ANSWERS if answers is None else answers).items():
        session.save_answer(item_id, text)
    clock.advance(60)
    session.finish()
    return save_finished_submission(
        conn,
        session,
        submission_id=submission_id,
        profile_id=profile_id,
        profile_version=profile_version,
    )


def _at(seconds):
    return BASE + timedelta(seconds=seconds)


def _ids(page):
    return [item["submission_id"] for item in page["items"]]


def _drain(conn, **kwargs):
    """Collect every page in one pass; returns (ids, raw pages)."""
    collected = []
    pages = []
    cursor = None
    while True:
        page = list_history_page(conn, cursor=cursor, **kwargs)
        pages.append(page)
        collected.extend(_ids(page))
        cursor = page["next_cursor"]
        if cursor is None:
            return collected, pages


def _tables(conn):
    return {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def _decode_cursor(cursor):
    padded = cursor + "=" * (-len(cursor) % 4)
    return json.loads(
        base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    )


def _raw_cursor(payload):
    raw = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _valid_cursor(**overrides):
    payload = {
        "v": 1,
        "t": "2026-04-01T09:00:00.000000+00:00",
        "s": "sub-cursor",
        "f": [None, None],
    }
    payload.update(overrides)
    return _raw_cursor(payload)


def _summary(submission_id, finished_at, profile_id=PROFILE, profile_version=1):
    return {
        "submission_id": submission_id,
        "profile_id": profile_id,
        "profile_version": profile_version,
        "finished_at": _stamp(finished_at),
        "reason": FINISH_SUBMITTED,
        "elapsed_seconds": 60,
        "available_marks": "5",
        "awarded_marks": "2",
        "unverified_marks": "3",
    }


# --- empty reads / schema isolation -----------------------------------------

def test_absent_schema_reads_as_empty_page_without_creating_the_journal():
    conn = sqlite3.connect(":memory:")

    page = list_history_page(conn)
    filtered = list_history_page(conn, profile_id=PROFILE, profile_version=1)

    assert page == {"items": [], "next_cursor": None}
    assert filtered == {"items": [], "next_cursor": None}
    assert _tables(conn) == set()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    assert conn.in_transaction is False


def test_empty_read_still_validates_input_and_cursor_before_schema_check():
    conn = sqlite3.connect(":memory:")

    with pytest.raises(MockArchiveUsageError):
        list_history_page(conn, limit=0)
    with pytest.raises(MockArchiveUsageError):
        list_history_page(conn, cursor="not-a-cursor")

    assert _tables(conn) == set()


# --- summary shape and privacy ---------------------------------------------

def test_summary_exposes_only_identity_timing_and_canonical_marks():
    conn = sqlite3.connect(":memory:")
    saved = _archive(conn, "sub-summary", finished_at=_at(0))

    page = list_history_page(conn)

    assert page["next_cursor"] is None
    assert len(page["items"]) == 1
    item = page["items"][0]
    assert set(item) == SUMMARY_KEYS
    assert item == _summary("sub-summary", _at(0))
    # Canonical archive marks are carried verbatim, never recomputed as floats
    # and never replaced with mastery values.
    assert item["available_marks"] == saved["score"]["available_marks"]
    assert item["awarded_marks"] == saved["score"]["awarded_marks"]
    assert item["unverified_marks"] == saved["score"]["unverified_marks"]
    assert all(isinstance(item[key], str) for key in (
        "available_marks", "awarded_marks", "unverified_marks",
    ))

    serialized = json.dumps(page, sort_keys=True)
    assert PRIVATE_ANSWER not in serialized
    assert PRIVATE_ITEM_TEXT not in serialized
    for forbidden in ("answers", "score", "items", "mastery", "q-alpha", "q-beta"):
        assert forbidden not in item
    assert "q-alpha" not in serialized
    assert "q-beta" not in serialized


def test_cursor_is_opaque_and_contains_no_learner_material():
    conn = sqlite3.connect(":memory:")
    for offset in range(3):
        _archive(conn, f"sub-{offset}", finished_at=_at(offset))

    page = list_history_page(conn, limit=1)
    cursor = page["next_cursor"]
    assert isinstance(cursor, str)
    assert PRIVATE_ANSWER not in cursor

    decoded = _decode_cursor(cursor)
    assert set(decoded) == {"v", "t", "s", "f"}
    assert PRIVATE_ANSWER not in json.dumps(decoded)
    assert "answers" not in decoded
    assert "q-alpha" not in json.dumps(decoded)
    # Only the keyset position and the active-filter binding are present.
    assert decoded == {
        "v": 1,
        "t": _stamp(_at(2)),
        "s": "sub-2",
        "f": [None, None],
    }


# --- total ordering, exact ties and keyset continuation ----------------------

def test_exact_ordering_and_ties_split_across_pages():
    conn = sqlite3.connect(":memory:")
    _archive(conn, "sub-z", finished_at=_at(10800))  # newest
    _archive(conn, "sub-b", finished_at=_at(7200))
    _archive(conn, "sub-a", finished_at=_at(7200))
    _archive(conn, "sub-t", finished_at=_at(7200))   # three-way tie
    _archive(conn, "sub-m", finished_at=_at(3600))
    _archive(conn, "sub-c", finished_at=_at(0))

    ids, pages = _drain(conn, limit=2)

    # Same total order as the existing unpaginated history.
    assert ids == [model["submission_id"] for model in list_history(conn)]
    assert ids == ["sub-z", "sub-a", "sub-b", "sub-t", "sub-m", "sub-c"]
    assert [len(page["items"]) for page in pages] == [2, 2, 2]
    assert pages[0]["next_cursor"] is not None
    assert pages[1]["next_cursor"] is not None
    assert pages[2]["next_cursor"] is None
    # The 7200 tie spans the first/second boundary: no skip, no repeat.
    assert _ids(pages[0]) == ["sub-z", "sub-a"]
    assert _ids(pages[1]) == ["sub-b", "sub-t"]


def test_newer_insert_between_pages_does_not_overlap_the_continuation():
    conn = sqlite3.connect(":memory:")
    for offset in (0, 60, 120):
        _archive(conn, f"old-{offset}", finished_at=_at(offset))

    first = list_history_page(conn, limit=2)
    assert _ids(first) == ["old-120", "old-60"]
    cursor = first["next_cursor"]
    assert cursor is not None

    _archive(conn, "new-later", finished_at=_at(600))

    second = list_history_page(conn, limit=2, cursor=cursor)
    assert _ids(second) == ["old-0"]
    assert second["next_cursor"] is None
    assert set(_ids(first)).isdisjoint(_ids(second))
    assert "new-later" not in _ids(second)

    fresh = list_history_page(conn, limit=2)
    assert _ids(fresh) == ["new-later", "old-120"]


def test_same_instant_insert_with_a_later_id_appears_on_continuation_only():
    conn = sqlite3.connect(":memory:")
    _archive(conn, "tie-b", finished_at=_at(60))
    _archive(conn, "tie-a", finished_at=_at(0))

    first = list_history_page(conn, limit=1)
    assert _ids(first) == ["tie-b"]
    cursor = first["next_cursor"]

    _archive(conn, "tie-c", finished_at=_at(60))  # sorts after tie-b

    second = list_history_page(conn, limit=5, cursor=cursor)
    assert _ids(second) == ["tie-c", "tie-a"]
    assert second["next_cursor"] is None


# --- filters and cursor/filter binding --------------------------------------

def _seed_profiles(conn):
    _archive(conn, "sub-a1", finished_at=_at(0), profile_id="profile-a",
             profile_version=1)
    _archive(conn, "sub-b1", finished_at=_at(60), profile_id="profile-b",
             profile_version=1)
    _archive(conn, "sub-a2", finished_at=_at(120), profile_id="profile-a",
             profile_version=2)
    _archive(conn, "sub-a3", finished_at=_at(180), profile_id="profile-a",
             profile_version=1)
    _archive(conn, "sub-b2", finished_at=_at(240), profile_id="profile-b",
             profile_version=1)


def test_profile_filters_are_exact_and_page_consistently():
    conn = sqlite3.connect(":memory:")
    _seed_profiles(conn)

    ids, _ = _drain(conn, limit=1, profile_id="profile-a")
    assert ids == ["sub-a3", "sub-a2", "sub-a1"]

    ids, _ = _drain(conn, limit=1, profile_id="profile-a", profile_version=1)
    assert ids == ["sub-a3", "sub-a1"]

    ids, _ = _drain(conn, limit=2, profile_version=1)
    assert ids == ["sub-b2", "sub-a3", "sub-b1", "sub-a1"]

    ids, _ = _drain(conn, limit=2, profile_id="profile-b", profile_version=1)
    assert ids == ["sub-b2", "sub-b1"]

    assert list_history_page(conn, profile_id="profile-b",
                             profile_version=2)["items"] == []


def test_cursor_is_bound_to_the_exact_active_filters():
    conn = sqlite3.connect(":memory:")
    _seed_profiles(conn)

    cursor = list_history_page(conn, limit=1, profile_id="profile-a")["next_cursor"]
    assert cursor is not None
    for kwargs in (
        {"profile_id": "profile-b"},
        {"profile_id": "profile-a", "profile_version": 1},
        {"profile_id": "profile-a", "profile_version": 2},
        {},
    ):
        with pytest.raises(MockArchiveUsageError):
            list_history_page(conn, cursor=cursor, **kwargs)
    # The exact active filter still works.
    page = list_history_page(conn, cursor=cursor, limit=5, profile_id="profile-a")
    assert _ids(page) == ["sub-a2", "sub-a1"]

    versioned = list_history_page(
        conn, limit=1, profile_id="profile-a", profile_version=1
    )["next_cursor"]
    with pytest.raises(MockArchiveUsageError):
        list_history_page(conn, cursor=versioned, profile_id="profile-a")
    with pytest.raises(MockArchiveUsageError):
        list_history_page(conn, cursor=versioned, profile_id="profile-b",
                          profile_version=1)

    unfiltered = list_history_page(conn, limit=1)["next_cursor"]
    with pytest.raises(MockArchiveUsageError):
        list_history_page(conn, cursor=unfiltered, profile_id="profile-a")


def test_cursor_is_bound_to_a_version_only_filter():
    conn = sqlite3.connect(":memory:")
    _seed_profiles(conn)

    cursor = list_history_page(
        conn, limit=2, profile_version=1
    )["next_cursor"]
    assert cursor is not None
    page = list_history_page(
        conn, cursor=cursor, limit=5, profile_version=1
    )
    assert _ids(page) == ["sub-b1", "sub-a1"]

    for kwargs in (
        {"profile_version": 2},
        {"profile_id": "profile-a", "profile_version": 1},
        {},
    ):
        with pytest.raises(MockArchiveUsageError):
            list_history_page(conn, cursor=cursor, **kwargs)


# --- reuse of archive fail-closed semantics --------------------------------

def test_page_fails_closed_on_a_newer_archive_schema():
    conn = sqlite3.connect(":memory:")
    _archive(conn, "sub-1", finished_at=_at(0))
    conn.execute(
        "UPDATE mathmentor_mock_archive_meta SET value = '2'"
        " WHERE key = 'schema_version'"
    )

    with pytest.raises(MockArchiveSchemaError):
        list_history_page(conn)


def test_page_fails_closed_on_a_corrupt_stored_payload():
    conn = sqlite3.connect(":memory:")
    _archive(conn, "sub-1", finished_at=_at(0))
    conn.execute(
        "UPDATE mathmentor_mock_archive_submissions SET payload_json = 'not-json'"
        " WHERE submission_id = 'sub-1'"
    )

    with pytest.raises(MockArchivePayloadError):
        list_history_page(conn)


# --- cursor validation ------------------------------------------------------

@pytest.mark.parametrize("cursor", [b"abc", 123, True, [], {}, "", "!!!!", "a=b"])
def test_non_string_or_malformed_cursors_are_rejected(cursor):
    conn = sqlite3.connect(":memory:")
    _archive(conn, "sub-1", finished_at=_at(0))

    with pytest.raises(MockArchiveUsageError):
        list_history_page(conn, cursor=cursor)


def test_cursor_payload_is_typed_versioned_and_strictly_shaped():
    conn = sqlite3.connect(":memory:")
    _archive(conn, "sub-1", finished_at=_at(0))

    bad_payloads = [
        {},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1"},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": [None, None], "extra": 1},
        {"v": 2, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": [None, None]},
        {"v": True, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": [None, None]},
        {"v": 1, "t": "2026-04-01 09:00:00", "s": "sub-1",
         "f": [None, None]},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "",
         "f": [None, None]},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": 7,
         "f": [None, None]},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": "profile-a"},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": ["profile-a"]},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": [7, 1]},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": ["profile-a", 0]},
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": ["profile-a", True]},
        # Answer material must never be accepted inside a cursor.
        {"v": 1, "t": "2026-04-01T09:00:00.000000+00:00", "s": "sub-1",
         "f": [None, None], "answers": {"q-alpha": PRIVATE_ANSWER}},
    ]
    for payload in bad_payloads:
        with pytest.raises(MockArchiveUsageError):
            list_history_page(conn, cursor=_raw_cursor(payload))

    with pytest.raises(MockArchiveUsageError):
        list_history_page(conn, cursor=_valid_cursor() + "=")


# --- page size bounds and default ------------------------------------------

@pytest.mark.parametrize(
    "limit", [0, -1, 101, 10_000, True, False, 1.0, "20", None]
)
def test_invalid_page_sizes_are_rejected(limit):
    conn = sqlite3.connect(":memory:")

    with pytest.raises(MockArchiveUsageError):
        list_history_page(conn, limit=limit)


def test_limit_one_and_default_twenty_with_a_full_trailing_page():
    conn = sqlite3.connect(":memory:")
    for offset in range(21):
        _archive(conn, f"sub-{offset:02d}", finished_at=_at(offset * 60))

    first = list_history_page(conn)
    assert len(first["items"]) == 20
    assert first["next_cursor"] is not None
    assert first["items"][0]["submission_id"] == "sub-20"

    last = list_history_page(conn, cursor=first["next_cursor"])
    assert _ids(last) == ["sub-00"]
    assert last["next_cursor"] is None

    one = list_history_page(conn, limit=1)
    assert len(one["items"]) == 1
    assert one["next_cursor"] is not None

    maximum = list_history_page(conn, limit=100)
    assert len(maximum["items"]) == 21
    assert maximum["next_cursor"] is None


def test_exactly_limit_rows_is_a_last_page():
    conn = sqlite3.connect(":memory:")
    for offset in range(3):
        _archive(conn, f"sub-{offset}", finished_at=_at(offset))

    page = list_history_page(conn, limit=3)
    assert len(page["items"]) == 3
    assert page["next_cursor"] is None

    over = list_history_page(conn, limit=2)
    assert len(over["items"]) == 2
    assert over["next_cursor"] is not None
    tail = list_history_page(conn, cursor=over["next_cursor"], limit=2)
    assert len(tail["items"]) == 1
    assert tail["next_cursor"] is None


# --- bounded SQL retrieval --------------------------------------------------

def test_query_is_bounded_by_limit_plus_one_and_runs_one_submission_select():
    conn = sqlite3.connect(":memory:", factory=RecordingConnection)
    for offset in range(5):
        _archive(conn, f"sub-{offset}", finished_at=_at(offset))

    conn.statements.clear()
    first = list_history_page(conn, limit=2)

    assert len(first["items"]) == 2
    assert first["next_cursor"] is not None
    first_statements = [
        (sql, parameters)
        for sql, parameters in conn.statements
        if "FROM mathmentor_mock_archive_submissions" in sql
        and "ORDER BY finished_at_utc DESC, submission_id ASC" in sql
    ]
    assert len(first_statements) == 1
    assert "LIMIT ?" in first_statements[0][0]
    assert first_statements[0][1][-1] == 3  # limit + 1

    conn.statements.clear()
    page = list_history_page(conn, limit=2, cursor=first["next_cursor"])

    assert len(page["items"]) == 2
    assert page["next_cursor"] is not None
    statements = [
        (sql, parameters)
        for sql, parameters in conn.statements
        if "FROM mathmentor_mock_archive_submissions" in sql
        and "ORDER BY finished_at_utc DESC, submission_id ASC" in sql
    ]
    assert len(statements) == 1
    sql, parameters = statements[0]
    assert "LIMIT ?" in sql
    assert parameters[-1] == 3  # limit + 1
    assert "finished_at_utc < ?" in sql
    assert "submission_id > ?" in sql
    assert parameters[:3] == [
        _stamp(_at(3)), _stamp(_at(3)), "sub-3",
    ]


# --- caller transaction / existing API unchanged ---------------------------

def test_reader_never_commits_or_rolls_back_a_caller_transaction(tmp_path):
    db_path = tmp_path / "history-page.db"
    conn = sqlite3.connect(str(db_path))
    _archive(conn, "sub-kept", finished_at=_at(0))
    conn.execute("CREATE TABLE caller_notes (id INTEGER PRIMARY KEY, note TEXT)")
    conn.commit()

    conn.execute("INSERT INTO caller_notes(note) VALUES ('pending')")
    assert conn.in_transaction is True

    page = list_history_page(conn)

    assert _ids(page) == ["sub-kept"]
    assert conn.in_transaction is True
    assert conn.execute("SELECT note FROM caller_notes").fetchall() == [("pending",)]
    conn.rollback()
    assert conn.in_transaction is False
    assert conn.execute("SELECT COUNT(*) FROM caller_notes").fetchone()[0] == 0
    assert _ids(list_history_page(conn)) == ["sub-kept"]
    conn.close()


def test_existing_list_history_is_unchanged_and_matches_full_pagination():
    conn = sqlite3.connect(":memory:")
    for offset in range(4):
        _archive(conn, f"sub-{offset}", finished_at=_at(offset))

    history = list_history(conn)
    paged, pages = _drain(conn, limit=1)

    assert paged == [model["submission_id"] for model in history]
    assert [len(page["items"]) for page in pages] == [1, 1, 1, 1]
    assert len(list_history(conn)) == 4
    assert conn.execute(
        "SELECT COUNT(*) FROM mathmentor_mock_archive_submissions"
    ).fetchone()[0] == 4

    signature = inspect.signature(list_history)
    assert list(signature.parameters) == ["conn", "profile_id", "profile_version"]
    assert signature.parameters["profile_id"].default is None
    assert signature.parameters["profile_version"].default is None

    page_signature = inspect.signature(list_history_page)
    assert list(page_signature.parameters) == [
        "conn", "limit", "cursor", "profile_id", "profile_version",
    ]
    assert page_signature.parameters["limit"].default == 20
    assert page_signature.parameters["cursor"].default is None
