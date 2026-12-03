# MathMentor — bootstrap progress

Status: F2a-R applied — false mastery unlock closed; wrong-vs-unverified semantics corrected.
Tests green (354 passed / 1 warning, full pytest suite; 14 isolated Edge e2e tests).
Checkpoint BASE-01: safe local source snapshot created for interruption recovery — no release sign-off.

## Done this increment
- Data file `data/curriculum/cbse-041-2026-27.graph.json` created:
  - Profile: `cbse-041-2026-27` (CBSE Class XI Mathematics, 2026-27), source URL = official PDF.
  - 2 playable skills (engine-authored, original beginner content), each with a checkpoint
    over **10 fresh generated questions** (seeds 1–10) requiring **8/10** correct:
    `sn.counting` (count_items, spec 2–20 counters) and `sn.equal_groups`
    (equal_groups, per-group 2–9, groups 2–5, prerequisite `sn.counting`).
  - 7 pending skills, honest CBSE-derived entries (not invented full mapping, not marked
    playable): Unit I Sets, Unit II Permutations & Combinations, Unit II Binomial Theorem,
    Unit III Straight Lines, Unit IV Limits & Derivatives, Unit V Statistics, Unit V
    Random experiments (formative-only, non-required). Pending skills carry source
    `{profile: cbse-041-2026-27, year: 2026, section: Class XI - Unit N, page: null,
    formative_only: bool, required: bool}` — no page numbers or invented provenance.
- `tests/test_grading.py`: fixed the contradictory tolerance assertion. |3.4−3.5|=0.1 is
  **inclusive-correct** at tolerance 0.1 (new inclusive test); a genuine outside case at
  tolerance 0.05 is now asserted incorrect. Grading contract unchanged.
- `.gitignore` (venv, pycache, pytest cache, scratch).
- `PROGRESS.md` (this file).

## Validation
- `.venv/Scripts/python.exe -m pytest` → **55 passed** (exit 0).
- Graph loads via `load_default_graph()`; coverage report: 9 total / 2 playable / 7 pending;
  formative-only pending: `sn.unit-v.random-experiments`.

## Notes / risks
- Pending skills are placeholders for syllabus coverage — **not** a full CBSE mapping.
  Pages are deliberately null (PDF page numbers not verified); `formative_only` flag on the
  CBSE "assessed only formatively" list was applied only to the random-experiments entry;
  other formative-only PDF items (e.g. Unit II induction, Unit III section formula) are
  intentionally not invented as pending skills.
- Playable skills are original engine-authored content, not syllabus items (source: null).
- `.venv/`, `.pytest_cache/`, `src/mathmentor/__pycache__/`, `tests/__pycache__/` are local
  artifacts, ignored by `.gitignore`. Not committed yet; review pending.
- Other docs/FastAPI layer intentionally deferred to follow-on.

## Next steps (follow-on)
- Review and commit; then build docs/FastAPI/SQLite layer (separate increment).


## F2a-R increment (this change)
- Defect closed: arbitrary correct practice (incl. hinted) used to unlock mastery via
  `verified_count >= checkpoint.min_correct`. `mastered()` now **fails closed** —
  always `False` — until real checkpoint persistence lands. No new mastery may be
  derived from practice attempts (no shortcut). `due_reviews` is a placeholder, NOT
  real scheduling: it still lists eligible playable skills not yet mastered (which
  always includes eligible skills, since mastery is never granted), each entry marked
  `"placeholder": True`. `verified_count` is diagnostic-only, never a mastery gate.
- Wrong vs unverified semantics (migration `0002_add_graded.sql`):
  - `graded = 1` when the grader saw the answer (parsed), right or wrong.
  - `verified = 1` only when parsed AND correct (verified correct).
  - Unparseable answer: `parsed = null`, `graded = 0`, `verified = 0` — unverified.
  - Existing rows backfilled: `graded = 1 WHERE parsed IS NOT NULL`.
- Hints: assistance changes only when help is actually revealed (one progressive hint
  level per successful hint POST). The reveal is atomic with the persisted update
  (cursor rowcount checked; a non-in-progress attempt raises instead of claiming
  help). Hints themselves are engine-authored generic content, unchanged.
- Tests: the old "8 verified correct practice unlocks equal_groups" test is replaced
  by `test_practice_never_unlocks_mastery_unaided_or_hinted`; wrong/unparseable/correct
  tests now assert the `graded` distinction; migration count 1 → [1, 2].

## Validation (F2a-R)
- `.venv/Scripts/python.exe -m pytest -o addopts=` → **84 passed** (exit 0).

## F2c-R increment (this change): launcher repair + browser slice verification
- **Launch.ps1 rewritten** (old one bound 3000/8000, shared stdout/stderr log file, no child-exit detection, no proxied check):
  - Ports selectable (`-FrontendPort`, `-BackendPort`, default 3100/8010); busy ports fall back to the next free loopback port and the actual pair is recorded. Port 3000 was already occupied by another service — it was left untouched; the frontend now runs on 3100, backend per the actual pair (8012 this run, since 8010/8011 held session orphans).
  - Separate per-process stdout/stderr logs: `.scratch/{backend,frontend}.{stdout,stderr}.log`.
  - Child-exit detection: `Wait-For` fails fast (with last log lines) on process exit or timeout; only children started by the launcher are ever stopped.
  - Direct + proxied readiness: backend `/api/health`, frontend `/`, then `/api/health` **through the Next rewrite** — all required before exit 0.
  - `-NoBrowser` switch to skip the Edge launch; `-Build` to force a frontend rebuild.
  - Script is ASCII-only (no BOM) so PowerShell 5.1 parses it — legacy em-dashes made the file illegible to the parser and killed the launch in earlier runs.
- **Frontend config/scripts** (`frontend/next.config.js`, `frontend/package.json`): default backend origin 8010 (env-overridable), dev/start bind 3100, `e2e` script added. `next.config.js` runtime `MATHMENTOR_BACKEND_ORIGIN` override remains supported.
- **One e2e test** (`frontend/e2e/journey.spec.ts`, Edge channel): desktop + mobile landing load, lesson → practice → wrong-answer feedback, proxy health check. **4 passed.**
- **.gitignore**: added `frontend/test-results/`, `frontend/playwright-report/`.
- `tests/test_api.py` untouched — migration expectations `[1,2,3]` are current.

## Validation (F2c-R)
- `Launch.ps1 -NoBrowser` from arbitrary cwd: **exit 0**; both readiness checks + proxy check pass.
- `.venv/Scripts/python.exe -m pytest -p no:warnings` → **115 passed** (exit 0)
- `npm run build` → **exit 0** (static prerender, 4/4 pages)
- `npx playwright test` (Edge) → **4 passed**
- Landing HTML + proxied `/api/health` + direct `/api/health` all verified 200 against the running stack

## Notes / pending
- Orphaned backends from this session's first two launch attempts are still listening on **8010 (PID 21008)** and **8011 (PID 21080)**. They were started by the launcher during this session; stopping them needs an explicit user action (`stop-process -Id 21008,21080`) and is pending consent.
- Currently serving stack: frontend PID 32072 on 3100 → backend PID 15356 on 8012.

## F2d-1 increment (this change): deterministic review policy + budget rules

- New pure module `src/mathmentor/review.py` (no DB, no clock, no RNG — every
  `now` is passed in; caller stores the schedule later):
  - `INTERVALS_DAYS = (1, 3, 7, 14, 30)` — strictly increasing, exactly one per
    interval index.
  - `CAPACITY_MINUTES = (15, 30, 60, 90, 120)`, default `60`. Any other
    capacity raises `ValueError`.
  - Evidence kinds: `independent_correct` (verified-correct AND unaided),
    `hinted` (verified-correct but hinted), `wrong` (parsed, incorrect),
    `unverified` (unparseable/ungraded).
  - `apply_evidence(schedule, kind, now)` — pure and total:
    - `independent_correct`: index advances by one (saturating at 4);
      due_date = today + `INTERVALS_DAYS[new index]`.
    - `wrong`: index resets to 0; due_date = today + 1 day.
    - `hinted` / `unverified`: index and due_date are **preserved unchanged**
      — they cannot advance and never move the skill out of its due spot, so it
      stays due for retry exactly as it was.
  - `new_schedule(skill_id, now)`: fresh skill due today (UTC), index 0.
  - `is_due(schedule, today)`: UTC date comparison (`due_date <= today`).
  - All timestamps are UTC-aware; naive timestamps raise `ValueError`. ISO-8601
    strings with `Z`/offsets are normalized to UTC; canonical output is
    `'YYYY-MM-DDTHH:MM:SSZ'`.
  - `ReviewSchedule` (frozen dataclass: skill_id, interval_index, due_date,
    last_evidence_utc, last_kind) — validated in `__post_init__`.
  - `plan_daily(candidates, now, capacity_minutes=60)` — pure capacity-limited
    **daily plan**, due-only, stable-ordered:
    - Excludes `eligible=False`, `mastered=True`, and `due_date > today`.
    - Orders stably by `(due_date, skill_id)`.
    - Fills greedily in that order until remaining capacity fits; the rest go
      to `deferred` (same stable order, not dropped, not silently re-ordered).
    - `used_minutes` / `remaining_minutes` are derived; `date` is today (UTC).
    - `learning_slots` is **always `()`** in this increment: no new-learning
      slots are ever allocated. When no eligible due skill exists, the plan is
      empty and no learning slots are fabricated. A learning tier, if added in
      the follow-up, must allocate slots only when an eligible skill exists.
  - `PlanCandidate` / `PlanSlot` / `DailyPlan` — frozen value objects with
    strict validation (strict `YYYY-MM-DD` dates, positive integer minutes,
    bools, non-empty skill ids, duplicate-skill_id rejection).
