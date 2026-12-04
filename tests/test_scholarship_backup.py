"""Regression test for AWARD05-M2: backup/restore keeps scholarship deadlines.

A deadline saved through the real scholarship store with its original nonzero
UTC offset must survive a local SQLite backup and restore intact — including
its source reference — and the source database must remain readable.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

from mathmentor.backup import backup, restore
from mathmentor.scholarship_criteria import SourceReference
from mathmentor.scholarship_store import get_award_deadline, save_award_deadline
from mathmentor.store import Store

AWARD_ID = "award-awd05-m2"


def test_backup_restore_preserves_scholarship_deadline_offset_and_source(tmp_path):
    source = tmp_path / "source.db"
    Store(db_path=source)  # real MathMentor schema at an explicit path

    source_ref = SourceReference("Awards Handbook", "2026.1")
    deadline = datetime(
        2026, 6, 1, 13, 30, tzinfo=timezone(timedelta(hours=5, minutes=30))
    )

    writer = sqlite3.connect(str(source))
    try:
        original = save_award_deadline(
            writer,
            award_id=AWARD_ID,
            display_name="Global Merit Scholarship",
            precision="instant",
            deadline=deadline,
            source=source_ref,
        )
    finally:
        writer.close()

    assert original["iso_value"] == "2026-06-01T13:30:00+05:30"
    assert original["source"] == {
        "reference": "Awards Handbook",
        "version": "2026.1",
    }

    backup_file = tmp_path / "scholarship-backup.db"
    restored_file = tmp_path / "scholarship-restored.db"
    backup(source, backup_file)
    restore(backup_file, restored_file)

    restored_reader = sqlite3.connect(str(restored_file))
    try:
        restored = get_award_deadline(restored_reader, AWARD_ID)
    finally:
        restored_reader.close()

    assert restored is not None
    assert restored == original
    assert restored["iso_value"] == "2026-06-01T13:30:00+05:30"
    assert restored["source"] == {
        "reference": "Awards Handbook",
        "version": "2026.1",
    }

    # The backup never makes the source unreadable or loses its record.
    source_reader = sqlite3.connect(str(source))
    try:
        assert get_award_deadline(source_reader, AWARD_ID) == original
    finally:
        source_reader.close()
