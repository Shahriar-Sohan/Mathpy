# Python Labs (PYLAB-01)

An offline, beginner-first visual maths lab built on the MathMentor backend. Each lab is an
**editable Python program** that runs against a **bounded, non-executing AST interpreter** —
never the real CPython — and its visual result (a number line / rows of dots) is rendered
from the actual trace the interpreter produced. Nothing is written to the store and no
mastery is granted.

## The two labs

| Skill | Lab | Teaching idea |
| --- | --- | --- |
| `sn.counting` | **Rover trail** | A rover moves one step per loop iteration — `range(5)` iterates `i` over 0..4 (not 1..5), so `1 + 1 + 1 + 1 + 1 = 5`. |
| `sn.equal_groups` | **Cargo rows** | Equal groups of items: `parts = 4`, `range(3)` → 3 rows of 4. Repeated addition (`4 + 4 + 4 = 12`) is the meaning of multiplication (`3 × 4 = 12`). |

Both labs share the same UI shell: a **"Your program"** card (editable code, Run / Step /
Reset), a **"What the program does"** card (visual + meta + per-event trace table + output),
a **prediction** box (your own sketch; never sent to the server, never counts as mastery),
and a **teaching-subset** badge.

## Teaching subset (a small teaching tool, not a general interpreter)

The editor accepts a small, deliberately-restricted subset — not standard Python in the sense
that no file access, import, division, attributes, or other built-ins exist. It is a teaching
tool for **repeated addition and counting**, built around the rover/cargo labs:

- **Assignments**: `name = whole_number` (plain variable, no attribute or subscript targets).
- **One bounded loop**: `for i in range(n):` — one loop at a time, over a bounded `range`
  (`MAX_RANGE = 100`). No nested loops.
- **Whole numbers** only (`MAX_INT_MAGNITUDE = 10_000`): integers with no decimals or floats.
- **Arithmetic**: `+` `-` `*` only — no division, no exponents, no floats.
- **Calls**: `print(value)` and `move(steps)` — the two lab primitives. `move()` is a **lab command, not a Python built-in**: it is the only way to move the rover (or to build a row of items).
- **Output**: at most `MAX_OUTPUT_LINES = 20` printed lines; each line is a whole number.
- **Source**: at most `MAX_SOURCE_CHARS = 600` characters; at most `MAX_LOOP_ITERATIONS = 50`
  iterations per run; at most `MAX_TRACE_EVENTS = 120` trace events; at most `MAX_VARIABLES = 20`
  variables; at most `MAX_RANGE = 100` in a single range bound.

### Signed moves (rover) — net displacement, not distance

A positive `move(steps)` moves the rover **right** and a negative one moves it **left**. The moves add
up to a **net displacement** — the rover's final position — and that is *not* the total distance
travelled. For example, `move(3)` followed by `move(-1)` puts the rover at position **+2** after the
rover travelled 4 units (|3| + |-1|). The starter program prints `step` and `i` after the loop;
when the loop runs zero times, `i` is never assigned (see the footer of the lab page).

### What is rejected (a clear error, not a crash)

`import` / `eval` / `exec` / attributes / subscripts / f-strings / nested loops / unknown
calls / non-whole-number arguments / out-of-range bounds / too-long source / output overflow
all return a recoverable error with a line number instead of executing anything.

`print(range(...))` and `print(move(...))` are rejected (`move()` is not a printable expression).
The interpreter **never** calls `eval`, `exec`, `compile`, or `import` of user code.

## Endpoints

All endpoints are prerequisite-gated by the same rule the lessons use. The two labs are:

| Method | Path | Gate |
| --- | --- | --- |
| GET | `/api/labs/python/{skill_id}` | 403 for pending/locked skills; 404 for unknown skills |
| GET | `/api/labs/python/{skill_id}/assets/{filename}` | same as above; whitelist: `lab.css`, `lab.js`, `rover.js`, `cargo.js` |
| POST | `/api/labs/python/{skill_id}/run` | same; 422 for a missing/non-string `source` |

`sn.counting` is the first playable skill (no prerequisites); `sn.equal_groups` requires
`sn.counting` to be mastered (otherwise the page, the assets, and the run endpoint all return 403).

The POST body is `{"source": "..."}`. The response shape:

```json
{
  "ok": true,
  "slug": "rover",
  "error": null,
  "steps": [{"tick": 1, "kind": "assign", "line": 1, "variables": {"step": 1}}, ...],
  "final": {"position": 5, "iterations": 5, "output": ["1", "4"], "variables": {"step": 1, "i": 4}},
  "limits": {"max_range": 100, "max_loop_iterations": 50, "max_output_lines": 20, "max_source_chars": 600, "max_trace_events": 120, "max_variables": 20, "max_int_magnitude": 10000}
}
```

The response is **read-only** — nothing is written to the store and no mastery is granted by
using a lab. The prediction box is frontend scratch state; it is never sent to the server.

## Files

| Path | Role |
| --- | --- |
| `src/mathmentor/python_lab.py` | Bounded AST interpreter + `LABS` registry (`sn.counting`, `sn.equal_groups`) |
| `src/mathmentor/api.py` | GET/POST endpoints (prerequisite-gated) |
| `src/mathmentor/lab_assets/{rover,cargo}.html` | Lab shells — teaching content, badges, footers |
| `src/mathmentor/lab_assets/{rover,cargo}.js` | Visual renderers (SVG), driven by the trace; signed labels, bounded ticks, capped dots |
| `src/mathmentor/lab_assets/lab.js` | Shared shell logic (Run / Step / Reset / prediction / trace table) |
| `src/mathmentor/lab_assets/lab.css` | Shared visual design (responsive, accessible, reduced-motion) |
| `tests/test_python_lab.py` | Deterministic tests: limits, zero loops, per-line trace, API gates |
| `frontend/app/page.tsx` | Small "Python lab →" links in LessonView + SkillCard |

## Launching

No build is needed. Serve the FastAPI backend in a fresh, unique throwaway sandbox — one
unique directory per launch, a free loopback port, no overwrite. **The default
`.scratch/mathmentor.db` (used when `MATHMENTOR_DB_PATH` is unset) is NOT a disposable
sandbox — it is the local learner database. Never point it at an untrusted directory, and
never delete or rewrite it from a test script.** Launch (PowerShell):

```powershell
# Launch the labs in a unique throwaway sandbox — no fixed dir, no fixed port.
$Repo = 'F:\MathMentor'
$LaunchRoot = Join-Path $Repo '.scratch\python-lab'
New-Item -ItemType Directory -Path $LaunchRoot -Force | Out-Null
$Sandbox = Join-Path $LaunchRoot "launch-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $Sandbox -ErrorAction Stop | Out-Null   # fail closed if it exists
$DbPath = Join-Path $Sandbox 'lab.db'                 # explicit absolute DB, owned by this launch
$Python = Join-Path $Repo '.venv\Scripts\python.exe'   # explicit absolute interpreter
$Src = Join-Path $Repo 'src'

$Listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
$Listener.Start()
$Port = $Listener.LocalEndpoint.Port
$Listener.Stop()                                       # free loopback port — never a fixed one

$OldDb = $env:MATHMENTOR_DB_PATH
$OldPy = $env:PYTHONPATH
try {
  $env:MATHMENTOR_DB_PATH = $DbPath
  $env:PYTHONPATH = $Src
  $Proc = Start-Process -FilePath $Python -ArgumentList '-m','uvicorn','mathmentor.api:create_app','--factory','--host','127.0.0.1','--port',$Port -WorkingDirectory $Repo -PassThru
  $Healthy = $false
  for ($T = 0; $T -lt 90; $T++) {
    try {
      $Resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/labs/python/sn.counting" -UseBasicParsing -TimeoutSec 2
      if ($Resp.StatusCode -eq 200) { $Healthy = $true; break }
    } catch { Start-Sleep -Seconds 1 }
  }
} finally {
  # Restore this shell's environment (the server inherited the sandboxed env at spawn).
  if ($null -eq $OldDb) { Remove-Item Env:MATHMENTOR_DB_PATH -ErrorAction SilentlyContinue } else { $env:MATHMENTOR_DB_PATH = $OldDb }
  if ($null -eq $OldPy) { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue } else { $env:PYTHONPATH = $OldPy }
}
if (-not $Healthy) { Write-Error "lab server not healthy; stop PID $($Proc.Id) and re-check"; exit 1 }
Write-Host "Lab URL:  http://127.0.0.1:$Port/api/labs/python/sn.counting"
Write-Host "Sandbox:  $Sandbox"
Write-Host "DB:       $DbPath"
Write-Host "PID:      $($Proc.Id)   stop with: Stop-Process -Id $($Proc.Id)"
```