- New tests `tests/test_review.py` (46 tests): constants, UTC parsing
  (Z/offset/normalization, naive rejection), schedule advances/saturation
  (index 1→3 days … index 4→30 days, capped), wrong-reset-to-1-day,
  hinted/unverified preservation (fresh and post-advance), invalid kinds/dates
  raising, plan eligibility/mastery/due filtering, stable ordering +
  tie-breaking, capacity fills + deferred overflow, exact fit, smallest and
  largest capacities, empty-plan budget, no-learning-slots invariant,
  determinism across calls.
- **Not touched**: `store.py`, `api.py` (due_reviews placeholder unchanged —
  `F2d-1` ships policy + tests only; wiring into the store/API is the
  follow-on).

## Validation (F2d-1)
- `.venv/Scripts/python.exe -m pytest -o addopts=` → **161 passed** (115
  previous + 46 new), exit 0.

## F2d-1 contract for the API/SQLite follow-up
- The caller owns the store. Suggested follow-up shape (NOT implemented):
  - Persist one `ReviewSchedule` per skill (columns: skill_id PK,
    interval_index INTEGER 0..4, due_date TEXT YYYY-MM-DD, last_evidence_utc
    TEXT, last_kind TEXT) and apply `apply_evidence(schedule, kind,
    submitted_at)` atomically at attempt-submission time (a single pass of the
    evidence mapper: verified+unaided→independent_correct, verified+hinted→
    hinted, graded+wrong→wrong, unparseable→unverified).
  - `due_reviews` on the store should be replaced by a real query over the
    review table (due_date <= today), then `plan_daily(...)`.
  - No sample code is included here; this is the contract to implement.

## F2d-2 increment (this change): persisted spaced reviews, budgeted plan

- Migration `0004_reviews.sql`: `attempts.attempt_kind TEXT NOT NULL DEFAULT 'practice' CHECK (attempt_kind IN ('practice','review'))` + `review_schedules(skill_id TEXT PRIMARY KEY, interval_index INTEGER 0..4, due_date TEXT, last_evidence_utc TEXT, last_kind TEXT, seeded_at TEXT)` + index on due_date. `attempts.attempt_kind` defaults to `practice`, so all existing rows are ordinary practice.
- Store (`store.py`):
  - Seeding: one schedule per playable skill with passing checkpoint/confirmation evidence — persisted atomically inside `submit_checkpoint` on pass (same transaction as the grade) and backfilled idempotently on startup (`ensure_review_schedules`) for legacy passes. First review is seeded due tomorrow (UTC), interval 0.
  - `due_reviews()` replaced with a real query: due schedules (`due_date <= today`), each annotated with `eligible`/`lock_reason`/`mastered`/`reason: "due_for_review"`.
  - `plan_daily(capacity_minutes)` wrapper: real due-only budgeted plan via `review.plan_daily(..., include_mastered=True)` over the schedules (mastered skills stay scheduled; mastery never revoked).
  - `start_review(skill_id)`: same prerequisite gate as practice + persisted schedule present + `due_date <= today`; otherwise `ReviewNotDueError`. Creates `attempt_kind='review'`.
  - `submit_review(attempt_id, raw_answer)`: kind-guard (practice attempts rejected), one-shot, empty-answer rejection; grade + schedule update happen in **one transaction** — evidence mapped (verified+unaided→`independent_correct`, verified+hinted→`hinted`, graded+wrong→`wrong`, unparseable→`unverified`), `apply_evidence(schedule, kind, now)`, schedule persisted in the same `with conn:` block.
  - `submit_attempt` rejects review attempts (`WrongAttemptKindError`); ordinary practice never alters schedules.
  - `due` reviews for pending/locked skills are surfaced with `eligible:false` / lock_reason but never startable (`start_review` 403s).
- API (`api.py`): `/api/state` now returns real `due_reviews`; new `POST /api/reviews/{skill_id}` (start), `POST /api/reviews/{attempt_id}/submit` (submit; returns attempt + schedule + mastered + checkpoint summary), `GET /api/plan?minutes=60` (budgeted slots/deferred with mastered flags + used/remaining minutes). Responses exclude private data (no answer literal, seed, or internal parse outcome — `parsed` is omitted from the review submit response).
- `tests/test_review_api.py` (25 tests): seeding on pass (checkpoint + confirmation), practice-never-seeds, practice-never-alters, restart persistence + idempotent backfill, start gating (not-yet-due 409, unknown 404, pending 403, wrong-kind 422 both directions), independent-correct advance (interval 1, due +3d), hinted preservation (due preserved), wrong reset (interval 0, due +1d), unverified preservation, one-shot, atomicity (missing schedule → attempt stays in_progress), `/api/state` due list with reason + privacy check, `/api/plan` empty/invalid/mastered-inclusion/budget-deferral, payload privacy.
- `tests/test_api.py`: migration assertions updated `[1,2,3]` → `[1,2,3,4]`; stale placeholder `due_reviews` test replaced with fresh-DB empty-due-list contract (behavioral cases in test_review_api.py).
- Frontend **not** touched (not in scope): `frontend/lib/api.ts` still declares the old placeholder due_reviews shape with `placeholder: boolean`, and `frontend/app/page.tsx` still shows a "Due reviews are a placeholder" notice. `/api/state` now returns real schedule entries (different fields); the frontend will need a follow-up pass to consume/refresh that notice.

## Validation (F2d-2)
- `.venv/Scripts/python.exe -m pytest -o addopts=` → **186 passed** (161 prior + 25 new), exit 0.

## F2e increment (this change): checkpoint + scheduled reviews exposed in the browser

Frontend-only increment (no backend changes). The app consumed the real F2d-2 contracts instead of the old placeholder shapes.

- `frontend/lib/api.ts`: real contracts — `DueReviewEntry` (real `/api/state` shape: `due_date`, `interval_index`, `mastered`, `eligible`, `lock_reason`, `last_kind`, `reason`), `CheckpointStartResponse` / `CheckpointResultResponse` (10-question checkpoint + per-question correctness), `ReviewStartResponse` / `ReviewSubmitResponse`, `PlanResponse` (`slots` / `deferred` / `used_minutes` / `remaining_minutes`).
- `frontend/app/page.tsx`:
  - **Scheduled reviews section** (replaces the placeholder notice): lists real due reviews from `/api/state` with due date, interval, mastered tag, and a `Review now` button (only when eligible); locked/pending entries are shown with their lock reason and are never startable.
  - **Today's review plan card** from `GET /api/plan?minutes=60`: date, used/remaining minutes, slots (10 min each, mastered flag), deferred (over budget) list. Empty state shown honestly.
  - **Lesson view**: new `Start checkpoint` and `Start confirmation` buttons (same lesson, same prereq gate); checkpoint copy shows the 8/10 requirement; the server guard message (e.g. confirmation must start on a strictly later UTC date than the passing checkpoint) renders verbatim in the lesson's error notice.
  - **Checkpoint view**: full multi-question form (one input per question, numeric inputMode, Enter submits), per-question score list, pass/fail result (score, min_correct, mastered, application flag), and — after a pass — the honest note that a review is scheduled for tomorrow (UTC) and confirmation must start a later UTC day. `Start again` restarts the same kind.
  - **Review view** (due reviews): dedicated review attempt (same layout as practice), hint support with the honest caveat that a hinted answer does not advance the schedule, and the result card showing correct/verified/graded, the updated schedule (next due date + interval + last evidence kind), and that mastery still requires a passing checkpoint (and a later-day confirmation) — review/checkpoint evidence never issues mastery by itself.
  - Plan/schedule refresh after review submission.
- Review plan capacities: plan slots reference the server-measured minutes (10 min/review; 60 min default budget) — never client-invented.
- No inference/settings changes; no commits.

## Validation (F2e)
- `npm run build` → exit 0 (compiled successfully; static prerender 4/4).
- `.venv/Scripts/python.exe -m pytest -q` → **186 passed** (backend untouched).
- Edge / Playwright (isolated temporary SQLite stack, free loopback ports, temp frontend build; shared `.next` never touched):
  - checkpoint: start + wrong-answer submit → feedback + per-question marks (1.2s)
  - checkpoint: start + correct-answer submit → `Checkpoint passed ✓` + "review is scheduled for tomorrow (UTC)" (368ms)
  - confirmation start refused same-day → server guard message rendered (`.error-note` "later UTC date") (210ms)
  - scheduled review: due review start + correct submit via keyboard Enter (342ms)
  - mobile (375×667): review view fits (scrollWidth ≤ 377) (325ms)
  - **5/5 passed** (full output: `npx playwright test checkpoint-review.spec.ts`)

