# Scholarship deadlines

Scholarship deadlines is a small local tracker for dates you already have. It
stores what you type. It does not decide whether you qualify.

## Open it

1. Open the **Today** view (the home page).
2. Below the **Continue learning** card, choose **Scholarship deadlines**.
3. **← Back to Today** returns to the Today view.

The page lists saved deadlines and carries the **Add a deadline** form.

## Add a deadline

1. Enter the **Award name** (required).
2. Choose **Deadline precision**:
   - **Not supplied** — no date or time is known; only the name is saved.
   - **Date only** — a calendar date, for example `2027-01-21`.
   - **Exact time** — a full ISO instant with its own UTC offset, for example
     `2026-06-01T13:30:00+05:30`.
3. For **Date only** or **Exact time**, enter a **Source reference** and a
   **Source version** (both required). These record where the deadline came
   from and which version of that source you read.
4. Choose **Save deadline**. A visible "Deadline saved." confirmation appears,
   the new row is shown immediately, and the form clears.

For **Date only**, the native date field saves the plain calendar date as
chosen. For **Exact time**, type the full ISO instant exactly as supplied,
including seconds and the offset. The app never adds, guesses or changes a
time zone, and never converts the instant to UTC or local time. `Z` is not
accepted in this field; use a numeric offset such as `+05:30`.

If a save fails, your entries stay in the form so you can correct and retry.

## What a row shows

- The award name.
- The precision tag: **Not supplied**, **Date only** or **Exact time**.
- The stored ISO value verbatim, or **Not supplied** when there is no value.
- **Source supplied**: `reference · version`, or **None supplied** for a
  **Not supplied** entry.

## What it does not do

- **It is not an eligibility verdict.** A saved deadline does not assess,
  approve, rank or predict eligibility for an award or case. Check the
  provider's current rules yourself.
- **No external award lookup.** The app does not contact a provider, search
  the web or fetch a deadline; every value is what you entered.
- **No automatic reminders.** No calendar entry, email, notification or alarm
  is created. Re-checking the date is up to you.
- **No edit or delete.** Saved entries are display-only; this build has no
  edit or delete controls or endpoints.

## Persistence, backup and export

- **Reload:** saved deadlines live in the same local SQLite database the rest
  of MathMentor uses (by default `.scratch/mathmentor.db`, or the database the
  app was started with). Reloading the Scholarship deadlines page re-reads
  that database and shows the saved rows again.
- **Backup and restore:** a full `mathmentor.backup` snapshot includes the
  scholarship deadline tables. Verified by `tests/test_scholarship_backup.py`:
  an exact-time record with its `+05:30` offset and source reference survives
  backup and restore unchanged, and the source database remains readable.
- **Learner export:** the `mathmentor.export` JSON document does **not**
  include scholarship deadlines. Its sections are attempts, checkpoints,
  diagnostic runs, review schedules, study sessions and mastery only; there
  is no scholarship section. Do not rely on the learner export to preserve or
  move deadline records.

## Verification status

- **Edge 390px date-only save/reload: 1 pass.** The isolated Edge test opened
  Today → Scholarship deadlines at 390px, saved a **Date only** record
  (`2027-01-21`) with its source reference and version, saw the
  "Deadline saved." confirmation and exactly one row, reloaded and saw the
  same row verbatim, and the page passed its 390px no-overflow check
  (document scroll width ≤ 392px).
- **Edge 390px exact-time reload: 1 pass (12.2 s).** A subsequent isolated
  Edge test used keyboard navigation from Today to Scholarship deadlines,
  seeded the exact-time record through the real local API (not the exact-time
  form submission), reloaded, and saw `2027-03-14T09:30:00+05:30` verbatim.
  The viewport and document scroll width were both 390px.
- **Python integrated rerun: 1098 passed, 2 skipped, 1 warning.** A prior
  integrated run had a transient paging failure; the passing rerun reported
  here did not reproduce it. This is a rerun result, not a clean-first-run
  claim.
- **Not claimed here:** physical LAN use was not tested; and no criteria UI is
  verified or documented in this guide.
