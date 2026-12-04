"""Local, non-destructive backup/restore for MathMentor learner data.

Restores always write to a *new*, user-selected database path — never to an
existing file, and never to the file currently being written by the app.

Safety contract:
* the source is opened **read-only** (URI ``mode=ro``) and never modified;
* the source is validated before anything is published: it must be a
  MathMentor database — a SQLite file with the required tables, a
  ``schema_migrations`` table with no future (unsupported) version, a passing
  ``PRAGMA integrity_check`` and a clear ``PRAGMA foreign_key_check``;
* backup/restore publish the artifact atomically: a temp file is built in an
  owned private temp directory next to the destination, exclusively allocated,
  and published into place with a same-volume no-clobber hardlink (``os.link``)
  — the link is the commit point. On any failure before the link the temp
  directory is removed and the destination is left absent; an existing or
  raced destination is never overwritten. After a successful link nothing
  deletes the published artifact or anything else in the destination
  directory — remaining cleanup is best-effort and owned-temp-only;
* existing destinations (file, directory, dangling symlink, or any sidecar)
  are refused — the command never overwrites a learner's data;
* the destination's final leaf is never resolved: the parent directory is
  normalized, but the leaf is kept exactly as given and examined with
  ``lexists`` (never ``exists``/``resolve``), so a (dangling) symlink at the
  leaf is always detected and refused, never followed;
* the destination and every sidecar are re-checked immediately before the
  atomic link, so a file racing in between validation and publish is never
  overwritten.
* backups and restores are byte-level consistent snapshots taken through the
  SQLite online backup API, including committed WAL data.

Limits: local trusted backups only. They are NOT encrypted, are NOT
integrity-signed, and do NOT protect against lost/corrupt disks — keep a
local copy of important backups somewhere else. Restoring does not make the
app use the restored copy automatically; it is documented in README.md.
"""
from __future__ import annotations

import argparse
import os
import random
import re
import sqlite3
import sys
from pathlib import Path

#: SQLite file header (magic + "3" + NUL).
SQLITE_MAGIC = b"SQLite format 3\x00"

#: The newest schema version this build understands. Databases migrated by a
#: *newer* MathMentor are refused, never blindly copied.
CURRENT_SCHEMA_VERSION = 8

#: Tables required at each schema version. A database at version N must carry
#: every table added by the migrations up to and including N. A table added by
#: a *newer* migration (e.g. the v6 sessions tables) is NOT required of a v5
#: database — otherwise a migrated v5 backup would be stranded by the v6
#: tables and could never be restored.
REQUIRED_TABLES_BY_VERSION = {
    1: ("schema_migrations", "attempts"),
    2: ("schema_migrations", "attempts"),
    3: ("schema_migrations", "attempts", "checkpoints", "checkpoint_questions"),
    4: ("schema_migrations", "attempts", "checkpoints", "checkpoint_questions",
        "review_schedules"),
    5: ("schema_migrations", "attempts", "checkpoints", "checkpoint_questions",
        "review_schedules", "diagnostic_runs", "diagnostic_questions"),
    6: ("schema_migrations", "attempts", "checkpoints", "checkpoint_questions",
        "review_schedules", "diagnostic_runs", "diagnostic_questions",
        "study_sessions", "session_exit_questions"),
    # v7 adds only an index (not a table); the required table set is unchanged.
    7: ("schema_migrations", "attempts", "checkpoints", "checkpoint_questions",
        "review_schedules", "diagnostic_runs", "diagnostic_questions",
        "study_sessions", "session_exit_questions"),
    # v8 adds the learner_notes table; v7 sources above are still supported.
    8: ("schema_migrations", "attempts", "checkpoints", "checkpoint_questions",
        "review_schedules", "diagnostic_runs", "diagnostic_questions",
        "study_sessions", "session_exit_questions", "learner_notes"),
}

#: Backwards-compatible alias: the required tables for the newest version.
REQUIRED_TABLES = REQUIRED_TABLES_BY_VERSION[CURRENT_SCHEMA_VERSION]

