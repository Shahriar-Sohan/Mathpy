# Timed Practice (EXAM06/07, EXAM08-R1/R2)

A beginner-facing, resumable **timed mock** for `sn.counting`. It is a local,
single-learner, loopback-only feature: real HTTP, real SQLite, real timed
sitting — but it is not an official paper and it never grants mastery.

## What the learner sees

The Today view carries a secondary **Timed practice →** link under Continue
Learning. It opens `/exams` (dark-themed, keyboard-first):

1. **Landing** — the single trusted paper ("Counting starter: local practice"):
   3 questions, 1 mark each, a 300-second (five-minute) local practice
   budget, the official-paper and partial-syllabus disclosure, and the past
   results list (honestly empty on first run).
2. **Start** — mints one server-side sitting. The page shows a fenced timer
   (trusted server clock, never the device clock) and three numbered
   questions. Each question has a Save button; saved drafts are held on the
   server. A non-numeric answer is saved and graded as **unverified**, never
   mis-graded as correct.
3. **Reload / resume** — reloading the page restores the sitting and typed
   drafts from the server (a second sitting is never started). Past results
   stay visible below.
4. **Finish** — "Finish exam" opens a confirmation dialog (saved vs blank
   questions, unsaved edits, cancel/Esc locked while a pending save is in
   flight). "Save & finish" waits up to five seconds for saves already in
   flight and for each unsaved answer it sends itself, then finishes. If a
   save is still unconfirmed after five seconds, the dialog unlocks, keeps
   the typed text and says the save is still pending; nothing is cancelled
   or retried blindly, and no finish is sent while a save is unconfirmed.
5. **Result** — exact server marks: `0/3` style awarded vs available, with
   questions grouped into **correct**, **incorrect**, **unanswered** and
   **unverified**. Unanswered and unverified are shown as separate blocks
   and never merged. "Mark not counted" is explicit for unverified items.
6. **History** — Back to timed practice shows past results (marks, reason,
   timing, unverified count). "Load older" is honestly absent with a single
   result. Back to Today returns to the Today view.

## Partial original paper — and what it is not

- The only paper is an **original local practice** paper authored for this
  feature: three counting tasks (count-on, count-back, two-groups). No
  prompt, topic label or answer key is copied from any outside source.
- It covers `sn.counting` only — **partial-syllabus practice, not a
  full-syllabus paper, and not a measure of whole-course readiness**.
- It is **not an official paper** and the five-minute budget is a **local
  practice budget, not an official time allowance**.
- Full-credit rule only: 1 mark per question, zero penalty, so a wrong
  answer scores zero and an unverified answer scores zero too.

## Page reload vs server restart

- **Page reload**: the active sitting lives in the backend's in-process
  state, so reloading the page simply restores the sitting — drafts and the
  timer come back. Finishing mints an immutable receipt that is archived to
  the SQLite journal inside the same database the app uses.
- **Server restart**: the in-process sitting is **lost** — no draft is
  resurrected and no active sitting survives a restart. Only **finished**
  submissions (archived to the namespaced `mathmentor_mock_archive_*` tables)
  persist, and those remain visible in history. Never rely on timed practice
  to carry a sitting across a server restart.

## Marks vs mastery

Marks are exact server results — awarded, available and unverified marks are
server-computed strings/rationals. **Unverified marks are not counted.**
Nothing in this feature grants mastery, unlocks skills, or feeds the
checkpoint/review path. The result page says so explicitly.

## Present limits

- **Only the manual Finish save wait is bounded.** Confirming "Save &
  finish" waits at most five seconds for saves already in flight and for
  each unsaved answer it sends. When the bound elapses the dialog unlocks,
  the typed text stays put and the dialog says the save is still pending —
  the request is left tracked, not cancelled or retried blind, and no finish
  is sent while it is unconfirmed. A standalone **Save answer**, the
  `POST /finish` request itself (manual, retry or expiry), and active/status
  reads still have no client-side timeout and can hang indefinitely.