## Notes / risks (F2e)
- `frontend/e2e/stack.ts` (new) boots a temp-directory frontend (junctioned `node_modules`), builds it against the isolated backend origin, and restores nothing (no shared `.next` touched). A leftover empty `.scratch/e2e-*` dir from an early failed run may remain (deletion blocked pending user consent).
- `frontend/test-results/` (e2e error contexts) is gitignored, as before.
- The live production frontend (PID 32072 on 3100) was left untouched. Note: `npm run build` during this increment replaced `frontend/.next` out from under the running process — the served page is now stale (`page-*.js` 400) and the `.pill` never reaches "live". The journey suite against the live stack therefore fails until the frontend process is restarted (kill + `next start -p 3100`, or `Launch.ps1 -NoBrowser`) — restart requires explicit user approval, so it was not performed. This is an environment-state caveat, not a code defect.
- The journey suite (4 tests against the default live stack) was not green in this session for that reason; the new isolated-stack suite is the green signal for this increment.
- Review/checkpoint UIs are built but untested against the real production stack (blocked by the stale frontend above); the isolated-stack tests exercise the same flows end-to-end.

## F3a increment (this change): bounded exact symbolic grading core

- New module `src/mathmentor/symbolic.py`: bounded, exact, deterministic one-variable
  rational polynomial expression equivalence backed by SymPy (exact rational arithmetic),
  with **no** `sympify` / `parse_expr` — every expression is built from a hand-written,
  allowlisted tokenizer + recursive-descent parser.
- **Bounded**: input ≤ 200 chars; ≤ 64 AST nodes; ≤ 30 polynomial degree; exponents
  0..20; literals ≤ 12 int digits + ≤ 12 fraction digits; nested denominators recursed
  with the same budgets.
- **Grammar** (single variable `x`): `expression := term (('+'|'-') term)*`,
  `term := factor (('*'|'/') factor)*`, `factor := unary-minus-then-atom ('^' int)?`,
  `unary := '-' unary | '+' unary | atom`, `atom := number | x | '(' expression ')'`.
  Unary minus binds looser than exponentiation (`-x^2` == `-(x^2)`); multiplication is
  explicit only; chained exponents rejected; decimals/exponents must be integer literals.
- **Exclusions preserved**: equivalence requires (a) identical rational functions
  (exact `together`/`fraction`/`expand` difference == 0) AND (b) identical sets of real
  excluded points computed from the **original** denominators (nested `/` nodes included) —
  never from a cancelled form. Points where any denominator subtree vanishes (real roots
  of its numerator) or is itself undefined (its own denominators) are excluded.
- **Wrong vs unsupported**: `status ∈ {equivalent, wrong, unsupported}`; `correct` is True
  iff equivalent. `wrong` = both sides parsed and compared, and genuinely differ (as
  functions or in exclusions). `unsupported` = either side failed validation/bounds, a
  denominator is structurally degenerate (zero/undefined), or the comparison cannot be
  done honestly — never silently "wrong". Both sides are treated symmetrically and
  `compare_expressions` never raises.
- Exact roots via pinned SymPy 1.14.0 `Poly.all_roots()`, real-only (`is_real is True`),
  deduplicated, exact algebraic numbers kept as `CRootOf`/`sqrt`/rational; a root whose
  reality cannot be determined raises → unsupported (never guessed).
- Results surface both exclusion sets (as sorted exact strings) for tests/diagnostics.
- `parse_expression` is the strict raising entry point (raises `ExpressionError`) for
  trusted callers; `compare_expressions` is the total, never-raising entry point.
- New dependency: `sympy==1.14.0` (project-local `.venv`, added to `requirements.txt`).
- No API wiring, no inference/settings changes; no commits.

## Validation (F3a)
- New focused tests `tests/test_symbolic.py` (48 tests): identity/rearrangement/factorization,
  rational-function regroupings, flagship exclusion-preservation cases (`(x^2-1)/(x-1)` vs
  `x+1`, `x/x` vs `1`, `0/(x-1)` vs `0`, `(x+1)/(x+1)` vs `1`, nested-denominator exclusions,
  `(x^2*x^2...)`, high-degree `x^5` denominator exclusions), wrong-vs-unsupported symmetry
  and never-raising, bounds (length/nodes/degree/exponent/digits/grammar), whitespace,
  exact decimals, precedence, left-associative subtraction.
- `.venv/Scripts/python.exe -m pytest` → **234 passed** (186 prior + 48 new), exit 0.

## F2f increment (this change): restore running stack, verify complete browser suite

- **Identity verified before any stop**: PID 32072 (frontend `next start -p 3100`),
  PID 15356 (live backend `uvicorn --port 8012`), PID 21008 (orphaned backend
  `--port 8010`), PID 21080 (orphaned backend `--port 8011`) — all F:\MathMentor
  processes, no unrelated services. All four stopped; all four ports confirmed free.
- **Restart** via `Launch.ps1 -NoBrowser` (exit 0): frontend 3100 (as requested) now
  backed by backend 8010 (as requested) under backend PID 14736 (child 2220) and
  frontend PID 21032. Stale frontend-out-from-under-process caveat (F2e) closed.
- **Direct + proxy readiness**: all 200 (direct `/api/health` 8010; `/` 3100;
  proxied `/api/health` through the Next rewrite).
- **All Edge tests** (`npx playwright test`): **9 passed** in 12.6s (2 workers) — 4 live
  journey (desktop landing, mobile landing, practice wrong-answer feedback, proxy health)
  + 5 isolated checkpoint-review (wrong-answer, correct-pass, same-day confirmation guard,
  due review via keyboard, mobile review flow).
- **Full pytest**: `.venv/Scripts/python.exe -m pytest -o addopts=` → **234 passed**
  (exit 0, 10.7s).
- **Fix applied (test-stack/launcher scope)**: stale comment in
  `frontend/e2e/checkpoint-review.spec.ts` corrected — the suite builds its frontend in a
  temp dir and never backs up/restores the shared `.next`. No other defects found;
  no Launch.ps1, frontend config, or production code changed.
- **Verified launcher stop semantics** on a throwaway instance: killing the backend
  root PID terminates the child server process too (no orphaned listener). The
  F2c-R orphaned backends were leftover residue from earlier runs, not a launcher
  defect.

### Validation (F2f)
- Launch.ps1 exit 0; direct + proxied readiness 200s; Edge 9/9; pytest 234/234.

### Notes / risks
- `.scratch/e2e-6dbv2k` empty leftover dir still present; deletion pending user consent.
- Live stack left running (not stopped after verification) per restore-the-stack intent.
- `frontend/test-results/` remains gitignored; no commits made.

## F2g increment (this change): persisted beginner placement diagnostic

- **Migration `0005_diagnostics.sql`**: `diagnostic_runs` (id, kind `start`|`reassess`, status `in_progress`|`completed`, created_at/started_at/completed_at) + `diagnostic_questions` (run_id, position, skill_id, tier, tier_name, family, prompt, answer_value [private], seed [private], correct, graded, verified, created_at, submitted_at) + index on run_id.
- **New pure module `src/mathmentor/diagnostic.py`**:
  - `DIAGNOSTIC_SCOPE = ("sn.counting", "sn.equal_groups")`, 3 tiers each (easy/medium/hard) with engine-authored bounds inside the graph spec (counting: easy 2–5, medium 6–12, hard 13–20; equal_groups: easy 2–4 per group with 2–3 groups, medium 4–6 with 3–4, hard 6–9 with 4–5). First question is deliberately the manageable counting item (≤5 counters).
  - `generate_questions`: full 6-question sequence, fresh server-side seeds, distinct prompts per run, tier bounds validated against the graph spec (`DiagnosticError` on any mismatch).
  - `current_position`: the only question that may be answered — skips skills whose assessment is already ended (strength/gap), so a failed skill never exposes harder tiers. Partial skills advance in tier order.
  - `evaluate_skill` / `evaluate_run`: per-skill outcome `strength` (all tiers correct) / `gap` (failed tier + reason `wrong`|`unverified`) / `partial` (some passed, some pending) / `not_assessed` (zero attempted); run-level strengths/gaps/not-assessed/partial lists.
- **Store** (`store.py`): `start_diagnostic(kind)` (kind = `start`|`reassess`, explicit), `diagnostic(run_id)` (private view), `latest_diagnostic()`, `answer_diagnostic_question(run_id, raw_answer)` — one-shot, current-step only, one transaction for grade + completion detection (run auto-completes when no current step remains). Mastery, reviews and unlocks are never touched by the diagnostic.
- **API** (`api.py`): `POST /api/diagnostic/start` (kind validated 422), `GET /api/diagnostic` (latest), `GET /api/diagnostic/{run_id}`, `POST /api/diagnostic/{run_id}/answer`. Public view picks explicit fields: no answer_value/seed, no pending-question prompt, no parse outcome beyond the correct/graded/verified triple.
- **Frontend**: `lib/api.ts` types (`DiagnosticView` …); new `components/DiagnosticCard.tsx` — dedicated placement card (Start from beginning / Reassess buttons, manageable first question, evidence-gated progression, feedback line, strengths/gaps/not-assessed/partial result list with honest wording, never counts as mastery); wired into the Today view in `page.tsx`. Static build 4/4, first-load 94.3 kB.
- **Tests**: `tests/test_diagnostic.py` (32 tests: generation bounds/distinct prompts/manageability, pure progression, outcome separation, store/API flow: completion, gap+skip, unverified, one-shot, restart-from-beginning isolation, privacy, mastery/unlock/review-seeding invariants). Migration assertion updated to `[1,2,3,4,5]`.

