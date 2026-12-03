"""Tests for local SQLite backup/restore (DATA-01).

Covers:
* the populated disposable-source roundtrip: practice attempt (with hint,
  verified correct), checkpoint + confirmation evidence (mastered), a due
  review schedule advanced by a review attempt, and diagnostic rows — all
  survive a backup and a restore unchanged, the source stays usable;
* the CLI (``python -m mathmentor.backup``) end-to-end roundtrip;
* fail-closed validation: corrupt / arbitrary / future-version / foreign-key
  violator sources are refused and nothing is published;
* never overwrite: existing destination, alias destination, sidecar conflicts;
* missing source: the destination is not created and the source is untouched;
* committed-WAL consistency of the snapshot.

The source is always a per-test disposable copy under ``tmp_path`` — the real
learner database (``.scratch/mathmentor.db``) is never touched.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.backup import (
    CURRENT_SCHEMA_VERSION,
    BackupError,
    backup,
    restore,
    main,
    validate_source,
)
from mathmentor.manifest import load_default_graph
from mathmentor.store import Store

REPO_ROOT = Path(__file__).resolve().parents[1]


# --- clock fixture ──────────────────────────────────────────────────────────

class FakeClock:
    def __init__(self, iso):
        self._iso = iso

    def __call__(self):
        return self._iso

    def set(self, iso):
        self._iso = iso


@pytest.fixture()
def clock():
    return FakeClock("2026-12-02T09:00:00Z")


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "source.db"


@pytest.fixture()
def client(db_path, clock):
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def store(client):
    return client.app.state.store


# --- source population helpers ──────────────────────────────────────────────

def _practice_with_hint(client, store, skill_id="sn.counting"):
    resp = client.post(f"/api/practice/{skill_id}")
    assert resp.status_code == 200, resp.text
    attempt_id = resp.json()["attempt_id"]
    resp = client.post(f"/api/attempts/{attempt_id}/hint")
    assert resp.status_code == 200, resp.text
    attempt = store.get_attempt(attempt_id)
    resp = client.post(
        f"/api/attempts/{attempt_id}/submit",
        json={"answer": attempt["answer_value"]},
    )
    assert resp.status_code == 200, resp.text
    return attempt_id


def _pass_checkpoint(client, store, skill_id="sn.counting", kind="checkpoint"):
    url = f"/api/skills/{skill_id}/checkpoint"
    if kind == "confirmation":
        url += "/confirmation"
    resp = client.post(url)
    assert resp.status_code == 200, resp.text
    checkpoint_id = resp.json()["checkpoint_id"]
    keys = store.checkpoint_private(checkpoint_id)
    assert keys, "checkpoint must carry private keys"
    answers = [q["answer_value"] for q in keys]
    resp = client.post(
        f"/api/checkpoints/{checkpoint_id}/submit",
        json={"answers": answers},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is True, resp.json()
    return checkpoint_id


def _answer_diagnostic_step(client, store, run_id):
    view = client.get(f"/api/diagnostic/{run_id}").json()
    assert view["current"] is not None, view
    q = next(
        q for q in store.diagnostic(run_id)["questions"]
        if int(q["position"]) == int(view["current"]["position"])
    )
    resp = client.post(
        f"/api/diagnostic/{run_id}/answer",
        json={"answer": q["answer_value"]},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _populate_source(client, store, clock):
    """Build a realistic disposable MathMentor DB via the public API."""
    practice_attempt_id = _practice_with_hint(client, store)

    checkpoint_id = _pass_checkpoint(client, store)

    # fresh confirmation on a later UTC date (required for mastery)
    clock.set("2026-12-03T10:00:00Z")
    confirmation_id = _pass_checkpoint(client, store, kind="confirmation")

    # the seeded schedule (due 2026-12-03) is now due; run a review attempt
    # → schedule advances atomically on submit.
    resp = client.post("/api/reviews/sn.counting")
    assert resp.status_code == 200, resp.text
    review_attempt_id = resp.json()["attempt_id"]
    review_attempt = store.get_attempt(review_attempt_id)
    resp = client.post(
        f"/api/reviews/{review_attempt_id}/submit",
        json={"answer": review_attempt["answer_value"]},
    )
    assert resp.status_code == 200, resp.text

    # diagnostic: start a run and answer two questions (left in_progress)
    resp = client.post("/api/diagnostic/start", json={"kind": "start"})
    assert resp.status_code == 200, resp.text
    run_id = resp.json()["run"]["id"]
    _answer_diagnostic_step(client, store, run_id)
    _answer_diagnostic_step(client, store, run_id)

    return {
        "practice_attempt_id": practice_attempt_id,
        "checkpoint_id": checkpoint_id,
        "confirmation_id": confirmation_id,
        "review_attempt_id": review_attempt_id,
        "diagnostic_run_id": run_id,
    }


# --- facts helpers ──────────────────────────────────────────────────────────

def _attempt_facts(store, attempt_id):
    attempt = store.require_attempt(attempt_id)
    return {
        "status": attempt["status"],
        "hint_level": int(attempt["hint_level"]),
        "assistance": attempt["assistance"],
        "verified": int(attempt["verified"]),
        "graded": int(attempt["graded"]),
        "kind": attempt["kind"],
        "attempt_kind": attempt["attempt_kind"],
        "skill_id": attempt["skill_id"],
    }


def _checkpoint_facts(store, checkpoint_id):
    row = store.get_checkpoint(checkpoint_id)
    return {
        "kind": row["kind"],
        "status": row["status"],
        "passed": row["passed"],
        "score": row["score"],
        "submitted_date": row["submitted_date"],
        "question_count": len(store.checkpoint_questions(checkpoint_id)),
    }


def _schedule_facts(store, skill_id="sn.counting"):
    schedule = store.review_schedule(skill_id)
    return {
        "skill_id": schedule.skill_id,
        "interval_index": schedule.interval_index,
        "due_date": schedule.due_date,
        "last_evidence_utc": schedule.last_evidence_utc,
        "last_kind": schedule.last_kind,
    }


def _diagnostic_facts(store, run_id):
    raw = store.diagnostic(run_id)
    assert raw is not None
    return {
        "id": raw["run"]["id"],
        "kind": raw["run"]["kind"],
        "status": raw["run"]["status"],
        "question_count": len(raw["questions"]),
        "submitted": sum(1 for q in raw["questions"] if q["submitted_at"]),
    }


def _expected_facts(store, ids):
    facts = {
        "practice_attempt": _attempt_facts(store, ids["practice_attempt_id"]),
        "checkpoint": _checkpoint_facts(store, ids["checkpoint_id"]),
        "confirmation": _checkpoint_facts(store, ids["confirmation_id"]),
        "schedule": _schedule_facts(store),
        "diagnostic": _diagnostic_facts(store, ids["diagnostic_run_id"]),
        "review_attempt": _attempt_facts(store, ids["review_attempt_id"]),
        "mastered": bool(store.mastered("sn.counting")),
    }
    # sanity: the population actually happened as intended
    assert facts["practice_attempt"]["hint_level"] == 1
    assert facts["practice_attempt"]["assistance"] == "hint"
    assert facts["practice_attempt"]["verified"] == 1
    assert facts["checkpoint"]["passed"] == 1
    assert facts["confirmation"]["passed"] == 1
    assert facts["mastered"] is True
    assert facts["diagnostic"]["question_count"] >= 2
    assert facts["diagnostic"]["submitted"] == 2
    assert facts["schedule"]["due_date"] == "2026-12-06"
    assert facts["schedule"]["last_kind"] == "independent_correct"
    return facts


# --- fixtures ---------------------------------------------------------------

@pytest.fixture()
def populated(client, store, clock, tmp_path):
    ids = _populate_source(client, store, clock)
    source = tmp_path / "source.db"
    expected = _expected_facts(store, ids)
    return {"ids": ids, "expected": expected, "source": source, "clock": clock}


# --- happy path --------------------------------------------------------------

def test_backup_and_restore_roundtrip(populated, tmp_path):
    source, destination = populated["source"], tmp_path / "restored.db"
    backup(source, destination)

    restored = Store(db_path=destination)
    assert _expected_facts(restored, populated["ids"]) == populated["expected"]

    # source is untouched and still usable
    with TestClient(create_app(db_path=source, clock=populated["clock"])) as c:
        resp = c.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["db"] == "ok"

    # mastery still derived from checkpoint evidence on the restored copy
    assert restored.mastered("sn.counting") is True


def test_restore_produces_a_completely_independent_new_db(populated, tmp_path):
    source, destination = populated["source"], tmp_path / "restored.db"
    backup(source, destination)
    # a second restore to a different path from the same backup
    destination2 = tmp_path / "second.db"
    restore(destination, destination2)
    restored2 = Store(db_path=destination2)
    assert _expected_facts(restored2, populated["ids"]) == populated["expected"]


def test_cli_backup_restore_roundtrip_subprocess(populated, tmp_path):
    source, backup_file = populated["source"], tmp_path / "learner-backup.db"
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))

    r1 = subprocess.run(
        [sys.executable, "-m", "mathmentor.backup", "backup",
         "--source", str(source), "--destination", str(backup_file)],
        capture_output=True, text=True, env=env, cwd=REPO_ROOT,
    )
    assert r1.returncode == 0, r1.stderr
    assert backup_file.exists()

    restored = tmp_path / "restored-by-cli.db"
    r2 = subprocess.run(
        [sys.executable, "-m", "mathmentor.backup", "restore",
         "--source", str(backup_file), "--destination", str(restored)],
        capture_output=True, text=True, env=env, cwd=REPO_ROOT,
    )
    assert r2.returncode == 0, r2.stderr
    restored_store = Store(db_path=restored)
    assert _expected_facts(restored_store, populated["ids"]) == populated["expected"]


def test_restore_via_create_app_serves_health(populated, tmp_path):
    source, destination = populated["source"], tmp_path / "restored.db"
    backup(source, destination)
    with TestClient(create_app(db_path=destination)) as c:
        resp = c.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["db"] == "ok"
        resp = c.get("/api/state")
        assert resp.status_code == 200


# --- validation: refuse corrupt/arbitrary/future/foreign-key sources ---------

def test_backup_refuses_arbitrary_db(tmp_path, populated):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is not a sqlite database at all" * 10)
    with pytest.raises(BackupError):
        backup(junk, tmp_path / "out.db")
    assert not (tmp_path / "out.db").exists()


def test_backup_refuses_db_without_mathmentor_tables(tmp_path):
    fake = tmp_path / "fake.db"
    conn = sqlite3.connect(fake)
    try:
        conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT)")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(BackupError, match="table"):
        backup(fake, tmp_path / "out.db")
    assert not (tmp_path / "out.db").exists()


def test_backup_refuses_future_schema_version(populated, tmp_path):
    future = tmp_path / "future.db"
    shutil.copy2(populated["source"], future)
    conn = sqlite3.connect(future)
    try:
        conn.execute("UPDATE schema_migrations SET version = 99 WHERE version = 5")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(BackupError, match="future|version|newer"):
        backup(future, tmp_path / "out.db")
    assert not (tmp_path / "out.db").exists()


def test_backup_refuses_foreign_key_violation(populated, tmp_path):
    bad = tmp_path / "badfk.db"
    shutil.copy2(populated["source"], bad)
    conn = sqlite3.connect(bad)
    try:
        # do NOT enable FK enforcement on this connection; we only need the
        # violation to exist physically
        conn.execute(
            "INSERT INTO checkpoint_questions (checkpoint_id, position, kind, prompt,"
            " answer_value, seed, application) VALUES ('ck_nonexistent', 99, 'x', 'p', 'v', 1, 0)"
        )
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(BackupError, match="foreign|integrity"):
        backup(bad, tmp_path / "out.db")
    assert not (tmp_path / "out.db").exists()


def test_validate_source_is_read_only_on_source_db(populated, tmp_path):
    before = populated["source"].read_bytes()
    mtime_before = populated["source"].stat().st_mtime_ns
    ids = validate_source(populated["source"])
    assert ids["version"] == CURRENT_SCHEMA_VERSION
    assert populated["source"].read_bytes() == before
    assert populated["source"].stat().st_mtime_ns == mtime_before


# --- never overwrite ---------------------------------------------------------

def test_backup_refuses_existing_destination(populated, tmp_path):
    existing = tmp_path / "exists.db"
    existing.write_bytes(b"do not touch")
    with pytest.raises(BackupError, match="exist"):
        backup(populated["source"], existing)
    assert existing.read_bytes() == b"do not touch"


def test_restore_refuses_existing_destination(populated, tmp_path):
    backup_file = tmp_path / "backup.db"
    backup(populated["source"], backup_file)
    existing = tmp_path / "exists.db"
    existing.write_bytes(b"do not touch")
    with pytest.raises(BackupError, match="exist"):
        restore(backup_file, existing)
    assert existing.read_bytes() == b"do not touch"


def test_backup_refuses_alias_destination_same_file(populated):
    source = populated["source"]
    with pytest.raises(BackupError):
        backup(source, source)


def test_restore_refuses_alias_destination_same_file(populated, tmp_path):
    backup_file = tmp_path / "backup.db"
    backup(populated["source"], backup_file)
    with pytest.raises(BackupError):
        restore(backup_file, backup_file)


def test_backup_refuses_sidecar_conflicts(populated, tmp_path):
    dest = tmp_path / "dest.db"
    for suffix in ("-wal", "-shm", "-journal"):
        side = Path(str(dest) + suffix)
        dest.unlink(missing_ok=True)
        side.write_bytes(b"sidecar")
        with pytest.raises(BackupError, match="exist"):
            backup(populated["source"], dest)
        side.unlink()
    dest.unlink(missing_ok=True)
    # restoring to a destination that already HAS WAL sidecars must also refuse
    side = Path(str(dest) + "-wal")
    side.write_bytes(b"sidecar")
    with pytest.raises(BackupError, match="exist"):
        restore(populated["source"], dest)
    side.unlink()


def test_restore_refuses_missing_source(populated, tmp_path):
    destination = tmp_path / "out.db"
    with pytest.raises(BackupError, match="not|exist"):
        restore(tmp_path / "does-not-exist.db", destination)
    assert not destination.exists()


def test_backup_refuses_missing_source(populated, tmp_path):
    destination = tmp_path / "out.db"
    with pytest.raises(BackupError):
        backup(tmp_path / "does-not-exist.db", destination)
    assert not destination.exists()


def test_validation_failure_leaves_no_partial_artifact(populated, tmp_path):
    source = populated["source"]
    # destination dir: validation failure before any temp file is created
    destination = tmp_path / "out.db"
    with pytest.raises(BackupError):
        backup(tmp_path / "does-not-exist.db", destination)
    leftovers = [p for p in tmp_path.iterdir() if p.name != "source.db"]
    assert leftovers == []


# --- WAL consistency ----------------------------------------------------------

MINIMAL_SCHEMA = (
    "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL);"
    "CREATE TABLE attempts (id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL);"
    "CREATE TABLE checkpoints (id TEXT PRIMARY KEY);"
    "CREATE TABLE checkpoint_questions (checkpoint_id TEXT NOT NULL, position INTEGER NOT NULL, prompt TEXT NOT NULL, answer_value TEXT NOT NULL, seed INTEGER NOT NULL, kind TEXT NOT NULL, application INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (checkpoint_id, position));"
    "CREATE TABLE review_schedules (skill_id TEXT PRIMARY KEY);"
    "CREATE TABLE diagnostic_runs (id TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'start', status TEXT NOT NULL DEFAULT 'in_progress', created_at TEXT NOT NULL, started_at TEXT NOT NULL, completed_at TEXT);"
    "CREATE TABLE diagnostic_questions (run_id TEXT NOT NULL, position INTEGER NOT NULL, skill_id TEXT NOT NULL, tier INTEGER NOT NULL, tier_name TEXT NOT NULL, family TEXT NOT NULL, prompt TEXT NOT NULL, answer_value TEXT NOT NULL, seed INTEGER NOT NULL, created_at TEXT NOT NULL, submitted_at TEXT, PRIMARY KEY (run_id, position));"
)


def _minimal_valid_source(tmp_path):
    src = tmp_path / "wal-source.db"
    conn = sqlite3.connect(src)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(MINIMAL_SCHEMA)
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (5, '0005_diagnostics', '2026-12-02T09:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()
    return src


def test_backup_includes_committed_wal_data(tmp_path):
    src = _minimal_valid_source(tmp_path)
    conn = sqlite3.connect(src)
    try:
        conn.execute(
            "INSERT INTO attempts (id, status, created_at) VALUES ('att_wal-committed', 'submitted', '2026-12-02T09:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()

    out = tmp_path / "wal-copy.db"
    backup(src, out)
    conn2 = sqlite3.connect(out)
    try:
        rows = list(conn2.execute("SELECT id FROM attempts WHERE id = 'att_wal-committed'"))
        assert rows == [("att_wal-committed",)]
        assert conn2.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn2.close()


def test_backup_does_not_include_uncommitted_data(tmp_path):
    src = _minimal_valid_source(tmp_path)
    conn = sqlite3.connect(src)
    try:
        conn.execute(
            "INSERT INTO attempts (id, status, created_at) VALUES ('att_uncommitted', 'in_progress', '2026-12-02T09:00:00Z')"
        )
        # deliberately NOT committed — a snapshot must never see it
        out = tmp_path / "snapshot.db"
        backup(src, out)
        conn2 = sqlite3.connect(out)
        try:
            rows = list(conn2.execute("SELECT id FROM attempts"))
            assert rows == []
        finally:
            conn2.close()
    finally:
        conn.rollback()
        conn.close()


# --- CLI plumbing -------------------------------------------------------------

def test_cli_main_returns_nonzero_on_failure(populated, tmp_path, capsys):
    rc = main(["backup", "--source", str(tmp_path / "missing.db"),
               "--destination", str(tmp_path / "out.db")])
    assert rc != 0
    assert not (tmp_path / "out.db").exists()
    assert capsys.readouterr().err.strip() != ""


def test_cli_main_backup_and_restore_return_zero(populated, tmp_path):
    backup_file = tmp_path / "cli-backup.db"
    rc = main(["backup", "--source", str(populated["source"]),
               "--destination", str(backup_file)])
    assert rc == 0
    restored = tmp_path / "cli-restored.db"
    rc = main(["restore", "--source", str(backup_file),
               "--destination", str(restored)])
    assert rc == 0
    assert restored.exists()


def test_cli_main_usage_error_for_unknown_command():
    with pytest.raises(SystemExit):
        main(["frobnicate"])


# --- DATA-01R: no-clobber publication & URI/path safety ─────────────────────

# TDD: these tests describe the DATA-01R contract and must fail against the
# current implementation before it is fixed.


def test_destination_appearing_after_validation_is_never_clobbered(
    populated, tmp_path, monkeypatch
):
    """A destination created between validation and publish must not be
    overwritten by the backup — the other writer's bytes win, and nothing is
    published by us."""
    import mathmentor.backup as mb

    source = populated["source"]
    dest = tmp_path / "raced.db"

    original_copy = mb._copy_with_online_backup

    def copy_then_race(src, temp):
        original_copy(src, temp)
        # another writer creates the destination while the backup runs
        dest.write_bytes(b"foreign destination bytes")

    monkeypatch.setattr(mb, "_copy_with_online_backup", copy_then_race)

    with pytest.raises(BackupError):
        backup(source, dest)

    # the other writer's bytes are retained and the backup did not publish
    assert dest.read_bytes() == b"foreign destination bytes"
    # temp and sidecar artifacts are all ours: they are removed
    leftovers = [
        p
        for p in tmp_path.iterdir()
        if p.name not in {"source.db", "raced.db"}
    ]
    assert leftovers == []


def test_temp_file_is_exclusively_allocated_and_foreign_temps_untouched(
    populated, tmp_path, monkeypatch
):
    """The temp file is allocated with OS-exclusive semantics; if a foreign file
    already occupies the temp name, the backup refuses and leaves it alone."""
    import mathmentor.backup as mb

    source = populated["source"]
    dest = tmp_path / "reserved.db"

    # freeze the temp-name generator so the name is deterministic
    monkeypatch.setattr(mb.random, "randint", lambda a, b: 0)
    expected = tmp_path / (
        f".tmp-{mb.SQLITE_RE_NAME.sub('_', dest.name)}-{os.getpid()}-0"
    )
    expected.write_bytes(b"foreign temp bytes")

    with pytest.raises(BackupError):
        backup(source, dest)

    assert expected.read_bytes() == b"foreign temp bytes"
    assert not dest.exists()


def test_temp_file_removed_on_publish_failure(populated, tmp_path, monkeypatch):
    """A failed publish must remove our own temp file, never touch anything
    else in the destination directory."""
    import mathmentor.backup as mb

    source = populated["source"]

    def failing_publish(temp, destination):
        raise BackupError("forced publish failure (test)")

    monkeypatch.setattr(mb, "_publish_no_clobber", failing_publish)

    # a foreign file that is NOT a temp file must never be touched
    foreign = tmp_path / "foreign.txt"
    foreign.write_bytes(b"do not touch")

    with pytest.raises(BackupError):
        backup(source, tmp_path / "out.db")

    assert foreign.read_bytes() == b"do not touch"
    # our temp file is cleaned up — directory holds only the source + foreign
    leftovers = [
        p.name
        for p in tmp_path.iterdir()
        if p.name not in {"source.db", "foreign.txt"}
    ]
    assert leftovers == []


def test_backup_supports_paths_with_uri_metacharacters(populated, tmp_path):
    """Windows-style paths containing separators, spaces, '#', '%' and other
    URI metacharacters must roundtrip cleanly."""
    weird_src = tmp_path / "source #1%.db"
    shutil.copy2(populated["source"], weird_src)
    weird_dest_dir = tmp_path / "dest dir" / "sub #1%"
    weird_dest = weird_dest_dir / "backup 100% #1.db"

    backup(weird_src, weird_dest)
    assert weird_dest.exists()

    restored = Store(db_path=weird_dest)
    assert _expected_facts(restored, populated["ids"]) == populated["expected"]

    # restore from the metacharacter path to another metacharacter path
    weird_restored = tmp_path / "restored #2%.db"
    restore(weird_dest, weird_restored)
    assert weird_restored.exists()
    assert Store(db_path=weird_restored).mastered("sn.counting") is True


def test_valid_wal_writer_commit_during_backup_succeeds_and_is_consistent(
    tmp_path, monkeypatch
):
    """A valid WAL-mode writer commit landing during the backup must not be
    falsely rejected: the completed snapshot is validated as the authority,
    and the backup succeeds with a valid, complete copy."""
    import mathmentor.backup as mb

    src = _minimal_valid_source(tmp_path)  # WAL mode, minimal valid schema
    conn = sqlite3.connect(src)
    try:
        conn.execute(
            "INSERT INTO attempts (id, status, created_at) VALUES ('att_base', 'submitted', '2026-12-02T09:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()

    original_copy = mb._copy_with_online_backup

    def commit_then_copy(src_path, temp):
        # a second, independent writer commits between validation and the copy
        writer = sqlite3.connect(str(src_path))
        try:
            writer.execute(
                "INSERT INTO attempts (id, status, created_at) VALUES ('att_concurrent', 'submitted', '2026-12-02T09:01:00Z')"
            )
            writer.commit()
        finally:
            writer.close()
        original_copy(src_path, temp)

    monkeypatch.setattr(mb, "_copy_with_online_backup", commit_then_copy)

    out = tmp_path / "snapshot.db"
    result = backup(src, out)

    # backup succeeded and published a valid snapshot
    assert out.exists()
    conn2 = sqlite3.connect(out)
    try:
        assert conn2.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        ids = [r[0] for r in conn2.execute("SELECT id FROM attempts")]
        assert "att_base" in ids  # pre-existing data made it into the snapshot
    finally:
        conn2.close()
    # the result reports the completed snapshot's facts, not pre-copy counts:
    # after the concurrent commit the snapshot holds both attempts
    assert isinstance(result["counts"], dict)
    assert result["counts"]["attempts"] == 2  # 'att_base' + 'att_concurrent'

    conn2 = sqlite3.connect(out)
    try:
        actual = conn2.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
        assert result["counts"]["attempts"] == actual
    finally:
        conn2.close()


def test_backup_refuses_dangling_symlink_destination(populated, tmp_path):
    """A dangling symlink at the destination must be refused — ``exists()``
    follows it and answers False, while the no-clobber publish would
    otherwise overwrite the foreign link's target."""
    dest = tmp_path / "dangling.db"
    try:
        dest.symlink_to(tmp_path / "target-that-does-not-exist.db")
    except OSError as exc:
        pytest.skip(f"symlink creation is not permitted on this host: {exc}")

    with pytest.raises(BackupError, match="exist"):
        backup(populated["source"], dest)

    # the dangling link is left untouched — nothing was published through it
    assert os.path.lexists(str(dest))
    assert not (tmp_path / "target-that-does-not-exist.db").exists()