Then open the printed **Lab URL** in a browser. No Next.js build, no network, no external
assets — the lab renders entirely from the loopback backend. The `--factory` flag tells
uvicorn to call `create_app` as the app factory. Stop the server with the printed
`Stop-Process` line (or `Ctrl+C` if launched in the foreground); the sandbox directory and
its database are left untouched for inspection, never overwritten.

If you also run the full app, the frontend can proxy the labs through Next's rewrite
(`/api/:path*` → backend); the lab page link is served same-origin.

## Isolated test harness

`frontend/e2e/python-lab-stack.ts` (used by `frontend/e2e/python-lab.spec.ts`) boots a
disposable backend on a free loopback port with a **unique per-invocation** scratch
directory and SQLite database under `.scratch/python-lab/acceptance/`. The shared/default
DB is never touched. The earlier harness version used a fixed
`.scratch/python-lab/review/temp-lab.db` **and did not set `MATHMENTOR_DB_PATH` at all**,
so it silently served the shared/production DB (all lab gates behaved as default; the
cargo lab returned 403). **Impact of that earlier run is unverified — do not claim it was
read-only or harmless; treat that period as unverifiable.** The current helper:

- allocates a fresh unique directory via `mkdtemp` (never a pre-existing path);
- sets an explicit absolute `MATHMENTOR_DB_PATH` for both seeding and the backend;
- fails closed before spawning if the DB path is not isolated;
- writes only owned files inside its own per-invocation directory; it never removes or modifies any file outside it — including the old fixed-location `temp-lab.db`.

## Verifying (deterministic)

```bash
cd F:/MathMentor
.venv/Scripts/python -m pytest tests/test_python_lab.py -q
```

This runs the interpreter contract (limits, zero-iteration loops, per-line trace, bad-code
recovery) and the route gates (403 for pending/locked, 404 for unknown, 200 read-only for
eligible). The full test suite is run with the same command set as the rest of the project.

## Browser check

- Open the lab in a browser (see launch above). Confirm the page loads with no network requests to external hosts.
- **Step starts from the beginning**: press Step on a loaded page — the program runs and
  reveals the first event (`Events shown: 1 of N`). Each press reveals one event;
  the meta line, trace table, visual and output track the revealed prefix — never the
  final answer.
- **Run** reveals every event (`Events shown: N of N`). Once fully revealed, the prediction
  **Check** button becomes enabled.
- **Replay**: after a full run, pressing Step rewinds to the first event (`1 of N`) and
  walking forward again is available. (There is no separate Replay button.)
- **Edits invalidate**: editing the code clears the rendered program, trace, meta, visual and
  output; a re-run starts fresh.
- Edit the starter — e.g. `step = 2` — press Run, and confirm the trail, the meta line and
  the output all reflect the **edited** program (not the starter).
- Try `range(0)` in the starter — the loop runs zero times: the loop body (the lines indented under the `for`) is skipped, `i` is never assigned, the rover stays at position 0, and no moves happen. The statements after the loop still run once: `print(step)` prints `1`, but `print(i)` stops the program with `undefined variable 'i'`.
- For a runnable zero-iteration program, remove `print(i)` (anything that reads `i`) — e.g. the short example in the lab footer (`step = 2`; `for i in range(0): move(step)`; `print(step)`) — which prints `2` and ends at position 0.
- Negative and out-and-back positions (e.g. `move(6)`; `move(-4)`; `move(-3)`) stay visible:
  the number line covers both extremes, ticks stay bounded (~20), and every mark carries
  an exact label. Cargo rows never claim multiplication that isn't justified — unequal or
  negative rows show repeated addition only. Dots are capped (<= 18 per row) with an exact
  aggregate badge when more exist.
- Locked cargo (`sn.equal_groups`) returns 403 from the page and the run endpoint until
  `sn.counting` is mastered (use a disposable DB, never the shared one).

## Known limitations

- The visual is a **single-page render of the local trace** — no persistence, no history, no
  telemetry. Refreshing the page resets the editor to the starter.
- Step reveals the trace **one event at a time** in the current page — a long program is
  simply stepped through; there is no timed animation. (Replay on a finished run is the
  same Step path, not a separate control.)
- Prediction is local-only; there is no record of past predictions.
- The interpreter is a teaching subset, not a general Python implementation. It intentionally
  rejects far more than it accepts.
- No screenshots are emitted by the server; verification is by HTTP status + page content +
  trace payload, not by pixel checks.