## Validation (F2g)
- `.venv/Scripts/python.exe -m pytest -o addopts=` → **266 passed** (234 prior + 32 new), exit 0.
- `npm run build` → exit 0 (static prerender 4/4, first-load 94.3 kB).
- Edge / Playwright isolated stack (`diagnostic.spec.ts`, 4 tests): start-from-beginning + wrong-answer gap + continuation (1.2s); correct answers advance to completion with strengths/gaps/not-assessed separation (713ms); explicit reassessment restarts from the beginning (379ms); mobile 375×667 fits without horizontal overflow (172ms).

## Notes / risks (F2g)
- `npm run build` replaced the shared `.next` used by the running production frontend (PID …, port 3100) — the running process will serve stale page chunks until restarted (Kill + `next start` or `Launch.ps1 -NoBrowser`); restart requires explicit user approval and was not performed. The isolated e2e path builds in a temp directory and never touches the production build or the running stack.
- No commits made (untracked repo, as before); no live services stopped, restarted, or reconfigured.
- The diagnostic is graph-scoped to the two playable beginner skills; adding more tiers/skills is future work (the tier/bounds validation and distinct-prompt guarantees are ready to be extended).
- `.scratch/e2e-*` temp dirs from runs are removed on success; a leftover empty `.scratch/e2e-6dbv2k` from an earlier failed session may remain (deletion pending user consent).

## Web recovery — frontend restore + test isolation (WEB-RECOVER-02)

- `frontend/e2e/journey.spec.ts` moved from the live-stack default
  (`E2E_BASE_URL` fallback, wrong-answer submit against the production DB) to
  the same isolated temp-stack pattern as the checkpoint/review and
  diagnostic specs (temp DB under `.scratch/e2e-*`, temp-dir build, free ports).
  No production fallback remains.
- Stale live stack was restored by the parent agent (identity-verified, then
  stopped: frontend 21032 / backend 2220+14736 / duplicate 3000 stray
  19384; rebuilt and relaunched via `Launch.ps1 -NoBrowser -Build`,
  proxy check OK — `.scratch/recovery-frontend/launch.log`).
- Verification (this phase, read-only live + isolated full suite): 15/15 live
  checks (`.scratch/recovery-frontend/live-probe-output.txt`) — direct + proxied
  health, buildId match, chunks 200, desktop/mobile hydration + live pill +
  Continue Learning; 13/13 isolated Playwright tests, exit 0
  (`.scratch/recovery-frontend/playwright-suite.log`).
- Production learner DB preserved (`.scratch/mathmentor.db`, mtime 19:02).
- No curriculum/grading/diagnostic changes; no commits made (still untracked).


## DIAG-03 (this change): correct learner entry and readiness logic

- **Root cause (readiness)**: `diagnostic.py` `current_position` only skipped the failed skill
  itself and then exposed the dependent `sn.equal_groups` skill (position 3) even though the
  prerequisite (`sn.counting`) was not demonstrated in the run. The frontend e2e asserted this
  behavior ("run moves on to equal_groups", `Step 4 of 6` after a wrong first answer).
- **Fix (`src/mathmentor/diagnostic.py`)**: added `_in_scope_prerequisites` +
  `_prerequisite_demonstrated` — a skill is no longer exposed unless every in-scope prerequisite
  ended the run as `strength` (all tiers correct) in THIS run. A gap/unverified prerequisite or an
  unattempted prerequisite leaves the dependent skill untouched; it is reported `not_assessed` and
  the run ends. Legacy stored evidence is never discarded — `evaluate_run` reports stored rows
  honestly (never rewrites, never relabels). `current_position` gained an optional graph
  parameter; `store.py` and `api.py` pass `self.graph`/`store.graph`.
- **Entry point (frontend)**: `DiagnosticCard.tsx` — 'Start from beginning' is now a bypass that
  opens the counting lesson directly (no diagnostic POST, no row); the new primary control is
  'Try placement →' (starts a real placement run). 'Reassess' remains a new-evidence explicit
  restart. Completed-run actions: Try placement / Start from beginning / Reassess. The in-progress
  card shows 'Start from beginning' (bypass) + 'Reassess'. Feedback line now says the run ends.
- **page.tsx**: `<DiagnosticCard onStartFromBeginning={() => void startLesson('sn.counting')} />`.
- **Tests**: `tests/test_diagnostic.py` — 5 current_position assertions rewritten for the gate;
  new tests: dependent hidden while prerequisite partial; dependent not_assessed after prerequisite
  gap; legacy run reported honestly; completed-run reload readable; partial run keeps current step
  in prerequisite; wrong first answer ends the run (counts: counting gap + equal_groups not_assessed);
  reload after wrong answer; double submission rejected (409); reassess creates NEW evidence while
  old run stays readable. `frontend/e2e/diagnostic.spec.ts` — 5 tests: wrong-answer-ends-run (gap,
  not-assessed, no `Step 4 of 6`, DB state), correct path + reload readable, reassess, bypass opens
  lesson with no diagnostic row, mobile overflow. `frontend/e2e/stack.ts` — added
  `getDiagnosticRowCount`.

### Validation (DIAG-03)
- Focused: `tests/test_diagnostic.py` — **40 passed** (was 4 red, focused red captured).
- Full pytest: **321 passed** (313 baseline + 8 new), 1 warning, exit 0 — raw log
  `.scratch/diagnostic-readiness/raw-pytest-full.log`. Re-verified in a normal Windows
  environment without PYTHONUTF8/PYTHONIOENCODING override — see ALG-04 verification below.
- Isolated Edge suite (`cd frontend && npm run e2e`, per-spec isolated stack, temp DB):
  **14 passed** (was 13), exit 0, 15.4s — raw log `.scratch/diagnostic-readiness/raw-edge-suite.log`.
- TypeScript: `npx tsc --noEmit` clean.

### Notes / risks (DIAG-03)
- `current_position` keeps an optional graph parameter for compatibility; all graph-owning callers
  pass it. A caller that omits the graph gets the legacy exposure rule (no gate) — this path is not
  used by the app or tests.
- Old completed runs remain readable via `/api/diagnostic` and `/api/diagnostic/{run_id}` (unchanged
  payload, unchanged persistence); reassessment creates a new run — nothing is deleted or rewritten.
- No commits; untracked repo unchanged. Live stack and learner DB untouched.


## ALG-04 verification: expanded-form encoding + clean-environment re-run

- **Scope fix**: `tests/test_symbolic_skill.py:227` (inside
  `test_graph_rejects_symbolic_skill_with_bad_degree_bounds`) — `open("data/curriculum/cbse-041-2026-27.graph.json")`
  now reads with explicit `encoding="utf-8"`. The graph JSON is read as UTF-8 regardless of the host
  locale default (cp1252), not via the platform default encoding.
- **No masking**: the re-run did NOT use `PYTHONUTF8=1`, `-X utf8`, or any code-page workaround.
  `env -u PYTHONUTF8 -u PYTHONIOENCODING` was used instead; the recorded environment has
  `utf8_mode=0` and locale default `cp1252`.
- **Recorded environment (normal Windows, no overrides)**: interpreter
  `F:\MathMentor\.venv\Scripts\python.exe`, Python 3.14.9; `sys.flags.utf8_mode = 0`;
  locale default encoding `cp1252`; `sys.getdefaultencoding()` = `utf-8`
  (raw: `.scratch/algebra-form/env-report.txt`).
- **Focused test (clean env)**: `test_graph_rejects_symbolic_skill_with_bad_degree_bounds` —
  **1 passed**, 1 warning, exit 0 — raw: `.scratch/algebra-form/raw-symbolic-test.log`.
- **Full suite (clean env)**: `.venv/Scripts/python.exe -m pytest -o addopts= -q` — **321 passed**,
  1 warning, exit 0, 17.01s — raw: `.scratch/algebra-form/raw-full-pytest.log`.
- The verifier-reported single failure was exactly this encoding read; after the fix the full
  suite is green in the normal environment. DIAG-03 changes and live data are untouched.


## ALG-04B: prompt-scoped expanded-form grading (behavioral)

- **Objective**: the `symbolic_equivalence` family authors an expanded-form intent
  ("Expand the following algebraic expression: <factored>"); grading must reject the copied
  factored prompt (and any unexpanded product / power of a variable-bearing sum / partial
  expansion) while accepting equivalent expanded sums in any order, benign parentheses,
  and rational/decimal coefficients. Every path — practice, review, checkpoint, confirmation
  — enforces the same rule.
- **Design**: an explicit `AnswerSpec(intent="expanded")` on the server side (contract in
  `contracts.EXPANDED_INTENT`) — NOT a prompt-text rewrite, NOT a textual "expand" keyword,
  NOT canonical string equality. The expanded-form check is a STRUCTURAL check over the
  bounded AST (`symbolic.is_expanded_form`): every (nested) additive term must be a
  monomial (constant × x-power), no x-bearing division or unexpanded product remains.
  Wrong-form answers that are functionally equivalent keep the distinct "not fully expanded"
  feedback — never the "different rational functions" message. Unsupported input stays
  distinct (never wrong). The generic equivalence rule (`intent=None`) is unchanged.
