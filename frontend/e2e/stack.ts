// Isolated test stack helper for Edge e2e tests.
//
// Boots an isolated FastAPI backend (temp SQLite in <repo>/.scratch/e2e-*) and a
// Next.js frontend, on free loopback ports, with the frontend built in a temp
// directory pinned to the isolated backend origin (rewrites are baked at build
// time). The shared production .next build is never touched, so the running
// production frontend is never disturbed by tests.

import { spawn, spawnSync, type ChildProcess } from 'node:child_process';
import net from 'node:net';
import fs from 'node:fs';
import path from 'node:path';

export interface IsolatedStack {
  baseUrl: string;
  backendUrl: string;
  dbPath: string;
  projectRoot: string;
  frontendDir: string;
  python: string;
  stop: () => Promise<void>;
  getCheckpointAnswers: (skillId: string) => string[] | null;
  setReviewDueToday: (skillId: string, today: string) => void;
  getCurrentReviewAttemptAnswer: () => string | null;
  getCurrentExitAnswer: () => string | null;
  getCurrentRetryAnswer: () => string | null;
  getCurrentDiagnosticAnswer: () => string | null;
  getDiagnosticRunState: () => { status: string | null; count: number | null; correct: number | null };
  getDiagnosticRowCount: () => number;
}

const PYTHON = path.join('.venv', 'Scripts', 'python.exe');
const FRONTEND_FILES = ['app', 'components', 'lib', 'next.config.js', 'package.json', 'next-env.d.ts', 'tsconfig.json'];

async function findFreePort(): Promise<number> {
  return new Promise<number>((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.listen(0, '127.0.0.1', () => {
      const address = srv.address();
      if (address && typeof address === 'object') {
        srv.close(() => resolve(address.port));
      } else {
        reject(new Error('could not resolve free port'));
      }
    });
    srv.on('error', reject);
  });
}

function readString(err: Buffer | string): string {
  return err instanceof Buffer ? err.toString('utf8') : String(err);
}

async function waitFor(url: string, timeoutMs: number, label: string): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let lastErr = '';
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url, { cache: 'no-store' });
      if (res.ok) return;
      lastErr = `HTTP ${res.status}`;
    } catch (e) {
      lastErr = e instanceof Error ? e.message : String(e);
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`${label} did not become ready at ${url} within ${timeoutMs}ms (last: ${lastErr})`);
}

function prepareFrontendDir(tempDir: string, frontendDir: string): void {
  // copy small frontend sources into the temp dir
  for (const name of FRONTEND_FILES) {
    const src = path.join(frontendDir, name);
    const dst = path.join(tempDir, name);
    fs.cpSync(src, dst, { recursive: true });
  }
  // node_modules is huge — junction it (Windows) instead of copying
  fs.symlinkSync(path.join(frontendDir, 'node_modules'), path.join(tempDir, 'node_modules'), 'junction');
}

