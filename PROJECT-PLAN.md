# Project plan

Local, beginner-first CBSE 041 math learning shell (Class XI, 2026-27 baseline).
This document is the orienting plan for the current increment, not a release
roadmap. See `ARCHITECTURE.md` for the architecture in force and `DECISIONS.md`
for the recorded decisions.

## Goal (this stage)

Ship a working local stack — curriculum graph, persisted practice, checkpoints
and reviews, a Next.js browser shell — that runs on loopback and passes its
test suite. This checkpoint freezes that state for interruption recovery.

## Current state

- 4 playable skills playable in the graph: `sn.counting`, `sn.equal_groups`,
  `sn.unit-ii.symbolic-equivalence`, `sn.unit-ii.determinant-2x2`.
- Backend (FastAPI + SQLite) and frontend (Next.js 14) both run; launcher
  readiness checks pass (`/api/health` direct and proxied).
- Tests: pytest 354 passed / 1 warning; isolated Edge e2e 14 passed
  (journey 4, checkpoint/review 5, diagnostic 5). Latest isolated Edge run
  (DIAG-03) passed.
- `.scratch/`, `.venv/`, `frontend/node_modules/`, `frontend/.next/`, learner
  databases are local-only, gitignored, and never committed.

## Implicit / unimplemented requirements (do NOT treat as done)

- 7 pending skills, honest CBSE-derived entries not marked playable:
  `sn.unit-i.sets`, `sn.unit-ii.permutations-combinations`,
  `sn.unit-ii.binomial-theorem`, `sn.unit-iii.straight-lines`,
  `sn.unit-iv.limits-derivatives`, `sn.unit-v.statistics`,
  `sn.unit-v.random-experiments`.
- Full CBSE syllabus mapping and real page provenance are NOT complete
  (pending skills carry page = null by design; random-experiments is
  formative-only and non-required).
- No deployment: no production host, no CI, no release sign-off.

## Explicitly out of scope for this stage

- Release sign-off, deployment, CI, packaging for end users.
- Learner data export/backup/restoration workflows.
- Changes to source, tests, curriculum data or frontend configs/lockfile.

## Working agreements

- The repository is tracked on its public origin (https://github.com/Shahriar-Sohan/Mathpy.git). Each verified feature is committed and pushed after it passes its acceptance checks; unverified or in-progress work stays local and unstaged.
- Only text sources and lockfile are tracked; never databases, scratch,
  logs, PIDs, environment files, credentials or personal paths.
- `.scratch/checkpoint/` carries the evidence for each local checkpoint.