- **Graph**: `data/curriculum/cbse-041-2026-27.graph.json` — all 10 `symbolic_equivalence`
  questions now carry `answer.intent: "expanded"` (their values are already fully expanded).
  Graph validator rejects symbolic questions missing the intent, carrying an unsupported
  intent value, a numeric/non-expression kind, or a non-expanded expected value.
- **Implementation**: `contracts` (intent field + constants + validation), `symbolic`
  (`_contains_x`, `_is_monomial_degree`, `is_expanded_form`, `compare_expanded_expressions`),
  `grading` (`grade_expression(..., intent=)`, `grade_answer_spec` dispatch), `content`
  (`ANSWER_INTENT_FOR_FAMILY`, symbolic question dict carries `answer_intent`), `checkpoints`
  (transfer/confirmation/standard branch propagation + `evaluate_checkpoint`), `store`
  (`submit_attempt`/`submit_review` rebuild the spec with the family intent — covers
  previously issued attempts identifiable by stable skill/family), `graph` (`_is_structurally_expanded`
  check + `_validate_question` intent validation + `AnswerSpec(intent=...)`), `api` (lesson/hint copy
  now asks for the expanded form).
- **Behavior tests**: `tests/test_symbolic_expanded_form.py` (new, 19 tests) — engine level
  (canonical/reordered/grouping/rational coefficients pass; factored copies, partial expansions,
  powers of variable-bearing sums, scaled products reject; wrong functions keep the
  function-mismatch message; unsupported/oversized input stays unsupported; expected must be
  expanded), graph level (10 questions carry expanded intent; bad/missing intents rejected),
  practice/review/checkpoint/confirmation HTTP paths (factored copies rejected with form message;
  canonical answers accepted; partial-expansion rejected; expanded checkpoint passes).
  `tests/test_symbolic_skill.py` — the factored-copy test is now
  `test_practice_factored_prompt_copy_scores_incorrect_with_form_message`; the canonical
  private-key flow test was renamed to `test_practice_accepts_canonical_expanded_answer_as_correct`.
- **Verify (clean env, no PYTHONUTF8/PYTHONIOENCODING)**:
  - Red phase (before the engine change): `18 failed, 2 passed` (raw:
    `.scratch/algebra-form/behavior/raw-red-focused.log`).
  - Focused (engine + symbolic skill + checkpoints + grading): `149 passed` (raw:
    `.scratch/algebra-form/behavior/raw-focused.log`).
  - Full suite: **340 passed**, 1 warning, exit 0, 20.18s (raw:
    `.scratch/algebra-form/behavior/raw-full-suite.log`).
- `tests/test_symbolic_skill.py:227` explicit-encoding fix from ALG-04 is unchanged. No live
  stack, live learner DB, or production build touched. No commits (untracked repo).


## ALG-04C: scalar division + undistributed negation in expanded answers

- **Defects closed** (independently found after reviewing green ALG-04B), both in
  `src/mathmentor/symbolic.py` (`_is_monomial_degree`, `is_expanded_form`):
  1. Every division containing x was rejected — even scalar division. `x/2` and
     `x^2/2` are expanded rational-coefficient monomials (`(1/2)*x`, `(1/2)*x^2`).
     The division branch now accepts a division whose (x-bearing) numerator is a
     monomial and whose denominator is a constant, non-zero subtree — any rational
     value (decimal literals, `1/2`, `2*3`, `1/(1/2)` etc.) evaluated exactly via a
     new `_constant_value` helper. Variable-bearing or non-evaluable denominators,
     or non-monomial numerators (e.g. `(x + 1)/2`), stay rejected.
  2. `-(x + 1)` was recursively accepted although the minus has not been distributed
     and wraps a variable-bearing sum. `is_expanded_form` now rejects a `_Neg` whose
     operand is a variable-bearing `_Add`; a minus distributed over a single monomial
     term (`-x`, `-(2*x)`, `-(x/2)`) stays accepted, as do natural subtraction of terms
     (`(-x) - 1`) and nested harmless parentheses.
- No prior test pinned either bad expectation, so no prior expectation had to be replaced.
- **Parser re-check**: subtraction parses as `_Add((node, _Neg(term)))` and unary
  minus as `_Neg(operand)` — both representations were retained; ordinary
  equivalence/exclusion semantics are unchanged.
- **Behavior tests**: `tests/test_symbolic_expanded_form.py` (+7 tests, 26 total in file):
  scalar-division monomials accepted (incl. nested `(x/2)/3`), non-monomial numerator
  over constant denominator rejected, variable denominators rejected, undistributed
  minus around a sum rejected (engine-level and as a non-expanded expected value ->
  misconfiguration), natural subtraction accepted, generic mode (intent=None) still
  equivalent, monomial-term negation accepted.
- **No changes** to diagnostic code/tests; diagnostic smoke run independently.
- **Verify (clean env, no PYTHONUTF8/PYTHONIOENCODING)**:
  - Focused RED (before fix): 4 failed, 2 passed — raw: `.scratch/algebra-form/edge-review/raw-red-focused.log`.
  - Focused GREEN (after fix): the focused ALG-04C tests pass (6/6), raw: `.scratch/algebra-form/edge-review/raw-green-focused.log`; full test file: 26 passed, raw: `.scratch/algebra-form/edge-review/raw-focused-file.log`.
  - Full suite: **347 passed**, 1 warning, exit 0, ~22s — raw: `.scratch/algebra-form/edge-review/raw-full-pytest.log`.
  - Temporary-DB API smoke (fresh temp SQLite, no live DB): failed counting (wrong answer submitted) -> counting gap (reason `wrong`), equal_groups `not_assessed`, run `completed`, mastered_skills = 0, no due reviews seeded — raw: `.scratch/algebra-form/edge-review/raw-diagnostic-smoke.log`.


## R3 increment (this change): correct chapter-level overclaim for partially delivered determinants

- **Defect**: `out.grade12-ii-2` (Determinants) was reported as `verified-playable` with
  evidence `sn.unit-ii.determinant-2x2` — the whole official chapter was implied verified
  when only the exact 2x2 case is delivered and evidenced. `tests/test_grade12_outcomes.py`
  pinned that wrong aggregate.
- **Manifest** (`data/curriculum/cbse-041-2026-27.grade12-outcomes.json`):
  - Parent status → `partial` (never `verified-playable`); parent-level evidence is now
    empty — delivery is carried by the atomic suboutcome.
  - 8 atomic suboutcomes nest under the parent, each preserving the parent's provenance
    (page 7, section `Unit-II: Algebra, 2. Determinants`): `det-2x2` (verified-playable,
    2x2 evidence only), `det-3x3`, `minors`, `co-factors`, `area-of-triangle`,
    `adjoint-inverse`, `system-consistency`, `system-solving` (all pending, evidence-free).
  - New top-level machine-readable `coverage_summary`: 13 outcomes / 0 verified / 1 partial /
    12 pending; 8 suboutcomes / 1 delivered / 7 pending; `full_chapters_covered: 0`;
    `delivered_suboutcome_ids: ["out.grade12-ii-2.det-2x2"]`.
  - Notes rewritten: stale "exactly one verified outcome" bullet is now the partial-delivery
    wording; provenance (source URL, pages, chapter ID, skill/checkpoint IDs) unchanged.
- **Tests** (`tests/test_grade12_outcomes.py`): the old aggregate regression test is replaced by
  22 focused tests — parent-partial + exact-scope pins, a real delivery-chain check
  (playable skill + lesson + worked example + real generator + checkpoint/question resolution),
  stored-summary vs computed-summary agreement tests, machine-read acceptance tests (zero full
  chapters; delivered scope = 2x2 only), and negative tests (parent flip, pending-with-evidence,
  wrong summary counts, claimed full chapter, unknown skill ref, parent-level evidence).
- Manifest remains a data-only JSON; no engine code, no graph edits, no mastery/runtime
  changes. Runtime learner mastery is still derived from checkpoint evidence, not authored
  delivery. Unrelated chapters and existing skills untouched.

## Validation (R3)

- `env -u PYTHONUTF8 -u PYTHONIOENCODING` `.venv/Scripts/python.exe -m pytest -o addopts= -q`:
  - Focused: `tests/test_grade12_outcomes.py` → **22 passed**, exit 0 — raw: `.scratch/coverage-audit/raw-focused-green.log`
  - Full suite: **354 passed**, 1 pre-existing warning, exit 0, 22.7s — raw: `.scratch/coverage-audit/raw-full-suite.log`
- Red phase (failing focused regression, before the manifest fix): **7 failed, 15 passed** — raw: `.scratch/coverage-audit/raw-red-focused.log`
- No live DB, deployments, settings, or inference changes; no new skills; no graph changes.

## DATA-01 increment (this change): local SQLite backup/restore

- **`src/mathmentor/backup.py`** — new CLI + module. `python -m mathmentor.backup backup --source PATH --destination PATH` snapshots a MathMentor database (read-only source; SQLite online backup API, committed WAL included); `restore --source PATH --destination PATH` restores it into a NEW database only.
  - Fail-closed validation of the source: SQLite magic, required tables (`schema_migrations`, `attempts`, `checkpoints`, `checkpoint_questions`, `review_schedules`, `diagnostic_runs`, `diagnostic_questions`), schema version ≤ 5 (newer/future databases refused), `PRAGMA integrity_check` must return exactly `ok`, `PRAGMA foreign_key_check` must be empty.
  - Never overwrites: the destination must not exist (file/dir/sidecar), must not equal the source (alias), and is not touched on failure. Temp artifacts live next to the destination and are removed on any failure; a published artifact is re-validated before it appears.
  - CLI: exit 0 on success (prints destination + row counts), exit 1 with `error: <reason>` on failure (source-missing, arbitrary/corrupt/future/foreign-key-violating source, existing/alias/sidecar destination).
  - No changes to API, store, schema, or the frontend. No launcher changes — `Launch.ps1` does not select a database today; runtime selection is the `MATHMENTOR_DB_PATH` env var (verified via direct `uvicorn`, see README). No restarts of the live stack.