export async function startIsolatedStack(frontendDir: string, projectRoot: string): Promise<IsolatedStack> {
  const frontendNode = process.execPath;
  const python = path.join(projectRoot, PYTHON);
  const nextCli = path.join(frontendDir, 'node_modules', 'next', 'dist', 'bin', 'next');
  const scratch = path.join(projectRoot, '.scratch');
  const dir = fs.mkdtempSync(path.join(scratch, 'e2e-'));
  const tempFrontend = path.join(dir, 'frontend');
  const dbPath = path.join(dir, 'test.db');
  fs.mkdirSync(tempFrontend);

  const backendPort = await findFreePort();
  const frontendPort = await findFreePort();
  const backendUrl = `http://127.0.0.1:${backendPort}`;
  const frontendUrl = `http://127.0.0.1:${frontendPort}`;

  const children: ChildProcess[] = [];
  let failed: string | null = null;
  let stopped = false;

  const cleanup = async () => {
    if (stopped) return;
    stopped = true;
    for (const c of children) {
      try { c.kill('SIGTERM'); } catch { /* best effort */ }
    }
    await new Promise((r) => setTimeout(r, 750));
    for (const c of children) {
      try { c.kill('SIGKILL'); } catch { /* best effort */ }
    }
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch { /* best effort */ }
  };

  try {
    prepareFrontendDir(tempFrontend, frontendDir);

    const build = spawnSync(frontendNode, [nextCli, 'build'], {
      cwd: tempFrontend,
      env: { ...process.env, MATHMENTOR_BACKEND_ORIGIN: backendUrl, NEXT_TELEMETRY_DISABLED: '1' },
      encoding: 'utf8',
      maxBuffer: 64 * 1024 * 1024,
    });
    if (build.status !== 0) {
      const tail = `${readString(build.stdout ?? '')}\n${readString(build.stderr ?? '')}`.split('\n').slice(-40).join('\n');
      throw new Error(`next build (isolated origin) failed:\n${tail}`);
    }

    const backend = spawn(python, [
      '-m', 'uvicorn', 'mathmentor.api:create_app', '--factory',
      '--host', '127.0.0.1', '--port', String(backendPort),
    ], {
      cwd: projectRoot,
      env: {
        ...process.env,
        PYTHONPATH: path.join(projectRoot, 'src'),
        MATHMENTOR_DB_PATH: dbPath,
        PYTHONUTF8: '1',
      },
      stdio: 'ignore',
    });
    children.push(backend);

    const frontend = spawn(frontendNode, [nextCli, 'start', '-p', String(frontendPort), '-H', '127.0.0.1'], {
      cwd: tempFrontend,
      env: { ...process.env, MATHMENTOR_BACKEND_ORIGIN: backendUrl, NEXT_TELEMETRY_DISABLED: '1' },
      stdio: 'ignore',
    });
    children.push(frontend);

    await waitFor(`${backendUrl}/api/health`, 90_000, 'backend');
    await waitFor(`${frontendUrl}/`, 60_000, 'frontend');
    await waitFor(`${frontendUrl}/api/health`, 30_000, 'frontend proxy');
  } catch (e) {
    failed = readString(e instanceof Error ? e.stack ?? e.message : String(e));
    await cleanup();
    throw new Error(failed ?? 'isolated stack failed to start');
  }

  const callPython = (script: string): string | null => {
    const out = spawnSync(python, ['-c', script], { cwd: projectRoot, encoding: 'utf8' });
    if (out.error || out.status !== 0) return null;
    return (out.stdout ?? '').trim();
  };

  return {
    baseUrl: frontendUrl,
    backendUrl,
    dbPath,
    projectRoot,
    frontendDir,
    python,
    stop: async () => { await cleanup(); },
    getCheckpointAnswers: (skillId: string): string[] | null => {
      const script = `
import sqlite3, json
conn = sqlite3.connect(${JSON.stringify(dbPath)})
row = conn.execute(
  "SELECT id FROM checkpoints WHERE skill_id = ? AND status = 'in_progress' ORDER BY created_at DESC LIMIT 1",
  (${JSON.stringify(skillId)},),
).fetchone()
if row is None:
  print('null')
else:
  rows = conn.execute(
    "SELECT answer_value FROM checkpoint_questions WHERE checkpoint_id = ? ORDER BY position",
    (row[0],),
  ).fetchall()
  print(json.dumps([r[0] for r in rows]))
`;
      const raw = callPython(script);
      if (!raw) return null;
      try { const v = JSON.parse(raw); return Array.isArray(v) ? (v as string[]) : null; } catch { return null; }
    },
    setReviewDueToday: (skillId: string, today: string): void => {
      const script = `
import sqlite3
conn = sqlite3.connect(${JSON.stringify(dbPath)})
conn.execute("UPDATE review_schedules SET due_date = ? WHERE skill_id = ?",
             (${JSON.stringify(today)}, ${JSON.stringify(skillId)}))
conn.commit()
`;
      callPython(script);
    },
    getCurrentDiagnosticAnswer: (): string | null => {
      const script = [
        'import sqlite3, json',
        'conn = sqlite3.connect(' + JSON.stringify(dbPath) + ')',
        'row = conn.execute("SELECT id FROM diagnostic_runs ORDER BY rowid DESC LIMIT 1").fetchone()',
        'if row is None:',
        "  print('null')",
        'else:',
        '  r = conn.execute("SELECT answer_value FROM diagnostic_questions WHERE run_id = ? AND correct IS NULL ORDER BY position LIMIT 1", (row[0],)).fetchone()',
        '  print(json.dumps(r[0] if r else None))',
      ].join(String.fromCharCode(10));
      const raw = callPython(script);
      if (!raw) return null;
      try { return (JSON.parse(raw) as string | null) ?? null; } catch { return null; }
    },
    getDiagnosticRunState: (): { status: string | null; count: number | null; correct: number | null } => {
      const script = [
        'import sqlite3, json',
        'conn = sqlite3.connect(' + JSON.stringify(dbPath) + ')',
        'row = conn.execute("SELECT id, status FROM diagnostic_runs ORDER BY rowid DESC LIMIT 1").fetchone()',
        'if row is None:',
        "  print(json.dumps({'status': None, 'count': None, 'correct': None}))",
        'else:',
        '  rows = conn.execute("SELECT correct FROM diagnostic_questions WHERE run_id = ?", (row[0],)).fetchall()',
        "  print(json.dumps({'status': row[1], 'count': len(rows), 'correct': sum(1 for r in rows if r[0] == 1)}))",
      ].join(String.fromCharCode(10));
      const raw = callPython(script);
      if (!raw) return { status: null, count: null, correct: null };
      try {
        const v = JSON.parse(raw) as { status: string | null; count: number | null; correct: number | null };
        return { status: v.status, count: v.count, correct: v.correct };
      } catch {
        return { status: null, count: null, correct: null };
      }
    },
    getDiagnosticRowCount: (): number => {
      const script = [
        'import sqlite3',
        'conn = sqlite3.connect(' + JSON.stringify(dbPath) + ')',
        'row = conn.execute("SELECT COUNT(*) FROM diagnostic_runs").fetchone()',
        'print(int(row[0]))',
      ].join(String.fromCharCode(10));
      const raw = callPython(script);
      if (!raw) return 0;
      try { return Number.parseInt(raw, 10) || 0; } catch { return 0; }
    },
    getCurrentReviewAttemptAnswer: (): string | null => {
      const script = `
import sqlite3, json
row = sqlite3.connect(${JSON.stringify(dbPath)}).execute(
  "SELECT answer_value FROM attempts WHERE attempt_kind = 'review' AND status = 'in_progress' ORDER BY created_at DESC LIMIT 1"
).fetchone()
print(json.dumps(row[0] if row else None))
`;
      const raw = callPython(script);
      if (!raw) return null;
      try { return (JSON.parse(raw) as string | null) ?? null; } catch { return null; }
    },
    getCurrentExitAnswer: (): string | null => {
      const script = `
import sqlite3, json
row = sqlite3.connect(${JSON.stringify(dbPath)}).execute(
  "SELECT answer_value FROM session_exit_questions WHERE session_id = (SELECT id FROM study_sessions ORDER BY rowid DESC LIMIT 1) LIMIT 1"
).fetchone()
print(json.dumps(row[0] if row else None))
`;
      const raw = callPython(script);
      if (!raw) return null;
      try { return (JSON.parse(raw) as string | null) ?? null; } catch { return null; }
    },
    getCurrentRetryAnswer: (): string | null => {
      // The fresh retry is a normal practice attempt — its private answer only
      // ever lives in this temp DB; the browser never sees it.
      const script = `
import sqlite3, json
row = sqlite3.connect(${JSON.stringify(dbPath)}).execute(
  "SELECT answer_value FROM attempts WHERE attempt_kind = 'practice' AND status = 'in_progress' ORDER BY created_at DESC LIMIT 1"
).fetchone()
print(json.dumps(row[0] if row else None))
`;
      const raw = callPython(script);
      if (!raw) return null;
      try { return (JSON.parse(raw) as string | null) ?? null; } catch { return null; }
    },
  };
}
