# Architecture decisions

Concise log of decisions in force for this checkpoint. Not a substitute for
the code — see `src/mathmentor/` and `ARCHITECTURE.md` for implementation.

- **ADR-001 — Loopback-only, same-origin frontend.** Browser → Next.js → Next
  rewrite `/api/:path*` → FastAPI at 127.0.0.1. The browser never talks to the
  backend directly. Chosen for local single-machine safety and simple proxy
  debugging; no internet exposure.
- **ADR-002 — SQLite as the one local datastore.** Attempts, seeds, hints,
  grades, checkpoints, reviews live in a local SQLite file (dev-only; never a
  production database). Migrations are versioned SQL under
  `src/mathmentor/migrations/`.
- **ADR-003 — Graph is the source of truth; fail-closed mastery.** The
  curriculum graph defines what is playable. Practice never grants mastery —
  `mastered()` fails closed (always `False`) until persisted checkpoint/confirmation
  evidence exists. No shortcuts from `verified_count`.
- **ADR-004 — Wrong vs unverified is explicit.** `graded = 1` when parsed
  (right or wrong), `verified = 1` only when parsed AND correct. Unparseable
  answers are stored unverified and never count toward mastery. (Migration
  `0002_add_graded.sql` backfilled `graded = 1 WHERE parsed IS NOT NULL`.)
- **ADR-005 — Isolated e2e stack.** Playwright builds its own frontend copy
  under `.scratch/e2e-*` against a temp SQLite DB, never the shared `.next`
  build or the running stack. A shared-build rebuild under a live `next start`
  is unsafe (stale chunks).
- **ADR-006 — Learner data and local artifacts never enter version control.**
  `.gitignore` excludes databases/sidecars, env/credentials, node/build
  artifacts, tsbuildinfo, scratch logs and caches. Learner data is excluded by
  design, not by editor convention.
- **ADR-007 — Local snapshot, not a release.** This checkpoint freezes a source
  tree for interruption recovery. It is not a release sign-off, not a deploy
  approval and not a production readiness claim.