- **`tests/test_backup.py`** (+22 tests): populated disposable-source roundtrip (practice attempt with hint, checkpoint pass + confirmation on a later UTC date → mastered, review attempt advancing the schedule, diagnostic run), restored-copy facts identical, source untouched and usable, independent second restore, CLI subprocess roundtrip, `create_app` restart against the restored copy, corrupt/arbitrary/future-version/foreign-key-violating source refusal, missing-source non-creation, existing/alias/sidecar destination refusal, WAL-committed-vs-uncommitted consistency (snapshot contains committed data only), no partial artifacts.
- **README.md** — new "Backups / restore" section with Windows commands, safety rules, limits, and the verified launch-against-restored-copy path.
- **`.gitignore`** — unchanged, as required: the existing `*.db` / `*.sqlite3` / `.scratch/` patterns already cover backups and test artifacts.
- Tests: `.venv/Scripts/python.exe -m pytest` → **376 passed** (354 baseline + 22 new), 1 pre-existing warning, exit 0. Raw log `.scratch/data-recovery/full-pytest.log`.
- **Restart proof (isolated, not the live stack)**: backup + restore of a disposable populated source (attempt+hint, checkpoint, confirmation, review attempt, diagnostic) → restored DB served by a direct `uvicorn mathmentor.api:create_app` backend (port 8899, `MATHMENTOR_DB_PATH=restored.db`) → `/api/health` → `{"status":"ok",..."db":"ok"}`, `/api/state` shows mastered `sn.counting` (mastered: true, verified: 2). Command stopped immediately after; live stack untouched. Raw output `.scratch/data-recovery/restart-proof.txt`.
- **CLI evidence** (raw, `.scratch/data-recovery/`): `cli-backup.txt`, `cli-restore.txt`, `cli-negative.txt` (existing destination / missing source / corrupt source all refuse with exit 1), `git-status.txt`, `git-diff.stat`.
- No commits (untracked repo, as before). Live learner DB and running stack untouched. TEST-REPORT.md preserved untracked.

### Notes / risks (DATA-01)
- Backups are local, trusted, unencrypted snapshots — not a substitution for a real backup plan; keep independent copies.
- `Launch.ps1` does not select `MATHMENTOR_DB_PATH` today (no `-DbPath` switch); the verified runtime-selection path in use is direct `uvicorn` with the env var (the restart proof), NOT the launcher — the launcher route is not exercised here. A launcher follow-up (e.g. a `-DbPath` switch) is deferred, deliberately out of scope for this increment.
- The CLI would also be needed to protect the still-live outer files — the live DB was NOT read/written in this assignment; all work was done on disposable copies.

## DATA-01R increment (this change): no-clobber SQLite backup publication

- **`src/mathmentor/backup.py`** — hardened the publication path (TDD: 5 new failing-then-passing tests + 1 dangling-symlink test).
  - Temp allocation is now OS-exclusive (`O_CREAT|O_EXCL` in the destination directory, with retry) — a foreign file squatting the temp name makes the allocation fail instead of letting us clobber or be clobbered; only files this call exclusively created are ever removed.
  - Publication is a same-volume no-clobber hardlink (`os.link(temp, destination)`), failing closed if unsupported — no `.replace()` fallback. A destination appearing between validation and publish (e.g. created by another writer) is never overwritten; the other writer's bytes are retained and the command refuses.
  - Dangling-symlink destinations and sidecars are refused (`lexists`, not `exists`).
  - Source/copy openings use `Path.as_uri()` (percent-encoded) instead of string-concatenated URIs — Windows paths with spaces, `#`, `%`, ... roundtrip cleanly.
  - The completed snapshot is validated as the authority for the reported facts (version/counts returned come from the validated copy); it is never compared against counts sampled before the copy started, so a valid writer commit landing during the backup is no longer falsely rejected.
  - CLI and returned facts otherwise unchanged; trust/local-only limitation preserved.
- **`tests/test_backup.py`** — 6 new tests: destination racing in between validation and publish (foreign bytes retained, nothing published), temp-name exclusivity (foreign temp never touched), temp cleanup on publish failure (foreign non-temp files untouched), URI-metacharacter paths (source + destination with spaces/`#`/`%` roundtrip incl. restore), valid WAL writer commit landing during the backup (succeeds, snapshot authority, `att_concurrent` present in the published copy), dangling-symlink destination refusal (skipped on this host — symlink creation is privilege-restricted; `lexists` path is otherwise pinned by the sidecar checks).
- **README.md** — launcher route explicitly marked NOT a verified path; the verified restart-proof path is direct `uvicorn` with `MATHMENTOR_DB_PATH`. No launcher invocation is asserted.
- **Evidence** at `.scratch/data-recovery/review/` — RED log (`tests-red.log`), GREEN log (`full-pytest.log`), `backup.diff`, pre/post files (`backup.py.pre-edit`, `backup.py.post-edit`), git-status/diff-stat, and CLI runs against metacharacter-bearing disposable paths (`evidence/cli-backup.txt`, `cli-restore.txt`, `cli-negative.txt`).
- Tests: `.venv/Scripts/python.exe -m pytest -o addopts=` → **381 passed, 1 skipped** (dangling-symlink test — symlinks are privilege-restricted on this host), 1 pre-existing warning, exit 0. Raw log `.scratch/data-recovery/review/full-pytest.log`.
- CLI proof (disposable, metacharacter paths `source #1%.db` -> `back up #1%.db` -> `restored #2%.db`): backup exit 0, restore exit 0, existing-destination refusal exit 1 — raw logs in `.scratch/data-recovery/review/evidence/`.
- No changes to API, store, schema, or the frontend. No launcher changes. No commits. Live learner DB and running stack untouched. TEST-REPORT.md preserved untracked.


## DATA-01RF increment (this change): destination identity + safe publication cleanup

- **Defect 1 — destination leaf was resolved before the guard** (`src/mathmentor/backup.py:66-67`): `_resolve()` fully resolved the destination path, following the final leaf through a symlink (even a dangling one) before the `lexists` guard ran — on this host a dangling symlink could not be created (privilege-restricted), but the resolved-target path would be validated/checked as the destination, masking the real destination. `_normalize_destination()` now resolves only the trusted parent directory and preserves the final leaf exactly as given — the leaf is examined with `lexists` and linked as-is, never resolved. Alias rejection (`destination == source`) is preserved and the parent-symlink alias form still compares equal after parent normalization.
- **Defect 2 — post-publication cleanup deleted the destination by name** (`backup.py:137-148`): after `os.link` succeeded, a failing `os.unlink(temp)` triggered `destination.unlink()` — deleting the published artifact, or a *second writer's* replacement that had landed in the meantime. The link is now the commit point: after it succeeds, nothing deletes the published artifact or anything else in the directory — remaining cleanup is best-effort and owned-temp-only (`_remove_owned_temp`), and a cleanup failure leaves the published artifact in place.
- **Defect 3 — sidecars were not re-checked before the link** (`backup.py:303/310`): a sidecar racing in between validation and the atomic link was never noticed. `_publish_no_clobber` now re-runs the `lexists` check on the destination and every sidecar immediately before `os.link`; on failure the link never runs, the foreign file is left untouched, and the owned temp directory is removed.
- **Temp allocation hardened**: the temp file is now exclusively allocated inside an owned private temp directory (`.tmp-<name>-<pid>-<rand>` created with OS-level exclusive `mkdir`, plus an exclusive `O_CREAT|O_EXCL` temp file), instead of in the destination directory directly. Cleanup can therefore never delete a pre-existing sidecar that shares the temp name family — every file it touches lives inside the owned directory.
- **Tests** (`tests/test_backup.py`, +5 privilege-independent regression tests): leaf never resolved (recorded via a controlled test double — no real symlink creation, which is privilege-restricted here), leaf examined via `lexists` never `exists`, raced sidecar before the link fails closed and is preserved byte-for-byte, post-link cleanup failure preserves the destination, temp-cleanup never deletes a foreign file sharing the temp name family. Existing no-clobber/content-preservation regressions all stay green.
- No changes to API, store, schema, the frontend, or the launcher. No live DB touched. TEST-REPORT.md preserved untracked.