#: Git-tracked sidecar suffixes of a database file.
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")

SQLITE_RE_NAME = re.compile(r"[^\w.\-]")


class BackupError(Exception):
    """A safe, user-facing failure. CLI prints this to stderr and exits 1."""


def _resolve(path):
    """Full resolve for a source that must exist (source-side identity)."""
    return Path(path).expanduser().resolve()


def _normalize_destination(path):
    """Normalize the destination's parent while preserving the final leaf.

    The parent directory is trusted and may be resolved (it is either an
    existing directory or an ancestor of a new one). The final leaf is kept
    exactly as given — examined with ``lexists`` and linked as-is. Resolving
    the leaf would follow a symlink (even a dangling one) and make the caller
    operate on and validate as the link's target instead of the destination,
    which is exactly what must never happen.
    """
    p = Path(path).expanduser()
    return p.parent.resolve() / p.name


def _sidecar_names(dest):
    return [Path(str(dest) + suffix) for suffix in SIDECAR_SUFFIXES]


def _temp_dir_name(dest):
    name = ".tmp-%s-%s" % (
        SQLITE_RE_NAME.sub("_", dest.name),
        f"{os.getpid()}-{random.randint(0, 1_000_000)}",
    )
    return dest.parent / name


def _remove_owned_temp(temp):
    """Best-effort removal of our owned private temp dir and everything inside.

    Only the owned private temp directory — and nothing else in the
    destination directory — is ever removed. The published artifact and any
    other path in the directory (including a pre-existing sidecar that happens
    to share the temp name family) are left untouched.
    """
    tmpdir = temp.parent
    for path in [temp, *_sidecar_names(temp)]:
        try:
            path.unlink()
        except OSError:
            pass
    try:
        tmpdir.rmdir()
    except OSError:
        pass