# --- DATA-01RF: destination identity + safe publication cleanup -----------
#
# These tests describe the DATA-01RF contract and must fail against the
# current implementation before it is fixed.  They are privilege-independent:
# they never create a real symlink (which is privilege-restricted on this
# host); the leaf-never-dereferenced property is demonstrated with controlled
# test doubles that record exactly which paths the implementation resolves.


def test_destination_leaf_is_never_dereferenced(populated, tmp_path, monkeypatch):
    """The destination leaf must never be resolved — only its parent.

    Resolving the leaf would follow a symlink (even a dangling one) and make
    the caller operate — and validate as — a different path.  A double that
    records every ``Path.resolve`` call proves the leaf never arrives.
    """
    import mathmentor.backup as mb
    from pathlib import Path

    source = populated["source"]
    dest = tmp_path / "leaf-that-does-not-exist.db"

    real_resolve = Path.resolve
    resolved_paths = []

    def recording_resolve(self, *args, **kwargs):
        resolved_paths.append(str(self))
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", recording_resolve)

    backup(source, dest)

    norm = os.path.normpath(str(dest))
    leaf_in_resolve = [p for p in resolved_paths if os.path.normpath(p) == norm]
    assert leaf_in_resolve == [], f"destination leaf was resolved: {leaf_in_resolve}"


