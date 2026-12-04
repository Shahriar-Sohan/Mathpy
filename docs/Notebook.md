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
empty) and carries the **New note** form.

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

## Keyboard

Everything the Notebook offers works from the keyboard: **Tab** moves
between the back link, the note rows, the form fields, **Save note**, and
**Load more**; **Enter** (or **Space** on a button) activates the focused
control. Expanded rows expose their state to assistive technology
(`aria-expanded`, and a labelled detail region).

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
- **No edit.** A saved note cannot be changed. There is no edit control,
  no edit endpoint and no editor.
- **No delete.** A saved note cannot be removed from the app. There is no
  delete control and no delete endpoint.
- **No automatic recovery.** There is no undo, no trash, no version
  history and no retention window. If you lose the database, your notes
  are only recoverable from a backup you took yourself.

## Verification status

The scope below is what has actually been run; nothing broader is claimed.

- **One isolated Microsoft Edge test passed at a 390x844 viewport (13.6s).**
  It covered the notebook save-and-read journey: keyboard entry from Today,
  a real save through the form, keyboard open of the row, the literal
  two-line body (including HTML-looking text) shown verbatim, a page reload
  that kept the note, no horizontal overflow (document scroll width = 390px)
  and no uncaught page error. Evidence:
  `.scratch/notebook-journey-edge-ready/` (`.last-run.json` reports
  `"status": "passed"` with no failed tests, plus the rendered DOM evidence
  and full-page screenshot).
- **The hardened pass was not a clean first run.** Earlier attempts failed
  first on a selector strict-mode violation (`getByLabel('Note')` resolved
  to the two labelled regions as well as the textarea), then on a
  detail-readiness race: the detail region became visible while its
  asynchronous fetch was still in flight, so the body assertion could read
  it before the body rendered. The spec now targets the textbox by role and
  polls the rendered pre-wrap body before asserting. The final hardened run
  is green. No physical-device test and no other browser were exercised —
  this was one isolated Edge pass at a 390px viewport, not a device test.
- **Full Python suite: 1494 passed, 2 skipped, 1 warning in 88.02s.** The
  two skips are host limitations, not notebook failures: the Windows
  symlink-privilege skip in `tests/test_backup.py` and the missing
  Europe/London tzdata skip in `tests/test_timed_mock.py`. The warning is
  the Starlette `TestClient`/httpx deprecation notice, not a notebook
  failure. Evidence: `.scratch/notes-full-20261204T065528Z/log.txt`.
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

These are recorded test results from the implementation work; no tests were
re-run for this guide. No clean-first-run claim is made for the Edge
journey, and no device, cloud-sync or LAN use is verified or documented.