def _allocate_temp(dest):
    """Allocate an owned private temp directory next to the destination.

    The temp lives in a private directory created with an OS-level exclusive
    creation (``mkdir`` — a foreign path squatting the name makes the
    allocation fail rather than letting us clobber or be clobbered), so
    cleanup can never delete a pre-existing similarly named sidecar outside
    the temp directory. The temp file itself is zero-byte, exclusively
    allocated (``O_CREAT|O_EXCL``), and owned by this caller.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmpdir = None
    for _ in range(10):
        candidate = _temp_dir_name(dest)
        try:
            candidate.mkdir(exist_ok=False)
        except FileExistsError:
            continue
        except OSError as exc:
            raise BackupError(f"cannot create temp directory in {dest.parent}: {exc}") from exc
        tmpdir = candidate
        break
    if tmpdir is None:
        raise BackupError(f"could not allocate a unique temp directory in {dest.parent}")
    temp = tmpdir / dest.name
    try:
        fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except OSError as exc:
        _remove_owned_temp(temp)
        raise BackupError(f"cannot create temp file in {tmpdir}: {exc}") from exc
    try:
        os.close(fd)
    except OSError as exc:
        _remove_owned_temp(temp)
        raise BackupError(f"cannot create temp file in {tmpdir}: {exc}") from exc
    return temp


def _publish_no_clobber(temp, destination):
    """Publish ``temp`` as ``destination`` without ever overwriting anything.

    Same-volume hardlink (``os.link``) — atomic on POSIX and Windows NTFS,
    and it fails closed if unsupported (never falls back to overwrite
    semantics). The destination and every sidecar are re-checked immediately
    before the link, so a file racing into place between validation and
    publish is never overwritten — the link never runs and the foreign file
    is left untouched.

    The link is the commit point: it is never re-rolled-back. After a
    successful link, cleanup is best-effort and owned-temp-only — it never
    deletes the published artifact or anything else in the directory, and a
    cleanup failure leaves the published artifact in place.
    """
    _check_sidecars(destination)
    try:
        os.link(temp, destination)
    except FileExistsError as exc:
        raise BackupError(f"destination appeared or already exists: {destination}") from exc
    except OSError as exc:
        raise BackupError(f"no-clobber publish unsupported or failed for {destination}: {exc}") from exc
    _remove_owned_temp(temp)  # best-effort; the published artifact is untouched
    return destination


def _check_sidecars(dest, what="destination"):
    """Refuse if the destination or any of its sidecars already exists.

    ``lexists`` (not ``exists``) so a dangling symlink at the destination or
    any sidecar is refused instead of being silently overwritten.
    """
    for path in [dest, *_sidecar_names(dest)]:
        if os.path.lexists(str(path)):
            raise BackupError(f"{what} already exists (or its sidecar does): {path}")


def validate_source(source):
    """Validate that ``source`` is a supported MathMentor SQLite database.

    Read-only. Raises ``BackupError`` (never silently passes).

    Returns a dict of supported-identity facts (version, tables, row counts).
    """
    source = _resolve(source)
    if not source.exists():
        raise BackupError(f"source does not exist: {source}")
    if not source.is_file():
        raise BackupError(f"source is not a file: {source}")
    # read-only: never create/modify — including on a missing WAL.
    try:
        with open(source, "rb") as handle:
            header = handle.read(len(SQLITE_MAGIC))
    except OSError as exc:
        raise BackupError(f"cannot read source: {source} ({exc})") from exc
    if header != SQLITE_MAGIC:
        raise BackupError(f"source is not a SQLite database: {source}")

    # as_uri() percent-encodes every URI metacharacter in a Windows path
    # (spaces, '#', '%', ...) so the URI is always well-formed.
    uri = f"{source.as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise BackupError(f"cannot open source database: {source} ({exc})") from exc
    try:
        # schema identities
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        except sqlite3.Error as exc:
            raise BackupError(f"source is not a valid SQLite database: {source} ({exc})") from exc
        # schema version(s)
        try:
            versions = [
                int(row[0])
                for row in conn.execute("SELECT version FROM schema_migrations")
            ]
        except sqlite3.Error as exc:
            raise BackupError(f"source schema_migrations table is unreadable: {source} ({exc})") from exc
        if not versions:
            raise BackupError(f"source has no schema_migrations rows: {source}")
        max_version = max(versions)
        future = [v for v in versions if v > CURRENT_SCHEMA_VERSION]
        if future:
            raise BackupError(
                f"source has an unsupported newer schema (version {max(future)}; this build "
                f"supports up to {CURRENT_SCHEMA_VERSION}): {source}"
            )
        required = REQUIRED_TABLES_BY_VERSION.get(max_version)
        if required is None:
            raise BackupError(
                f"source has an unsupported schema version ({max_version}; this build "
                f"supports up to {CURRENT_SCHEMA_VERSION}): {source}"
            )
        missing = [t for t in required if t not in tables]
        if missing:
            raise BackupError(
                f"source is not a supported MathMentor database "
                f"(missing table(s): {', '.join(missing)}): {source}"
            )
        # integrity + foreign keys — fail closed on any violation
        integrity = [
            row[0]
            for row in conn.execute("PRAGMA integrity_check")
        ]
        if integrity != ["ok"]:
            raise BackupError(
                f"source failed PRAGMA integrity_check: {integrity}"
            )
        fk_violations = [
            row
            for row in conn.execute("PRAGMA foreign_key_check")
        ]
        if fk_violations:
            raise BackupError(
                f"source has {len(fk_violations)} foreign-key violation(s): {fk_violations[:3]}"
            )
        # table identities: row counts (also proves the tables are readable)
        counts = {}
        for table in required:
            counts[table] = int(
                conn.execute(f"SELECT COUNT(*) FROM \"{table}\"").fetchone()[0]
            )
        return {
            "source": str(source),
            "version": max_version,
            "tables": sorted(tables),
            "counts": counts,
        }
    finally:
        conn.close()


def _copy_with_online_backup(source, temp):
    # as_uri() percent-encodes every URI metacharacter in a Windows path
    uri = f"{source.as_uri()}?mode=ro"
    try:
        src = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise BackupError(f"cannot open source database: {source} ({exc})") from exc
    dst = None
    try:
        dst = sqlite3.connect(str(temp))
        src.backup(dst)
        dst.close()
        dst = None  # closed cleanly
    finally:
        if dst is not None:
            try:
                dst.close()
            except Exception:
                pass
        src.close()


def _validate_snapshot(temp):
    """Validate the completed snapshot copy.

    The completed copy is validated as the authority for the result — never
    compared against counts sampled before the copy started (a concurrent
    commit would make that comparison falsely reject a valid snapshot).
    """
    return validate_source(temp)


def _publish_snapshot(source, destination, what):
    """Shared fail-closed publish flow for ``backup`` and ``restore``.

    The source is validated before any temp file is created. The temp file is
    exclusively allocated in an owned private temp directory next to the
    destination; the completed snapshot is validated as the authority (never
    compared against stale pre-copy counts); and publication is a same-volume
    no-clobber hardlink — an existing or raced destination is never
    overwritten and nothing is published on failure. Only the owned private
    temp directory and its contents are ever removed; after a successful
    link the published artifact is never deleted.
    """
    source = _resolve(source)
    destination = _normalize_destination(destination)
    if destination == source:
        raise BackupError(f"destination must not be the source (alias): {destination}")
    _check_sidecars(destination)
    validate_source(source)

    temp = _allocate_temp(destination)
    try:
        _copy_with_online_backup(source, temp)
        snapshot_facts = _validate_snapshot(temp)
        _publish_no_clobber(temp, destination)
    except BackupError:
        _remove_owned_temp(temp)
        raise
    except (sqlite3.Error, OSError) as exc:
        _remove_owned_temp(temp)
        raise BackupError(f"{what} failed: {exc}") from exc
    return {
        "source": str(source),
        "destination": str(destination),
        "version": snapshot_facts["version"],
        "counts": snapshot_facts["counts"],
    }


def backup(source, destination):
    """Take a consistent snapshot of ``source`` into ``destination``.

    Refuses to overwrite ``destination`` or anything at its sidecars, and
    refuses if the destination is the source. On any failure nothing is
    published (no partial artifact) and the source is untouched.
    """
    return _publish_snapshot(source, destination, "backup")


def restore(source, destination):
    """Restore a MathMentor backup file to ``destination`` — a NEW database.

    Uses the same fail-closed validation as ``backup`` so a corrupt or
    unsupported backup can never be published underneath a valid-looking name.
    """
    return _publish_snapshot(source, destination, "restore")


# --- command line ───────────────────────────────────────────────────────────

def _build_arg_parser():
    parser = argparse.ArgumentParser(
        prog="python -m mathmentor.backup",
        description="Local, non-destructive backup/restore of MathMentor SQLite data.",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for name, help_text in (
        ("backup", "Take a consistent snapshot of a MathMentor database"),
        ("restore", "Restore a MathMentor backup into a NEW database"),
    ):
        sub_parser = sub.add_parser(name, help=help_text, description=help_text)
        sub_parser.add_argument(
            "--source",
            required=True,
            metavar="PATH",
            help="Path to the MathMentor database (backup) or backup file (restore)",
        )
        sub_parser.add_argument(
            "--destination",
            required=True,
            metavar="PATH",
            help="Path for the new database/backup — must not exist",
        )
    return parser


def main(argv=None):
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            result = backup(args.source, args.destination)
        elif args.command == "restore":
            result = restore(args.source, args.destination)
        else:  # argparse prevents reaching this
            parser.error(f"unknown command: {args.command}")
    except BackupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    counts = ", ".join(
        f"{table}={result['counts'].get(table, 0)}"
        for table in REQUIRED_TABLES_BY_VERSION[result["version"]]
    )
    print(f"{args.command}: {result['destination']}")
    print(f"  source: {result['source']} (schema v{result['version']})")
    print(f"  {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