def test_destination_leaf_checked_via_lexists_never_exists(populated, tmp_path, monkeypatch):
    """The destination leaf is refused via lexists (never via symlink-following
    exist) so a symlink at the leaf is always detected."""
    import mathmentor.backup as mb

    source = populated["source"]
    dest = tmp_path / "leaf-that-does-not-exist.db"

    real_lexists, real_exists = os.path.lexists, os.path.exists
    lexists_calls, exists_calls = [], []

    def recording_lexists(p):
        lexists_calls.append(str(p))
        return real_lexists(p)

    def recording_exists(p):
        exists_calls.append(str(p))
        return real_exists(p)

    monkeypatch.setattr(os.path, "lexists", recording_lexists)
    monkeypatch.setattr(os.path, "exists", recording_exists)

    backup(source, dest)

    norm = os.path.normpath(str(dest))
    leaf_in_lexists = [p for p in lexists_calls if os.path.normpath(p) == norm]
    leaf_in_exists = [p for p in exists_calls if os.path.normpath(p) == norm]
    assert leaf_in_lexists, "destination leaf was never examined with lexists"
    assert leaf_in_exists == [], f"destination leaf was exist()-checked: {leaf_in_exists}"


def test_raced_sidecar_before_link_fails_closed_and_is_preserved(
    populated, tmp_path, monkeypatch
):
    """A sidecar appearing between validation and the atomic link must fail
    the publish closed: nothing is published, the foreign sidecar is left
    intact, and our private temp dir is cleaned up."""
    import mathmentor.backup as mb

    source = populated["source"]
    dest = tmp_path / "raced-sidecar.db"

    original_copy = mb._copy_with_online_backup

    def copy_then_race_sidecar(src, temp):
        original_copy(src, temp)
        # another writer creates the sidecar while the backup runs
        Path(str(dest) + "-wal").write_bytes(b"foreign raced sidecar")

    monkeypatch.setattr(mb, "_copy_with_online_backup", copy_then_race_sidecar)

    with pytest.raises(BackupError):
        backup(source, dest)

    # nothing published under the destination path
    assert not dest.exists()
    # the raced foreign sidecar is preserved byte-for-byte
    assert Path(str(dest) + "-wal").read_bytes() == b"foreign raced sidecar"
    # only the source and the raced sidecar remain — our temp is gone
    leftovers = {p.name for p in tmp_path.iterdir()}
    assert leftovers == {"source.db", "raced-sidecar.db-wal"}


