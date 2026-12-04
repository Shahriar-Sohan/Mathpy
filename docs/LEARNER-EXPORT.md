# Learner export

`mathmentor.export` builds a **human-readable, private-safe JSON document** of the
learner's progress. It is a local, read-only export — it is **not** a backup.

## Exact PowerShell invocation

Run from the repository root (Windows, `.venv` present):

```powershell
$env:PYTHONPATH = "$PWD\src"
.venv\Scripts\python.exe -m mathmentor.export `
    --source .scratch\mathmentor.db `
    --destination .scratch\learner-export.json
```

- `--source` — an existing MathMentor SQLite database. Opened **read-only**
  (`?mode=ro`); never modified, never created, never deleted; the export
  holds one consistent read transaction across every section.
- `--destination` — the path for the new JSON file. It must not exist (and
  nor may any of its sidecar files `-wal` / `-shm` / `-journal`), and must
  not be the source itself. Re-running against a destination that exists
  fails closed with `error: destination already exists ...` and exits 1.
- The CLI prints the export destination, source (and schema version), and a
  one-line summary (attempts, checkpoints, diagnostic runs, review schedules,
  study sessions, mastered skills). Exit code 0 on success, 1 on any
  validation/output failure.
- The module is deterministic apart from `generated_at_utc`, which is the
  wall-clock time the export was built — two exports of the same database
  are byte-different by design.

## JSON vs backup — what each is for

| | Learner export (`mathmentor.export`) | Backup (`mathmentor.backup`) |
| --- | --- | --- |
| Artifact | UTF-8 JSON document (human-readable) | SQLite snapshot via the online backup API |
| Purpose | A clean, private-safe view of progress for a human or a downstream report | Full byte-level, restorable copy for disaster recovery |
| Private data | Answer keys / seeds / paths never included (see below); learner activity remains personal — treat the export as a copy of the learner's homework | **Fully** included (answers, seeds, paths) |
| Intended use | Reviewing progress, sharing a narrative, rebuilding context elsewhere | Restoring into a new database after loss/corruption |
| Overwrite | Refused (atomic no-clobber publish) | Refused (atomic no-clobber publish) |

A backup is not a substitute for the export (it contains the private keys and
seeds), and the export is not a substitute for a backup (it cannot be
restored). Use both where appropriate — never the backup as a "shareable"
artifact.

## Schema range supported

The export accepts schema versions `5` through `8`. Validation is the shared
`backup.validate_source` contract: required tables, no future version,
`PRAGMA integrity_check` = `ok`, and a clean `PRAGMA foreign_key_check`. A
source below v5 is refused immediately — before any query or publish — with a
clear `unsupported source schema version` error (the exporter reads the v3
checkpoint, v4 schedule and v5 diagnostic feature tables unconditionally, so
lower schemas cannot be rendered without a different view).

- **v5** (pre timed sessions): the v6 tables (`study_sessions`,
  `session_exit_questions`) do not exist. The export reports **empty**
  `study_sessions` and zero `study_sessions_total` / `study_sessions_completed`
  — it does not fail, and it does not fabricate sessions.
- **v6, v7 and v8**: timed study sessions are included with stages, exit contract,
  and the (graded or pending) exit question.
- **v8**: the `learner_notes` table exists but is intentionally **not** exported —
  no notes section is emitted and no note title, body, id or revision appears
  anywhere in the document. The document format is unchanged (the export is not
  a substitute for the (unshared) notebook store).
- **v1 through v4** (pre-diagnostics): refused — before any query or publish.
- **Future versions** (e.g. v9+): refused with a clear error before any query
  or publish.
- Session sections are emitted in the documented order (`study_sessions` is a
  list, one entry per session, sorted by `created_at`, `id`).

## Private fields — what is NEVER in the export

The finished document is walked recursively and any key not in the documented
allowlist aborts the export (fail closed). Never included:

- `learner_notes` rows (v8+): no notes section, no note titles, bodies, ids or
  revisions — the notes table is deliberately omitted from the document;
- expected answers / answer values (practice, checkpoint, diagnostic, review,
  exit-question prompts' answers),
- generation seeds,
- `checkpoint_questions` private keys,
- pending (unsubmitted) checkpoint or unsubmitted exit questions — pending
  exit questions are reported as `{"status": "pending"}` only,
- source DB paths, resolved/absolute paths, internal alias keys,
- raw rows or unfiltered SQLite content; every section is a deliberate view.

## Privacy of learner history

The exported JSON is a **local, plaintext** artifact. It contains **no** private keys or seeds, but it is not anonymous: it contains the learner's personal, visible activity (prompts, grading outcomes, hint usage, elapsed time, mastery summary), so treat it as personal data. It is not encrypted, not
integrity-signed, and is not a backup. It contains the learner's visible
activity (prompts, grading outcomes, hint usage, elapsed time, mastery
summary). Treat the destination file like a copy of the learner's homework:
keep it in the same place as the database, outside shared/public locations,
do not check it into version control, and do not treat it as safe to share
widely — it is shared only with people who need the learner's progress
story, never as a substitute for the (private) database.

Standard hygiene:

- Never place `.scratch/` (or any other export destination) under a
  git-tracked directory. `.scratch/` is gitignored.
- Do not commit the JSON (nor the database it was built from).
- The export is read-only with respect to the source — the source is never
  modified, never created, never deleted.
