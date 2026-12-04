# Notebook

Notebook is a small, local place to keep the steps and ideas you want to
revisit. It saves what you type — a title and a plain-text note — in the same
local SQLite database as the rest of MathMentor.

## Open it

1. Open the **Today** view (the home page).
2. Near the bottom of Today, choose **Notebook** (next to
   **Scholarship deadlines**).
3. **← Back to Today** returns to the Today view.

The page lists your saved notes (or says "No notes saved yet." when it is
empty) and carries the **New note** form. Open a row to read the note; its
detail also offers **Edit note**.

## Create a note

1. Enter a **Title** (required). One line.
2. Enter the **Note** (required) — plain text. Line breaks are kept.
3. Choose **Save note**.

A visible "Note saved." confirmation appears, the new row joins the list
immediately, and the form clears. The stored title is what the list shows;
the app keeps the text exactly as typed (line endings normalised to LF),
never interprets it as HTML, and never parses it as markdown.

Very long input is refused by the backend rather than truncated: the title
is limited to 120 characters after trimming, and the note text to 16,000
characters. If a save fails, your entries stay in the form so you can
correct and retry — including a repeated save of the same unchanged draft,
which cannot create a duplicate row.

## Read a note

Each saved note appears as a row with its title.

1. Choose a row (or focus its button and press **Enter** or **Space**).
2. The row expands and shows the stored note text, with line breaks
   preserved and all characters shown literally.
3. Choose the same row again to close it.

Only one note's details are shown at a time. Notes load 20 summaries at a
time; when more exist, **Load more** fetches the next page.

## Edit a note

A saved note can be changed from its detail without leaving Notebook.

1. Open the note's detail (see **Read a note**).
2. Choose **Edit note**. The editor opens below the note with the stored
   Title and Note already filled in; focus moves to Title.
3. Change the **Title** and/or **Note**, then choose **Save changes**.

Only one editor is open at a time, and while it is open the note rows cannot
be opened or closed — finish with **Save changes** or **Cancel** first. The
save is checked against the revision the editor was opened at. If the note
changed elsewhere first, the save is refused as stale: "This note changed
elsewhere. Your draft is still here." Nothing is overwritten and your text
stays in the fields. That draft lives only in the open editor, so copy it
before choosing **Cancel** if you want to keep it.

**Cancel** explicitly discards the draft (including a draft left after a
conflict), closes the editor, and re-reads the note; the detail shows the
latest stored revision when it reloads. **Save changes** and **Cancel** are
both disabled while a save is in flight. On success the editor closes and
the row title and detail update to the stored record: a changed note's
revision advances by exactly one, while re-saving identical text at the
same revision is a no-op. The same title and note limits as **Create a
note** apply.

## Keyboard

Everything the Notebook offers works from the keyboard: **Tab** moves
between the back link, the note rows, **Edit note**, the **New note**
fields, **Save note**, and **Load more**; inside the editor it reaches
Title, Note, **Save changes** and **Cancel**. **Enter** (or **Space** on a
button) activates the focused control. **Edit note** moves focus to Title,
and closing the editor returns focus to **Edit note**. Expanded rows expose
their state to assistive technology (`aria-expanded`, and a labelled detail
region).

## Persistence

- **Reload:** saved notes live in the app's local SQLite database (by
  default `.scratch/mathmentor.db`, or the database the app was started with
  through `MATHMENTOR_DB_PATH`). Reloading the page re-reads that database
  and shows the notes again.
- **Restart:** notes are stored rows, not page memory, so they are still
  there after the app is restarted against the same database.
- **No automatic backup, no cloud, no sync.** Nothing is uploaded, and
  there is no automatic copy — not to a cloud account, not to another
  device. Treat the database file as the only live copy of your notes.

## Backup, restore and export — what covers notes

- **A full `mathmentor.backup` snapshot includes notes.** The v8 schema
  stores notes in the `learner_notes` table, and a backup is a complete,
  consistent copy of the database. A restore writes that copy to a new
  database; notes come back unchanged, including their titles, text and
  revision counter. A backup taken from an older schema (before v8) never
  contained notes, so restoring it restores only what it held. The restore
  commands and safety rules are in the main README's **Backups / restore**
  section.
- **The JSON learner export (`mathmentor.export`) does not include notes.**
  The exported document has no notes section: no note title, text, id or
  revision appears anywhere in it. Do not use the learner export to
  preserve or move notes — see `docs/LEARNER-EXPORT.md`.
- **Restoring does not switch the running app automatically.** To use a
  restored copy, start the app against it (set `MATHMENTOR_DB_PATH` to the
  restored database) — the README covers the verified route.

## What the Notebook does not do

- **No search.** There is no search box and no way to filter the list.
- **No delete.** A saved note cannot be removed from the app. There is no
  delete control and no delete endpoint.
