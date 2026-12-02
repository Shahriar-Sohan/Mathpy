# MathMentor

Beginner-first CBSE 041 math learning shell: a versioned curriculum graph,
persisted practice attempts, and a Next.js frontend served through a loopback
FastAPI backend.

## Run

The launcher picks free loopback ports, starts the backend and the frontend,
waits for both, validates the proxy, and (optionally) opens Edge.

```powershell
powershell -ExecutionPolicy Bypass -File Launch.ps1
# No browser (checks / CI):
powershell -ExecutionPolicy Bypass -File Launch.ps1 -NoBrowser
# Pick the ports:
powershell -ExecutionPolicy Bypass -File Launch.ps1 -FrontendPort 3200 -BackendPort 8100
# Force a fresh frontend build:
powershell -ExecutionPolicy Bypass -File Launch.ps1 -Build -NoBrowser
```

Behavior:
- **Ports**: defaults `3100` (frontend) / `8010` (backend); if busy, the next free loopback port is used and the actual pair is printed at the end. Other running services are never stopped.
- **Backend**: `127.0.0.1:<backend port>`, logging to `.scratch/backend.stdout.log` and `.scratch/backend.stderr.log`.
- **Frontend**: `127.0.0.1:<frontend port>`, logging to `.scratch/frontend.stdout.log` and `.scratch/frontend.stderr.log`.
- **Readiness**: backend must answer `/api/health` on the backend port; frontend must answer `/` on the frontend port AND `/api/health` through the Next rewrite. Both checked before the script exits 0.
- The frontend talks to the backend **only** through the Next `/api/:path*` rewrite (never directly). `next.config.js` defaults `MATHMENTOR_BACKEND_ORIGIN` to `http://127.0.0.1:8010` and is overridden at runtime by the launcher.

## Verify

- Backend: `curl http://127.0.0.1:<backend port>/api/health`
- Frontend: `curl http://127.0.0.1:<frontend port>/`
- Proxied: `curl http://127.0.0.1:<frontend port>/api/health`
- Core tests: `.venv/Scripts/python.exe -m pytest` — **354 passed / 1 warning** (as of this snapshot)
- Browser suite (Edge, all tests, **isolated** — never touches the production stack): `cd frontend && npx playwright test` — journey (4), checkpoint/review (5), diagnostic (5) — **14 tests** (as of this snapshot); each suite builds its own frontend in a temp dir under `.scratch/e2e-*` against a temp SQLite DB

## Rebuild / restart (correct order)

The Next server serves the `.next` build as built; rebuilding it while a running server exists leaves that server serving stale chunks (400s) until restarted. The safe flow is:

1. Stop only the project frontend/backend processes (Launch.ps1 prints its PIDs at the end; verify each PID's command line first — it must reference MathMentor).
2. `powershell -ExecutionPolicy Bypass -File Launch.ps1 -NoBrowser -Build` (rebuilds `frontend/.next` and starts backend + frontend).
3. Confirm direct `/api/health` (backend port), proxied `/api/health` (frontend port), and that the on-disk `.next/BUILD_ID` matches the served HTML buildId.

Do **not** run `npm run build`/`next build` against the shared `frontend/.next` while a `next start` process is serving it. The isolated e2e path (`e2e/stack.ts`) builds a temp copy — never the shared build — and is safe to run while the production stack is up.

## Repo map

- `src/mathmentor/` — FastAPI app, SQLite store, curriculum graph, grading, migrations
- `frontend/` — Next.js 14 app (App Router, TypeScript)
- `tests/` — pytest suite (Python)
- `data/curriculum/` — curriculum graph data
- `docs/` — (empty)
- `Launch.ps1` — launcher (see above)

## Backups / restore

Local, non-destructive snapshots of the learner database. A backup is a
point-in-time, consistent copy taken through SQLite's online backup API
(committed WAL included). A restore writes to a NEW database only — the source
is never modified and an existing destination is never overwritten.

Windows (from the repo root):

```powershell
$env:PYTHONPATH = "$PWD\src"
# Backup the live database (read-only source, new artifact):
.venv\Scripts\python.exe -m mathmentor.backup backup `
    --source .scratch\mathmentor.db `
    --destination .scratch\learner-backup.db
# Restore into a NEW database (never an existing one):
.venv\Scripts\python.exe -m mathmentor.backup restore `
    --source .scratch\learner-backup.db `
    --destination .scratch\restored.db
```

Safety rules (enforced by the CLI):
- the source is opened **read-only** and is never modified;
- the source must be a supported MathMentor database (required tables, no
  future schema version, `integrity_check` ok, `foreign_key_check` clean) —
  anything else is refused before anything is published;
- the destination must not exist (as a file, a directory, a dangling
  symlink, or any of its `.db-wal` / `.db-shm` / `.db-journal` sidecars),
  must not equal the source, and must not be an alias of one — otherwise
  the command exits 1 and leaves the destination absent. The destination's
  final leaf is never resolved: the parent directory is normalized, the
  leaf is kept exactly as given and examined with `lexists` (never
  `exists`/`resolve`), so a (dangling) symlink at the leaf is always
  detected and refused, never followed;
- publication is **no-clobber**: the temp artifact is exclusively allocated
  in an owned private temp directory next to the destination and published
  with a same-volume hardlink (`os.link`), failing closed if unsupported —
  there is no overwrite fallback. The destination and every sidecar are
  re-checked immediately before the link, so a file racing in between
  validation and publish (e.g. created by another writer) is never
  overwritten and the other writer's bytes are retained;
- the **link is the commit point**. After the link succeeds nothing — not
  even a failed best-effort cleanup — deletes the published artifact or
  anything else in the destination directory. Cleanup only ever removes the
  owned private temp directory and its contents; it never touches the
  published destination, its sidecars, or any other path in the directory;
- the completed snapshot is validated as the authority for the reported
  facts — it is never compared against row counts sampled before the copy
  started (a concurrent committed WAL write would otherwise false-reject a
  valid snapshot);
- paths containing URI metacharacters (spaces, `#`, `%`, ...) are valid —
  the source is encoded with `Path.as_uri()`, never by string concatenation;
- a failed command leaves no partial artifacts behind — only the owned
  private temp directory this call created is removed, and it is never
  left behind.

Limits (read before relying on a backup):
- **Local trusted backups only** — not encrypted, not integrity-signed, not
  a substitute for a real backup or redundancy plan. Keep independent,
  off-machine copies of anything worth keeping.
- **Trusted destination directory** — the destination directory is trusted:
  the command refuses an existing or raced destination and never deletes a
  file outside its owned private temp directory, but it cannot fully
  prevent a shared/adversarial directory from racing it — the no-clobber
  link guarantees an existing destination is never overwritten, not that
  a writer will stop racing. Do not run backups against a directory
  shared with untrusted writers.
- Restoring does **not** make the app use the restored copy automatically.

Launching against the restored copy:
- The backend selects its database via the `MATHMENTOR_DB_PATH` environment
  variable (`src/mathmentor/store.py`). The **verified** path used for the
  DATA-01 restart proof is a direct `uvicorn` invocation with that env var
  set — isolated, never the production stack:

```powershell
$env:MATHMENTOR_DB_PATH = ".scratch\restored.db"
.venv\Scripts\python.exe -m uvicorn mathmentor.api:create_app --host 127.0.0.1 --port 8899
```

- `Launch.ps1` has no dedicated `-DbPath` switch today, and the launcher
  route is **not** a verified path — it has not been exercised in this
  increment. If you choose to use it, set `MATHMENTOR_DB_PATH` yourself and
  stop any running stack first (user approval required; never stop
  unrelated processes), but do not treat it as proven: only the direct
  `uvicorn` route is verified for the DATA-01 restart proof.

## Notes

- `.venv/`, `.scratch/`, `frontend/node_modules/`, `frontend/.next/` and `*.log` are local artifacts, gitignored.
- The script is ASCII-only (no BOM): PowerShell 5.1 reads it safely.
- The frontend can also be started by hand with `cd frontend && npm run start` (serves on 3100).