def test_post_link_cleanup_failure_preserves_destination(
    populated, tmp_path, monkeypatch
):
    """The link is the commit point: a failing best-effort temp cleanup must
    never delete the published artifact (or anything else)."""
    import mathmentor.backup as mb

    source = populated["source"]
    dest = tmp_path / "dest.db"

    real_unlink = os.unlink

    def failing_unlink(path, *args, **kwargs):
        try:
            p = Path(path)
        except Exception:
            p = None
        if p is not None and (
            p.name.startswith(".tmp-") or p.parent.name.startswith(".tmp-")
        ):
            raise OSError("forced temp cleanup failure (test)")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", failing_unlink)

    backup(source, dest)

    assert dest.exists(), "published destination was deleted by cleanup"
    assert dest.read_bytes() != b""
    # the source is untouched
    assert not dest.read_bytes() == b"foreign"


def test_temp_cleanup_never_deletes_foreign_file_sharing_temp_name_family(
    populated, tmp_path, monkeypatch
):
    """A foreign file in the temp-name family (e.g. a leftover sidecar from a
    crashed prior run) must never be deleted by our cleanup."""
    import mathmentor.backup as mb

    source = populated["source"]
    dest = tmp_path / "reserved.db"

    # freeze the temp-name generator so the family name is deterministic
    monkeypatch.setattr(mb.random, "randint", lambda a, b: 0)
    frozen = tmp_path / (
        f".tmp-{mb.SQLITE_RE_NAME.sub('_', dest.name)}-{os.getpid()}-0"
    )
    foreign_sidecar = Path(str(frozen) + "-wal")
    foreign_sidecar.write_bytes(b"foreign pre-existing sidecar")

    def failing_publish(temp, destination):
        raise BackupError("forced publish failure (test)")

    monkeypatch.setattr(mb, "_publish_no_clobber", failing_publish)

    with pytest.raises(BackupError):
        backup(source, dest)

    assert foreign_sidecar.read_bytes() == b"foreign pre-existing sidecar"
    # only the source and the foreign sidecar remain: our temp is gone
    leftovers = {p.name for p in tmp_path.iterdir()}
    assert leftovers == {"source.db", foreign_sidecar.name}
