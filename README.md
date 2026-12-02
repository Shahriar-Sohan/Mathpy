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

## Notes

- `.venv/`, `.scratch/`, `frontend/node_modules/`, `frontend/.next/` and `*.log` are local artifacts, gitignored.
- The script is ASCII-only (no BOM): PowerShell 5.1 reads it safely.
- The frontend can also be started by hand with `cd frontend && npm run start` (serves on 3100).
