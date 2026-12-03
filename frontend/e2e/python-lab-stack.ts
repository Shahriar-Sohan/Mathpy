// Isolated stack helper for the beginner Python labs (PYLAB-01).
//
// Boots a disposable FastAPI backend on a free loopback port with a TEMPORARY
// SQLite database under a unique per-invocation directory in
// <repo>/.scratch/python-lab/acceptance/ — the shared/production
// .scratch/mathmentor.db is never read or written. Cargo (sn.equal_groups)
// is prerequisite-gated behind sn.counting, so the helper grants mastery on
// the disposable database first (checkpoint + confirmation flow, exactly as
// the test suite does) to unlock the cargo lab for the browser tests.
//
// Isolation guarantees:
//   - The per-invocation scratch dir is created with mkdtemp() — never
//     reused, never pre-deleted, and it does not exist before this call.
//   - MATHMENTOR_DB_PATH is set to an ABSOLUTE path inside that owned dir,
//     for both the grant (seeding) and the backend — one owned DB, one path.
//   - The spawn env is verified to point at that owned DB BEFORE anything is
//     launched; if isolation cannot be established, we fail closed.
//   - No files are ever deleted or modified — including the old fixed-location
//     temp-lab.db used by earlier harness versions, or any other scratch file.
//
// Localhost only; no network beyond loopback.
import path from 'node:path';
import fs from 'node:fs';
import net from 'node:net';
import { spawn, spawnSync, type ChildProcess } from 'node:child_process';

export interface PythonLabStack {
  baseUrl: string;
  dbPath: string;
  logPath: string;
  scratchDir: string;
  stop: () => Promise<void>;
}

const GRANT_MASTERY_SCRIPT = `
import sys
from mathmentor.store import Store

class ManualClock:
    def __init__(self, iso): self._iso = iso
    def __call__(self): return self._iso
    def set(self, iso): self._iso = iso

clock = ManualClock('2026-12-02T09:00:00Z')
store = Store(db_path=sys.argv[1], clock=clock)
ckpt = store.start_checkpoint('sn.counting', kind='checkpoint')
keys = store.checkpoint_private(ckpt['id'])
assert keys, 'checkpoint has no private keys'
result = store.submit_checkpoint(ckpt['id'], [q['answer_value'] for q in keys])
assert result.get('passed'), f'checkpoint did not pass: {result}'
clock.set('2026-12-03T09:00:00Z')
ckpt2 = store.start_checkpoint('sn.counting', kind='confirmation')
keys2 = store.checkpoint_private(ckpt2['id'])
assert keys2, 'confirmation has no private keys'
result2 = store.submit_checkpoint(ckpt2['id'], [q['answer_value'] for q in keys2])
assert result2.get('passed'), f'confirmation did not pass: {result2}'
assert store.mastered('sn.counting') is True
print('mastery granted on disposable DB')
`;

function findFreePort(): Promise<number> {
  return new Promise<number>((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const address = srv.address();
      if (address && typeof address === 'object') {
        srv.close(() => resolve(address.port));
      } else {
        reject(new Error('could not resolve free port'));
      }
    });
  });
}

export async function startPythonLabStack(
  projectRoot: string,
  opts: { mastery?: boolean } = {},
): Promise<PythonLabStack> {
  // --- unique per-invocation sandbox (never a pre-existing path) ----------
  const acceptanceRoot = path.resolve(projectRoot, '.scratch', 'python-lab', 'acceptance');
  fs.mkdirSync(acceptanceRoot, { recursive: true });
  const scratchDir = fs.mkdtempSync(path.join(acceptanceRoot, 'run-'));
  const dbPath = path.join(scratchDir, 'lab.db');
  const logPath = path.join(scratchDir, 'uvicorn.log');

  // Fail closed: the DB must be ours, inside the owned per-invocation dir.
  const resolvedDir = path.resolve(scratchDir);
  const resolvedDb = path.resolve(dbPath);
  const expected = path.join(resolvedDir, 'lab.db');
  if (
    !resolvedDir.startsWith(acceptanceRoot + path.sep) ||
    resolvedDb !== expected ||
    !fs.existsSync(resolvedDir)
  ) {
    throw new Error(
      `refusing to start a non-isolated python-lab stack (scratch=${resolvedDir}, db=${resolvedDb})`,
    );
  }

  const python = path.join(projectRoot, '.venv', 'Scripts', 'python.exe');
  if (!fs.existsSync(python)) {
    throw new Error(`venv python not found at ${python}`);
  }
  const srcPath = path.join(projectRoot, 'src');
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    PYTHONPATH: srcPath,
    // Explicit, absolute, owned — identical for seeding and the backend.
    MATHMENTOR_DB_PATH: resolvedDb,
    PYTHONUTF8: '1',
  };

  if (opts.mastery !== false) {
    const grant = spawnSync(python, ['-c', GRANT_MASTERY_SCRIPT, resolvedDb], {
      cwd: projectRoot,
      encoding: 'utf8',
      env: { ...env },
      timeout: 120_000,
    });
    if (grant.error) throw grant.error;
    if (grant.status !== 0) {
      throw new Error(
        `mastery grant failed (status ${grant.status}):\n${grant.stdout}\n${grant.stderr}`,
      );
    }
  }

  const port = await findFreePort();
  const baseUrl = `http://127.0.0.1:${port}`;

  const child: ChildProcess = spawn(
    python,
    [
      '-m',
      'uvicorn',
      'mathmentor.api:create_app',
      '--factory',
      '--host',
      '127.0.0.1',
      '--port',
      String(port),
    ],
    { cwd: projectRoot, env, stdio: ['ignore', 'pipe', 'pipe'] },
  );

  const logs: string[] = [];
  child.stdout?.on('data', (chunk) => logs.push(String(chunk)));
  child.stderr?.on('data', (chunk) => logs.push(String(chunk)));

  const stop = async () => {
    if (child.killed || child.exitCode !== null) return;
    await new Promise<void>((resolve) => {
      const timer = setTimeout(() => {
        try { child.kill('SIGKILL'); } catch { /* ignore */ }
        resolve();
      }, 8000);
      child.once('exit', () => {
        clearTimeout(timer);
        resolve();
      });
      try { child.kill('SIGTERM'); } catch { /* ignore */ }
    });
  };

  // Wait for the health endpoint (bounded).
  const deadline = Date.now() + 90_000;
  let healthy = false;
  let lastErr = '';
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${baseUrl}/api/health`, { cache: 'no-store' });
      if (res.ok) {
        healthy = true;
        break;
      }
      lastErr = `health returned ${res.status}`;
    } catch (err) {
      lastErr = String(err);
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  if (!healthy) {
    await stop();
    const tail = logs.slice(-40).join('');
    throw new Error(
      `isolated python-lab stack did not become healthy: ${lastErr}\n--- backend logs ---\n${tail}`,
    );
  }

  fs.writeFileSync(logPath, logs.join(''));

  return {
    baseUrl,
    dbPath: resolvedDb,
    logPath,
    scratchDir: resolvedDir,
    stop,
  };
}
