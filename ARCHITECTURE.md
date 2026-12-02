# Architecture

Status: local, single-machine, single-process reference stack (not a product release).

## Components

- **Backend** — FastAPI + uvicorn (`src/mathmentor/`), SQLite store (`store.py`),
  curriculum graph (`graph.py` / `manifest.py`), migration files under
  `src/mathmentor/migrations/`. Local-only; private variant data never leaves
  the store through the API (public response shapes exclude answers, seeds,
  parse outcomes).
- **Frontend** — Next.js 14 App Router, TypeScript (`frontend/app`, `frontend/components`).
  The browser talks to the backend only through the Next `/api/:path*` rewrite
  (same origin); `next.config.js` defaults `MATHMENTOR_BACKEND_ORIGIN` to
  `http://127.0.0.1:8010` (overridden at runtime by the launcher).
- **Launcher** — `Launch.ps1` picks free loopback ports, starts backend +
  frontend, waits for `/api/health` directly and proxied, prints PIDs, never
  stops services it did not start.
- **E2E** — Playwright (`frontend/e2e`), builds its own temp frontend under
  `.scratch/e2e-*` against a temp SQLite DB; it never touches the shared
  build or the running production stack.

## Data flow

1. `data/curriculum/cbse-041-2026-27.graph.json` is the source of truth for
   what is playable (versioned graph, `version: 1`).
2. Practice attempts: generator (content/symbolic) → grader (`grading.py`,
   `symbolic.py`) → SQLite (`attempts`). Grading semantics: `verified = 1`
   only when parsed AND correct; `graded = 1` when parsed (right or wrong);
   unparseable = unverified (`graded = 0`, `verified = 0`).
3. Mastery is fail-closed and derived only from persisted checkpoint/confirmation
   evidence (`checkpoints.py`), never from practice attempts. `due_reviews`
   is derived from review schedules over mastered skills.

## Playable skills (4, from the graph)

- `sn.counting` — count_items, counters 2–20 (number-foundations)
- `sn.equal_groups` — equal_groups, per-group 2–9, groups 2–5 (prereq `sn.counting`)
- `sn.unit-ii.symbolic-equivalence` — symbolic equivalence, 2–3 (prereq `sn.equal_groups`)
- `sn.unit-ii.determinant-2x2` — 2x2 determinants, 1–9 (prereq symbolic equivalence)

Pending (NOT playable — do not mark implemented): `sn.unit-i.sets`,
`sn.unit-ii.permutations-combinations`, `sn.unit-ii.binomial-theorem`,
`sn.unit-iii.straight-lines`, `sn.unit-iv.limits-derivatives`,
`sn.unit-v.statistics`, `sn.unit-v.random-experiments`.

## Test / deploy distinction

- **Tests**: pytest (`tests/`, 354 passed + 1 warning as of this snapshot) and
  isolated Playwright Edge e2e (14 tests: journey 4, checkpoint/review 5,
  diagnostic 5). Tests prove local behavior only.
- **Deploy**: none. No production host, no CI, no release sign-off. Loopback
  launcher + SQLite are the entire runtime; this snapshot is not a release gate.