- **Automatic expiry asks the server; the server owns the deadline.** When
  the trusted countdown reaches zero the page requests a finish *only if*
  the server agrees the deadline has passed (`only_if_expired`). A still-open
  sitting is refused with no grading, and the page re-anchors with the
  inputs live. An offline or failed request cannot auto-submit or grade
  anything locally — the page offers Retry finish, and the server remains
  the only source of a result. Finished scores persist in SQLite, but the
  active sitting is in-memory and does not survive a server restart (see
  above).
- **Single active sitting, single learner.** Only one in-process sitting is
  allowed; a second start is refused/resumed, not queued.
- **In-memory sitting** (see restart limit above).
- **One paper** (counting only).
- Marks are not mastery.

## Verification snapshot

Isolated worktree `.scratch/exam-checkpoint` (branch `checkpoint/timed-mock`,
from HEAD `a47f8e8`). Commands and results:

- Backend (explicit unique basetemp, worktree-resolved imports):
  `pytest tests/test_exam_scoring.py tests/test_exam_submission.py tests/test_timed_mock.py tests/test_mock_archive.py tests/test_mock_catalog.py tests/test_mock_routes.py tests/test_mock_app_integration.py tests/test_mock_history_api.py tests/test_mock_history_page.py --basetemp=<unique> -q -o addopts=`
  → **266 passed, 1 skipped** (skip: Europe/London tzdata absent on this
  machine — environment-dependent, pre-existing; 1 warning: FastAPI TestClient deprecation).
- TypeScript: `node node_modules/typescript/bin/tsc --noEmit` → clean (exit 0).
- Real Edge journey on the isolated tree (built in a temp dir under the
  isolated worktree's `.scratch`, temp SQLite, free loopback ports,
  pre-installed deps via junction — the shared `main` build and DB never touched):
  `node_modules/.bin/playwright test e2e/mock-exam-journey.spec.ts --workers=1`
  → **7 passed (45.8s)** — desktop keyboard journey, mobile 390 bounds,
  skewed-clock no-early-finish, delayed-PUT/typing-preservation, double-confirm
  dedup, failure recovery, and pending-save-revert-then-finish.

### Bounded Finish wait (EXAM-NET, separate record)

- **Isolated clone, nine Edge passes.** In
  `.scratch/exam-ff-rehearsal-20261203T220333Z`, the full mock-exam spec ran
  in Microsoft Edge:
  `node node_modules/@playwright/test/cli.js test e2e/mock-exam-hung-save.red.spec.ts --workers=1`
  → **9 passed (1.1m)**, exit 0. Log:
  `.scratch/exam-ff-rehearsal-20261203T220333Z/logs/exam-net-07-20261203T223931Z.log`.
  The nine passes are the seven journey tests plus EXAM-NET-02 and
  EXAM-NET-05; they ran in the isolated clone only.
- **Landed bytes match the clone's tested bytes.** The reviewed patch is
  applied to this working tree with no other change in the two files —
  **274 insertions, 10 deletions** across `frontend/app/exams/page.tsx` and
  `frontend/e2e/mock-exam-journey.spec.ts`. The clone's spec was named
  `e2e/mock-exam-hung-save.red.spec.ts`, but its SHA-256 is identical to the
  landed journey spec. The landed files' SHA-256 values — page
  `fcc70e1e9022001f3fab09237f62287fc7e618afc9b7658b9d27cf914c272e02`
  (54,015 bytes), spec
  `78b364d4b745a2774f6e7f178c771775c1795d922370f05d32ed3e6a9b720056`
  (43,314 bytes) — match the log's recorded app-page and spec hashes. Byte
  identity only: **the nine Edge passes were not re-run on the main
  checkout.**
- **Two stalled-save cases re-run on main.** The canonical
  `e2e/mock-exam-journey.spec.ts`, filtered to `EXAM-NET-02|EXAM-NET-05`,
  ran on the local `main` working tree →
  **2 passed (33.7s)**, exit 0. Log:
  `.scratch/exam-net-11-20261203T230025Z/run.log`. This targeted re-run is
  separate from the nine-pass isolated-clone result above; only those two
  cases ran on main, not the entire suite.