- **No automatic recovery.** There is no undo, no trash, no version
  history and no retention window. If you lose the database, your notes
  are only recoverable from a backup you took yourself.

## Verification status

The scope below is what has actually been run; nothing broader is claimed.

- **Current full backend regression (edit increment): 1503 passed, 2 host
  skips, 1 warning in 94.24s.** Exit code 0. The two skips are host
  limitations, not notebook failures: the Windows symlink-privilege skip in
  `tests/test_backup.py` and the missing Europe/London tzdata skip in
  `tests/test_timed_mock.py`. The warning is the Starlette
  `TestClient`/httpx deprecation notice, not a notebook failure. Evidence:
  `.scratch/notes08h-regression-20261204T073323Z-15920/run.log`.
- **Focused revision-aware edit cases: 9 passed, 1 warning in 2.18s.** The
  nine tests in `tests/test_note_routes_update.py` covered a changed save
  persisted with the revision incremented by one and `no-store`, an
  identical-payload no-op, a stale revision refused with 409 and no
  overwrite, a boolean revision refused with 422, an absent id returning
  404, an extra JSON member refused with 422, an oversized streamed body
  refused with 413, a wrong content type refused with 415 before the
  database is opened, malformed JSON and an invalid UUID refused with 422,
  and a changed payload at the maximum revision refused while the same
  payload remained a no-op. Evidence:
  `.scratch/notes08h-regression-20261204T073323Z-15920/update-cases.log`.
- **Current edit/conflict UI result: the isolated Edge two-tab conflict test
  passed on its first run, `1 passed (15.8s)`, at a 390x844 viewport.** Two
  tabs opened the same note at rev 1. The first tab saved and won at rev 2; the
  second tab's save was visibly refused while its draft stayed present and
  untouched, and a real same-origin GET returned the winner's body at rev 2.
  No raw backend error appeared, and the document scroll width stayed within
  392px at the 390px viewport. Evidence:
  `.scratch/notebook-edit-conflict-edge/.last-run.json` (`"status":
  "passed"`, no failed tests) and the full-page winner and conflict
  screenshots in
  `.scratch/notebook-edit-conflict-edge/e2e-notebook-edit-conflict-e47a9-efused-with-draft-preserved/`.
  This is one isolated Edge pass at a 390px viewport, not a physical-device
  test.
- **One isolated Microsoft Edge test passed at a 390x844 viewport (13.6s);
  this is the create/read baseline.** It covered the notebook save-and-read
  journey: keyboard entry from Today, a real save through the form, keyboard
  open of the row, the literal two-line body (including HTML-looking text)
  shown verbatim, a page reload that kept the note, no horizontal overflow
  (document scroll width = 390px) and no uncaught page error. Evidence:
  `.scratch/notebook-journey-edge-ready/` (`.last-run.json` reports
  `"status": "passed"` with no failed tests, plus the rendered DOM evidence
  and full-page screenshot).
- **The hardened create/read pass was not a clean first run.** Earlier
  attempts failed first on a selector strict-mode violation
  (`getByLabel('Note')` resolved to the two labelled regions as well as the
  textarea), then on a detail-readiness race: the detail region became
  visible while its asynchronous fetch was still in flight, so the body
  assertion could read it before the body rendered. The spec now targets the
  textbox by role and polls the rendered pre-wrap body before asserting. The
  final hardened run is green. No physical-device test and no other browser
  were exercised — this was one isolated Edge pass at a 390px viewport, not
  a device test.
- **Baseline for the create/read increment: full Python suite 1494 passed,
  2 skipped, 1 warning in 88.02s.** The current count above includes this
  baseline and the nine focused edit cases. The two skips are host
  limitations, not notebook failures: the Windows symlink-privilege skip in
  `tests/test_backup.py` and the missing Europe/London tzdata skip in
  `tests/test_timed_mock.py`. The warning is the Starlette
  `TestClient`/httpx deprecation notice, not a notebook failure. Evidence:
  `.scratch/notes-full-20261204T065528Z/log.txt`.
- **Migration, backup and export regression: 58 passed, 1 skipped.** This
  covered the v8 `learner_notes` migration, the backup/restore round trip
  and the v8 export omission; the single skip is the pre-existing Windows
  symlink-privilege skip in `tests/test_backup.py`, not a notebook failure.
- **Notebook API mount: 141 passed** across the notebook route, read,
  create, migration and app-mount tests (listing, validation and
  restart/isolation); this count does not include the separate note-store
  suite.
- **Legacy export regression: 21 passed** in `tests/test_export.py` after
  the v8 change — the document format is unchanged and no note content
  leaks into the export.

These are recorded results from the implementation work. No physical-device,
cloud-sync or LAN use is verified or documented, and the create/read Edge
journey makes no clean-first-run claim.
