"""Tests for NOTES-03: notebook migration v8 (``learner_notes``).

Scope
-----
* a genuine v7 fixture (migrations 0001-0007 applied and recorded by hand,
  exactly the way the Store migration runner does it) with preexisting
  sentinel data;
* the normal Store migration (explicit disposable path) upgrades v7 -> v8:
  ``learner_notes`` created, version 8 recorded, prior data preserved;
* re-running the migration is a no-op (idempotence);
* v7 sources are still supported: a genuine v7 database validates at v7 and
  backups cleanly;
* a synthetic inserted note survives a real backup -> restore roundtrip;
* the v8 learner JSON export continues to export the existing sections but
  deliberately omits the notes table — no note titles, bodies, ids or
  revisions anywhere in the document.

All fixture data is inserted via direct SQL so the tests stay independent of
the active notebook-store edits. The real learner database is never opened.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

from mathmentor.backup import backup, restore, validate_source
from mathmentor.export import build_export
from mathmentor.store import MIGRATIONS_DIR, Store

FIXED_NOW = "2026-12-02T09:00:00Z"
ATTEMPT_SENTINEL = "SENTINEL-V7-ATTEMPT-PROMPT-AAAA1111"
ATTEMPT_KEY_SENTINEL = "SENTINEL-V7-ATTEMPT-KEY-BBBB2222"
NOTE_ID = str(uuid.UUID(int=0x1001, version=4))
NOTE_TITLE_SENTINEL = "SENTINEL-NOTE-TITLE-CCCC3333"
NOTE_BODY_SENTINEL = "SENTINEL-NOTE-BODY-DDDD4444"


def _make_v7_fixture(path: Path) -> Path:
    """Build a genuine v7 database: migrations 0001-0007 applied and recorded,
    plus preexisting sentinel data.

    Mirrors ``Store.migrate`` (executescript + schema_migrations insert) but
    stops at v7, so the fixture is exactly what a v7-era database looks like.
    """
    conn = sqlite3.connect(path)
    try:
        for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            version = int(sql_file.name.split("_")[0])
            if version > 7:
                continue
            conn.executescript(sql_file.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (version, sql_file.stem, FIXED_NOW),
            )
            conn.commit()
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 7
        conn.execute(
            "INSERT INTO attempts (id, skill_id, kind, prompt, answer_kind, answer_value,"
            " seed, status, hint_level, assistance, parsed, correct, verified, graded,"
            " message, created_at, updated_at, submitted_at, attempt_kind)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 'none', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "att_sentinel_v7", "sn.counting", "count_items",
                ATTEMPT_SENTINEL, "integer", ATTEMPT_KEY_SENTINEL,
                424242, "submitted", "42", 1, 1, 1,
                "sentinel attempt", FIXED_NOW, FIXED_NOW, FIXED_NOW, "practice",
            ),
        )
        conn.execute(
            "INSERT INTO diagnostic_runs (id, kind, status, created_at, started_at)"
            " VALUES (?, ?, ?, ?, ?)",
            ("run_sentinel_v7", "start", "in_progress", FIXED_NOW, FIXED_NOW),
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _insert_synthetic_note(db_path: Path) -> None:
    """Insert one synthetic note via direct SQL (independent of note_store)."""
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO learner_notes (note_id, title, body, revision) VALUES (?, ?, ?, ?)",
            (NOTE_ID, NOTE_TITLE_SENTINEL, NOTE_BODY_SENTINEL, 1),
        )


def _sentinel_rows(db_path: Path):
    with sqlite3.connect(db_path) as conn:
        attempts = conn.execute(
            "SELECT id, prompt, answer_value FROM attempts WHERE id = 'att_sentinel_v7'"
        ).fetchone()
        runs = conn.execute(
            "SELECT id, kind, status FROM diagnostic_runs WHERE id = 'run_sentinel_v7'"
        ).fetchone()
        return attempts, runs


# --- v8 migration ─────────────────────────────────────────────────────────────

def test_store_migrates_genuine_v7_fixture_to_v8(tmp_path):
    db = _make_v7_fixture(tmp_path / "v7.db")

    # the normal Store migration runner applies pending migrations
    Store(db_path=db)

    with sqlite3.connect(db) as conn:
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        assert version == 8
        applied = [
            (row[0], row[1])
            for row in conn.execute("SELECT version, name FROM schema_migrations ORDER BY version")
        ]
        assert applied[-1] == (8, "0008_learner_notes")
        assert len(applied) == 8
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert "learner_notes" in tables
        # the stored columns match the NOTES-03 contract
        columns = conn.execute("PRAGMA table_info(learner_notes)").fetchall()
        assert [c[1] for c in columns] == ["note_id", "title", "body", "revision"]
        assert columns[0][5] == 1  # note_id is the primary key
    attempts, runs = _sentinel_rows(db)
    assert attempts is not None
    assert attempts[0] == "att_sentinel_v7"
    assert attempts[1] == ATTEMPT_SENTINEL
    assert attempts[2] == ATTEMPT_KEY_SENTINEL
    assert runs is not None
    assert runs[0] == "run_sentinel_v7"
    assert runs[2] == "in_progress"


def test_v7_fixture_migration_is_idempotent(tmp_path):
    db = _make_v7_fixture(tmp_path / "v7.db")

    # the constructor applies the migration; the database now records v8
    Store(db_path=db)
    with sqlite3.connect(db) as conn:
        before = [
            (row[0], row[1])
            for row in conn.execute("SELECT version, name FROM schema_migrations ORDER BY version")
        ]

    # the migration is additive and idempotent: a second Store records
    # nothing new and leaves the database exactly as it was
    Store(db_path=db)
    with sqlite3.connect(db) as conn:
        after = [
            (row[0], row[1])
            for row in conn.execute("SELECT version, name FROM schema_migrations ORDER BY version")
        ]
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
    assert before == after
    assert len(before) == 8
    assert version == 8
    attempts, runs = _sentinel_rows(db)
    assert attempts[1] == ATTEMPT_SENTINEL
    assert runs[0] == "run_sentinel_v7"


# --- v7 sources still supported ──────────────────────────────────────────────

def test_genuine_v7_source_still_validates_and_backups(tmp_path):
    db = _make_v7_fixture(tmp_path / "v7.db")

    facts = validate_source(db)
    assert facts["version"] == 7

    destination = tmp_path / "v7-backup.db"
    backup(db, destination)
    restored_facts = validate_source(destination)
    assert restored_facts["version"] == 7
    attempts, runs = _sentinel_rows(destination)
    assert attempts[1] == ATTEMPT_SENTINEL
    assert runs[0] == "run_sentinel_v7"


# --- backup -> restore preserves the synthetic note ──────────────────────────

def test_backup_restore_preserves_synthetic_note_and_v8_state(tmp_path):
    db = _make_v7_fixture(tmp_path / "v7.db")
    Store(db_path=db)

    _insert_synthetic_note(db)

    backup_file = tmp_path / "backup.db"
    restore_path = tmp_path / "restored.db"
    backup(db, backup_file)
    restore(backup_file, restore_path)

    with sqlite3.connect(restore_path) as conn:
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        assert version == 8
        row = conn.execute(
            "SELECT note_id, title, body, revision FROM learner_notes"
            " WHERE note_id = ?", (NOTE_ID,),
        ).fetchone()
    assert row is not None
    assert row[0] == NOTE_ID
    assert row[1] == NOTE_TITLE_SENTINEL
    assert row[2] == NOTE_BODY_SENTINEL
    assert row[3] == 1
    attempts, runs = _sentinel_rows(restore_path)
    assert attempts[1] == ATTEMPT_SENTINEL
    assert runs[0] == "run_sentinel_v7"


# --- v8 learner export omits the notes table ─────────────────────────────────

def test_v8_export_omits_notes_but_keeps_existing_sections(tmp_path):
    db = _make_v7_fixture(tmp_path / "v7.db")
    Store(db_path=db)
    _insert_synthetic_note(db)

    document = build_export(db)

    assert document["schema_version"] == 8
    assert document["summary"]["attempts_total"] == 1
    assert document["summary"]["attempts_submitted"] == 1

    # the notes table is never part of the export — no notes section anywhere
    def walk_keys(node):
        if isinstance(node, dict):
            for key, value in node.items():
                yield key
                yield from walk_keys(value)
        elif isinstance(node, list):
            for value in node:
                yield from walk_keys(value)

    keys = list(walk_keys(document))
    assert "notes" not in keys
    assert "learner_notes" not in keys

    rendered = json.dumps(document, ensure_ascii=False)
    assert NOTE_BODY_SENTINEL not in rendered
    assert NOTE_TITLE_SENTINEL not in rendered
    assert NOTE_ID not in rendered
    # the preexisting sentinel data is still exported (existing sections unchanged)
    assert ATTEMPT_SENTINEL in rendered