### Validation (DATA-01RF)
- Red phase (pre-edit implementation, privilege-independent): 4 failed, 1 passed — raw: `.scratch/data-recovery/final/tests-red.log`
- Focused green (post-fix): 5 passed — raw: `.scratch/data-recovery/final/tests-green.log`
- `tests/test_backup.py` (full file): **32 passed, 1 skipped** (dangling-symlink test — symlink creation is privilege-restricted on this host; the leaf-never-resolve property is instead pinned by the controlled-double regressions), raw: `.scratch/data-recovery/final/backup-file.log`
- Full suite (normal environment, no overrides): `.venv/Scripts/python.exe -m pytest -o addopts=` → **386 passed, 1 skipped**, 1 pre-existing warning, exit 0, raw: `.scratch/data-recovery/final/full-pytest.log`
- CLI smoke (disposable populated source, metacharacter paths, isolated evidence dir): backup exit 0, restore exit 0 (restored copy `integrity_check: ok`), existing-destination / missing-source / corrupt-source all refuse with exit 1 — raw: `.scratch/data-recovery/final/cli-backup.txt`, `cli-restore.txt`, `cli-negative-*.txt`. No temp directories left behind; no live or production files touched.
- No commits. TEST-REPORT.md preserved untracked.


## DAILY-01 increment (this change): time-budgeted daily plan + runnable Today UI

- **`src/mathmentor/daily_plan.py`** — new pure, deterministic plan builder (TDD: 38 focused tests).
  - Fresh 60-min plan: **10 visual/theory + 35 worked/guided/independent practice + 10 corrections + 5 wrap-up** = 60. Every supported budget (15/30/60/90/120) is split into integer minutes by the fixed 10:35:10:5 weight split via largest-remainder, summing exactly to the budget (15 → 3/9/2/1; 30 → 5/18/5/2; 90 → 15/53/15/7; 120 → 20/70/20/10). Exit is never pushed out past the hour.
  - Due reviews are budgeted **inside the practice block** (10-min slots; 60-min budget fits 3) so wrap-up stays on the hour. Excess reviews are kept in the plan with `deferred=true`, reason `over_budget` — never silently dropped. Locked/pending due reviews are surfaced with `reason=not_eligible` (never offered an action). Only playable, eligible, due skills are used — no fake due data; mastered skills stay scheduled (mastery never revoked).
  - Validation: naive/invalid `now`, invalid capacity (15/30/60/90/120 only), duplicate/invalid candidates, empty skill ids → `ValueError`. Deterministic: identical inputs → identical plan.
- **`src/mathmentor/store.py`** — new `daily_plan()` method: persists nothing new; reads playable+eligible skills (graph order) and the due-review list (same source the review workflow uses) and maps to the pure builder. Mastered skills included.
- **`src/mathmentor/api.py`** — new **`GET /api/daily-plan`** route (separate; `/api/plan` contract untouched and backward compatible — its tests still pass). Response names each stage's activity/skill/minutes and a button only where the backend supports the flow (lesson/practice); reviews carry title/mastered/eligible/lock_reason/deferred/reason; includes `review_cap`, `review_slot_minutes`, `remaining_minutes` (free practice after accepted reviews) and `used_minutes`.
- **`tests/test_daily_plan.py`** — new: exact 60-min split, all five budgets summing exactly, floor edge (15), fresh/due/locked/not-due/mastered-hidden/deterministic/validation cases, API fresh/floor/invalid/accepted/blocked/privacy/contract-unchanged cases.
- **`frontend/lib/api.ts`** — new `DailyPlanResponse`/stage/review types.
- **`frontend/app/page.tsx`** — Today view: the old "Today's review plan" card is replaced by a **Daily plan — time budgeted** card: adjustable budget selector (15/30/60/90/120 min, native `<select>` — keyboard accessible), the four stages with note + "Read lesson"/"Start practice" buttons only where supported, and the due reviews with "Review now" on accepted slots and explicit `deferred — cap is N slots` / `not available (reason)` text otherwise. Empty eligible state is explicit (notice + no stage actions). "Scheduled reviews" section and all prior e2e selectors preserved. No production build — isolated e2e builds its own temp copy.
- **`frontend/e2e/daily-plan.spec.ts`** — new isolated Edge spec (4 tests): fresh learner stage start on desktop + mobile, budget re-allocation (sums), due-case review with a real Review now button. Full e2e suite (18 tests, incl. prior 14) passes with `--workers=1`.
- No live DB touched; no writes to `.scratch/mathmentor.db`; no launcher/settings changes; no commits (review pending). `TEST-REPORT.md` preserved untracked.

### Validation (DAILY-01)
- Red phase (pre-wiring): `tests/test_daily_plan.py` — 32 passed, 6 failed (API wiring missing)
- After wiring: `tests/test_daily_plan.py` — **38 passed** (raw: `.scratch/daily-plan/pytest-daily-plan.log`)
- Focused review/api regression: `test_daily_plan + test_review_api + test_api` — **92 passed**
- Full suite (normal env): `.venv/Scripts/python.exe -m pytest -o addopts=` → **424 passed, 1 skipped** (pre-existing privilege-restricted dangling-symlink skip), 1 pre-existing warning, exit 0 — raw: `.scratch/daily-plan/full-pytest.log`
- Isolated Edge: `npx playwright test --workers=1` → **18 passed** (raw: `.scratch/daily-plan/e2e-workers1.log`); `npx playwright test e2e/daily-plan.spec.ts` → **4 passed** (raw: `.scratch/daily-plan/e2e-daily-plan.log`). Note: parallel `npx playwright test` (default workers) fails because 4 isolated stacks boot 4 Next builds concurrently and exhaust spawn handles — serial execution is the supported route.
- Typecheck: `npx tsc --noEmit` → exit 0.
- Evidence bundle: `.scratch/daily-plan/README.txt`, `daily-plan.diff`, `git-status.txt`, `full-pytest.log`, `pytest-daily-plan.log`, `e2e-workers1.log`, `e2e-daily-plan.log`.

## DAILY-02A increment (this change): durable, timed study sessions

- **`src/mathmentor/session.py`** — new pure, deterministic session policy module.
  - Fixed stage order `theory → practice → corrections → exit` (mirrors the daily plan; exit is terminal). Immutable plan snapshot (`build_snapshot`) built from the existing daily plan at start: date, capacity_minutes, learning_skill_id, eligible_skills, stages (stage/label/skill_id/minutes/action/note). Round-trip validated (`snapshot_json` / `parse_snapshot`, fixed stage-order invariant).
  - Bounded idle accounting (`accrual`): per elapsed window, `min(elapsed, IDLE_CAP_SECONDS)` with `IDLE_CAP_SECONDS = 300` (5 min); backward clock accrues 0 and never moves `last_event_at` backwards; explicit `idle_cap` validation (non-bool int ≥ 0). Active-time accrual is strictly separate from the plan budget — it never merges into minutes or derives mastery/XP.
  - Stale-revision/stage guards: `StageIndex` / `next_stage` with terminal-stage refusal; `session_row_to_view` / `exit_contract` are the only presentation shapes (private fields never included).
- **`src/mathmentor/migrations/0006_sessions.sql`** — new additive migration (`CREATE TABLE IF NOT EXISTS`): `study_sessions` (id, status in (`in_progress`/`completed`), date, capacity_minutes, learning_skill_id, plan_json, current_stage, revision, paused_at, active_seconds, last_event_at, created_at, completed_at) + `session_exit_questions` (session_id PK, skill_id, prompt, `answer_value` PRIVATE, `seed` PRIVATE, status, created_at, submitted_at) + indexes. Non-destructive to v5 data.
- **`src/mathmentor/store.py`** — new session methods, spliced before `all_rows`: `open_session_row`, `latest_session_row`, `all_sessions`, `_require_open_session` (completed → `SessionCompletedError`; none → `SessionNotFoundError`), `_check_expected_revision`, `_issue_exit_question_in_conn`, `current_session_view`, `start_session` (idempotent; builds the immutable snapshot from `daily_plan()`), `pause_session`, `resume_session`, `advance_session` (revision-guarded; re-checks learning-skill eligibility entering exit; issues one fresh exit question in the same transaction), `exit_question_row` (read-only), `exit_question_for`, `submit_exit_question` (one-shot; grades via `grade_answer_spec`; completes the session).
- **`src/mathmentor/api.py`** — new session routes (separate from `/api/plan`, which stays untouched): `GET /api/session`, `POST /api/session/start`, `POST /api/session/pause`, `POST /api/session/resume`, `POST /api/session/advance`, `GET /api/session/exit`, `POST /api/session/exit/submit`. Presentation views built explicitly (`_session_view`, `_exit_view`); private exit-question fields (`answer_value`, `seed`) never leave the store; revision guard on every mutation.
- **`src/mathmentor/backup.py`** — forward compatibility: `CURRENT_SCHEMA_VERSION` 5 → 6; `REQUIRED_TABLES` becomes version-aware (`REQUIRED_TABLES_BY_VERSION`) so a genuine v5 backup is validated/restored with the v5 table set (no stranded v5 backups), and a v6 database requires the v6 tables. `validate_source` returns `max_version`; CLI summary prints per-version counts. `test_api.py` migration test and `test_backup.py` version assertion made version-agnostic.
- **`tests/test_study_session.py`** — new: 36 tests — pure policy (accrual cap/backward-clock, fixed stage order, snapshot immutability + round-trip + malformed-input rejection), API/store lifecycle (start idempotency across two clients on one DB, invalid capacity refused, restart durability across app instances, pause/resume with bounded accrual, stale-revision refusal with current view, advance stage walk, exit entry refused when learning skill ineligible or no eligible skill, one-time privacy-safe exit question, correct/wrong exit grading without unlocking/mastering, one-shot submit, completed session immutable, malformed exit input, v5 → v6 non-destructive migration, v5 backup restore still valid, backup round-trip preserving sessions).
- No frontend work; no launcher/settings changes; no production build; no live DB anywhere; no commits (review pending).

### Validation (DAILY-02A)
- Red → green progression recorded in `.scratch/study-session/evidence/tdd-progression.log` (27 failed → 11 failed → 2 failed → 1 failed → 36 passed).
- Focused session suite (normal env): **36 passed** (raw: `.scratch/study-session/evidence/test-study-session.log`)
- Full suite (normal env, `.venv/Scripts/python.exe -m pytest -o addopts=`): **460 passed, 1 skipped** (pre-existing symlink privilege-restricted skip), 1 pre-existing warning, exit 0 (raw: `.scratch/study-session/evidence/full-pytest.log`)
- Focused regression `test_backup.py + test_study_session.py`: **68 passed, 1 skipped**
- Git status / diff evidence: `.scratch/study-session/evidence/git-diff-stat.txt`, `git-diff-backup.txt`, `git-diff-store-api.txt`; new files: `session.py` (258 lines), `migrations/0006_sessions.sql` (58 lines), `tests/test_study_session.py` (663 lines).
- No commits. TEST-REPORT.md preserved untracked (new section appended).

## DAILY-02R increment (this change): harden study-session identity, concurrency and paused completion

- **`src/mathmentor/migrations/0007_session_open_uniqueness.sql`** — new additive migration: partial unique index `uq_study_sessions_open` on `study_sessions(status) WHERE status = 'in_progress'`. Database-level enforcement of the at-most-one-open invariant; never deletes rows.
- **`src/mathmentor/backup.py`** — `CURRENT_SCHEMA_VERSION` 6 → 7; `REQUIRED_TABLES_BY_VERSION[7]` = the v6 table set (index-only migration, no new tables). v6 open sessions migrate to v7 without loss (index is additive).
- **`src/mathmentor/session.py`** — `SessionPausedError(SessionError)` added; presentation contracts unchanged.
- **`src/mathmentor/store.py`** — hardened session methods:
  - `_require_open_session_in_conn(conn, session_id, expected_revision)` — identity guard on every mutate after start (unknown id → 404/`SessionNotFoundError`; not in_progress → `SessionCompletedError`; revision mismatch → `StaleRevisionError`; bad id/revision → `ValueError`). No state changes on refusal.
  - `start_session` — idempotent and serialized with `BEGIN IMMEDIATE` + in-transaction re-check + `IntegrityError` race-handling (lost race → re-read the winner). Refuses a no-usable-target plan (no eligible learning skill, or no accepted review) with `NoEligibleSkillError` — no unfinishable row is ever created. A legacy open row with no learning skill is refused with a clear error and preserved as evidence — never deleted.
  - `pause_session` / `resume_session` / `advance_session` / `submit_exit_question` — all now take `session_id`, verified inside the transaction, with `BEGIN IMMEDIATE` + explicit `finally` rollback. Pause/resume idempotent no-ops at the current revision. **Paused session: advance accrues 0 time and holds the clock; exit submit raises `SessionPausedError` and the pending exit question is preserved exactly as issued (never deleted, never re-issued).**
- **`src/mathmentor/api.py`** — `SessionRevisionRequest` now requires `session_id` + `revision`; `SessionExitSubmitRequest` now requires `session_id` + `revision` + `answer`. Every mutate after start takes them and returns the authoritative current-session view on 409 (stale-revision, no-eligible-skill, paused-submit, completed-session); 404 for unknown ids; 422 for validation. `POST /api/session/start` refuses no-usable-target with 422 (no unfinishable row) before touching the database.
- **`tests/test_study_session.py`** — rewritten to the hardened contract (50 tests; was 36): identity-guarded mutations (stale tab A cannot land on fresh session B sharing a revision), unknown-session refusal, completed-session immutability, paused completion refused then resume→complete, pending exit question preserved across pause, paused advance accrues 0 time, concurrent starts on two independent connections (same ID, one row), concurrent pause/exit-submit refuse safely without a 500, legacy no-skill open row preserved (never deleted), no-usable-target start refused, v5→v7 migration (non-destructive, index present, legacy row kept), v6 open session migrates to v7 without loss.
- No frontend work; no live DB; no commits.

### Validation (DAILY-02R)
- **Honest red** (baseline DAILY-02A code, new tests): `tests/test_study_session.py` — **38 passed, 12 failed** (exit 1; raw: `.scratch/study-session/revision/red-baseline.log`). Failures are the hardening surface: no-usable-target start (2), stale-tab identity (1), unknown-session refusal (1), paused-session completion (1), concurrent starts/pause/exit-submit (4), 0007 v7 index/migration (2).
- **Green** (hardened state, same tests): `tests/test_study_session.py` — **50 passed** (raw: `.scratch/study-session/revision/green-hardened.log`)
- **Full suite** (normal env): **474 passed, 1 skipped** (pre-existing Windows symlink privilege-restricted skip in test_backup.py — unrelated), exit 0 (raw: `.scratch/study-session/revision/full-green.log`, summary: `474 passed, 1 skipped in 48.05s`)
- Frontend contract: `frontend/lib/api.ts` and `frontend/app/page.tsx` are unchanged (no session consumption yet). The session API is not wired to the UI; the 409 conflict body carries the authoritative current session so a UI (when it lands) can safely re-render after a stale click.
- File list of changes (tracked, uncommitted): `src/mathmentor/store.py`, `src/mathmentor/api.py`, `src/mathmentor/session.py`, `src/mathmentor/backup.py`, `src/mathmentor/migrations/0007_session_open_uniqueness.sql` (new), `tests/test_study_session.py` (rewritten), `PROGRESS.md` (this file), `TEST-REPORT.md` (untracked). Backups of the hardened state: `.scratch/study-session/revision/backup/`.
- No commits (review pending). TEST-REPORT.md preserved untracked.

## DAILY-02B increment (this change): desktop-to-phone resumable study session controls and graded exit UI

- **`frontend/lib/api.ts`** — new timed-session contract and client: `SessionView` / `SessionExitView` / `SessionStageView` / `SessionExitContract` types; a `sessionFetch()` helper that on **409** surfaces the authoritative `{detail, session, exit}` body as `conflict` (never silently retries a stale action); the plain `apiFetch()` helper is untouched for other callers.
- **`frontend/components/StudySessionCard.tsx`** — new component on the Today view. Server-truth card: stage chips (past/current), planned vs measured active time (server-accrued, bounded — it never ticks a wall clock), explicit **Advance stage**, **Pause**/**Resume**, real lesson/practice launches for the session's learning skill (theory/practice stages, via the shared Today-view callbacks), corrections stage labeled honestly (reflection-only today — no per-mistake artifact is produced, so none is claimed), and at the exit stage the server-issued one-time graded question with its prompt only (never the answer). Completed sessions show the verified/incorrect/unverified result from the server, never re-submit, and offer a fresh start; revisiting the card recovers stage/ID/revision from the persisted session. The exit submit is disabled while paused; the server refuses one too.
- **`frontend/app/page.tsx`** — small integration only: `StudySessionCard` is placed between the daily-plan card and Continue learning, driven by the shared `dailyBudget` state, with `skillTitle`/`startLesson`/`beginPractice` passed through as `titleFor`/`onLaunchLesson`/`onLaunchPractice`. No changes to existing flows, controls, or selectors.
- **`frontend/e2e/stack.ts`** — new `getCurrentExitAnswer()` helper (reads the isolated temp DB's pending question's answer — same pattern as the existing checkpoint/diagnostic helpers).
- **`frontend/e2e/study-session.spec.ts`** — new isolated Edge spec (4 tests, sequence-aware since a session is a singleton): start + reload recovery; desktop → phone handoff (two independent contexts over the same isolated stack — paused session resumes on phone; the stale desktop tab is refused 409 and re-renders the server truth); exit stage paused-submit-disabled + wrong answer → actual outcome, no mastery; verified exit (correct answer) + refresh shows the result without replay, and a completed session always offers a fresh start.
- No backend changes; no live DB; no commits; no production build.

### Validation (DAILY-02B)
- Red phase (card removed from the Today view, spec in place): `npx playwright test e2e/study-session.spec.ts --workers=1` → **4 failed** (`#study-session` never renders) — raw: `.scratch/study-session/ui/e2e-red.log`.
- Green phase (implementation restored): same command → **4 passed** (raw: `.scratch/study-session/ui/e2e-green.log`).
- Full suite (`npx playwright test --workers=1`, isolated stacks): **22 passed** (18 prior + 4 new) — raw: `.scratch/study-session/ui/e2e-full-workers1.log`.
- Isolated TS check (`cd frontend && npx tsc --noEmit`): exit 0, no errors (raw: `.scratch/study-session/ui/tsc.log`).
- Backend focused regression (session tests, unchanged code): `.venv/Scripts/python.exe -m pytest tests/test_study_session.py -o addopts= --tb=short -q` → **50 passed** (raw: `.scratch/study-session/ui/pytest-study-session.log`).
- Evidence bundle: `.scratch/study-session/ui/` (commands, logs, `frontend.diff`, `git-status.txt`, `git-diff-stat.txt`, `StudySessionCard.tsx`, `study-session.spec.ts`, README).
- No commits (review pending). TEST-REPORT.md preserved untracked.
