// Integrated keyboard journey for the first learner-facing timed mock journey.
// Runs on the isolated temporary SQLite stack (temp dir under <repo>/.scratch,
// free loopback ports, frontend rebuilt in the temp dir pinned to the isolated
// backend origin) — the shared production .next build and the running
// production stack are NEVER touched. The tests never read or write the live
// learner database.
//
// Journey (keyboard, desktop 1280):
//   Today -> Timed practice link -> discover (landing) -> start -> save Q1 ->
//   reload (restore server drafts) -> save Q2 -> unanswered Q3 -> finish
//   confirmation -> result -> history -> Back to Today
// The mobile (390) scenario asserts bounds/headings/labels and screenshots.
// Evidence (DOM snapshots + screenshots) lands under
// <repo>/.scratch/exam-ui/mock-exam-journey-2026-12-03-r2/ — ignored by git.
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');
const EVIDENCE_DIR = path.resolve(projectRoot, '.scratch', 'exam-ui', 'mock-exam-journey-2026-12-03-r2');

let stack: IsolatedStack;

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

// --- evidence helpers ─────────────────────────────────────────────────────────

interface DomEvidence {
  url: string;
  title: string;
  innerWidth: number;
  innerHeight: number;
  scrollWidth: number;
  headings: { tag: string; text: string }[];
  labels: string[];
  buttons: string[];
  links: { text: string; href: string }[];
  dialogs: number;
  statusRegions: string[];
  focusedElement: string;
}

function ensureEvidenceDir(): void {
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
}

async function collectEvidence(page: Page): Promise<DomEvidence> {
  return page.evaluate(() => {
    const q = <T extends HTMLElement>(sel: string): T[] => Array.from(document.querySelectorAll<T>(sel));
    return {
      url: location.href,
      title: document.title,
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
      scrollWidth: document.documentElement.scrollWidth,
      headings: q('h1, h2, h3').map((h) => ({ tag: h.tagName, text: h.textContent?.trim() ?? '' })).filter((h) => h.text),
      labels: q('label').map((l) => l.textContent?.trim() ?? '').filter(Boolean),
      buttons: q('button').map((b) => b.textContent?.trim() ?? '').filter(Boolean),
      links: q('a').map((a) => ({ text: a.textContent?.trim() ?? '', href: a.getAttribute('href') ?? '' })).filter((l) => l.text),
      dialogs: q('[role="dialog"], [role="alertdialog"]').length,
      statusRegions: q('[role="status"]').map((n) => n.textContent?.trim() ?? '').filter(Boolean),
      focusedElement: document.activeElement ? `${document.activeElement.tagName}:${(document.activeElement.textContent?.trim() ?? '').slice(0, 80)}` : '(none)',
    };
  });
}

async function captureEvidence(page: Page, name: string): Promise<DomEvidence> {
  ensureEvidenceDir();
  await page.screenshot({ path: path.join(EVIDENCE_DIR, `${name}.png`), fullPage: true });
  const evidence = await collectEvidence(page);
  fs.writeFileSync(path.join(EVIDENCE_DIR, `${name}.json`), JSON.stringify(evidence, null, 2));
  return evidence;
}

type HttpRecord = { method: string; url: string; status: number };

interface ConsoleError {
  text: string;
  url: string;
}

/** Benign noise: the favicon (absent) and the legitimately-empty active-sitting 404. */
function isBenignConsoleError(err: ConsoleError): boolean {
  if (err.url.includes('favicon')) return true;
  if (err.url.includes('/api/mock/sessions/active')) return true;
  return false;
}

function attachHttpLog(page: Page, log: HttpRecord[]) {
  page.on('response', (res) => {
    log.push({ method: res.request().method(), url: res.url(), status: res.status() });
  });
}

function attachSideEffects(page: Page, side: { consoleErrors: ConsoleError[]; pageErrors: string[]; external: string[] }) {
  page.on('console', (msg) => {
    if (msg.type() !== 'error') return;
    side.consoleErrors.push({ text: msg.text(), url: msg.location()?.url ?? '' });
  });
  page.on('pageerror', (err) => side.pageErrors.push(String(err)));
  page.on('request', (req) => {
    try {
      const u = new URL(req.url());
      if (u.hostname !== '127.0.0.1' && u.hostname !== 'localhost') side.external.push(u.href);
    } catch { /* non-URL request — ignore */ }
  });
}

async function focusByTab(page: Page, selector: string, maxTabs = 120): Promise<void> {
  for (let i = 0; i < maxTabs; i++) {
    const focused = await page.evaluate((sel) => {
      const el = document.activeElement;
      return el ? el.matches(sel) : false;
    }, selector);
    if (focused) return;
    await page.keyboard.press('Tab');
  }
  throw new Error(`tabbed past ${selector} after ${maxTabs} presses`);
}

async function focusByTabText(page: Page, text: string, maxTabs = 120): Promise<void> {
  for (let i = 0; i < maxTabs; i++) {
    const focused = await page.evaluate((t) => {
      const el = document.activeElement;
      return !!el && el.tagName === 'BUTTON' && (el.textContent ?? '').trim().includes(t);
    }, text);
    if (focused) return;
    await page.keyboard.press('Tab');
  }
  throw new Error(`tabbed past button containing ${JSON.stringify(text)} after ${maxTabs} presses`);
}

async function focusByTabId(page: Page, id: string, maxTabs = 120): Promise<void> {
  for (let i = 0; i < maxTabs; i++) {
    const focused = await page.evaluate((i) => (document.activeElement as HTMLElement | null)?.id === i, id);
    if (focused) return;
    await page.keyboard.press('Tab');
  }
  throw new Error(`tabbed past #${id} after ${maxTabs} presses`);
}

// --- the desktop keyboard journey ─────────────────────────────────────────────

test('desktop: keyboard journey — Today → discover → save → refresh → finish → history → result', async ({ page }) => {
  test.setTimeout(180_000);
  const httpLog: HttpRecord[] = [];
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachHttpLog(page, httpLog);
  attachSideEffects(page, side);

  await page.setViewportSize({ width: 1280, height: 800 });

  // --- Today view: secondary Timed practice link, Continue Learning stays primary
  await page.goto(stack.baseUrl, { waitUntil: 'domcontentloaded' });
  await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60_000 });
  const todayHeading = page.getByRole('heading', { name: 'Today', level: 2 });
  await expect(todayHeading).toBeVisible();

  const continueLearning = page.getByRole('button', { name: /Continue Learning/i });
  await expect(continueLearning).toBeVisible();
  const continueCard = page.locator('.card').filter({ has: continueLearning });
  const timedPractice = continueCard.getByRole('link', { name: /Timed practice/i });
  await expect(timedPractice).toBeVisible();
  await expect(timedPractice).toHaveAttribute('href', '/exams');

  // --- Today → discover (keyboard)
  await focusByTab(page, 'a[href="/exams"]');
  await page.keyboard.press('Enter');
  await page.waitForURL(/\/exams$/);

  const h1 = page.getByRole('heading', { name: 'Timed practice', level: 1 });
  await expect(h1).toBeVisible();
  await expect(page.getByRole('link', { name: /Back to Today/i }).first()).toBeVisible();

  // Landing: title / questions / duration / disclosure / partial-syllabus, Start
  await expect(page.getByRole('heading', { name: 'Counting starter: local practice', level: 2 })).toBeVisible();
  await expect(page.getByText(/3 questions/)).toBeVisible();
  await expect(page.getByText(/5 min/)).toBeVisible();
  await expect(page.getByText(/not an official paper/i)).toBeVisible();
  await expect(page.getByText(/partial-syllabus practice/i)).toBeVisible();

  // Past results: honest empty state (nothing finished yet)
  await expect(page.getByText(/No past results yet/)).toBeVisible();

  await captureEvidence(page, '01-landing');

  // --- Start the sitting (keyboard)
  await focusByTabText(page, 'Start');
  await page.keyboard.press('Enter');

  // Active view: numbered questions, timer from the server, per-question Save
  await expect(page.getByRole('heading', { name: 'Counting starter: local practice', level: 2 })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('timer')).toBeVisible();
  const orderedQuestions = page.getByText(/Question [1-3] of 3/);
  await expect(orderedQuestions).toHaveCount(3, { timeout: 20_000 });

  const q1 = page.locator('li').filter({ has: page.getByLabel('Answer to question 1') });
  const q2 = page.locator('li').filter({ has: page.getByLabel('Answer to question 2') });
  const q3 = page.locator('li').filter({ has: page.getByLabel('Answer to question 3') });

  // Save Q1 (keyboard only): Tab to the input, type, Tab to Save, Enter.
  await focusByTabId(page, 'q-1');
  await page.keyboard.type('999');
  await focusByTabText(page, 'Save answer');
  await page.keyboard.press('Enter');
  await expect(q1.getByRole('status')).toContainText('Saved', { timeout: 20_000 });

  // Reload — server drafts must restore
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60_000 });
  await expect(page.getByLabel('Answer to question 1')).toHaveValue('999', { timeout: 20_000 });
  await expect(q1.getByRole('status')).toContainText('Saved');

  // Save Q2 — a non-numeric answer is graded as unverified by the server
  await focusByTabId(page, 'q-2');
  await page.keyboard.type('hello');
  await focusByTabText(page, 'Save answer');
  await page.keyboard.press('Enter');
  await expect(q2.getByRole('status')).toContainText('Saved', { timeout: 20_000 });

  // Leave Q3 blank on purpose
  await expect(q3.getByLabel('Answer to question 3')).toHaveValue('');

  // Voluntary finish: confirmation summarises saved vs blank
  await focusByTabText(page, 'Finish exam');
  await page.keyboard.press('Enter');

  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Saved answers');
  await expect(dialog).toContainText('Blank questions');
  await expect(dialog).toContainText('Unsaved edits');
  // The dialog steals focus (Cancel is focused, least-destructive default)
  await expect(dialog.getByRole('button', { name: /Cancel/i })).toBeFocused();

  await captureEvidence(page, '02-finish-confirm');

  // Save & finish from the keyboard
  await focusByTabText(page, 'Save & finish');
  await page.keyboard.press('Enter');

  // Result page
  await expect(page.getByRole('heading', { name: /Timed practice — result/i, level: 1 })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/Submitted/i).first()).toBeVisible();
  await expect(page.getByText(/0\/3 marks/i)).toBeVisible();
  await expect(page.getByText(/Q1/i).first()).toBeVisible();
  await expect(page.getByText(/incorrect/i).first()).toBeVisible();
  await expect(page.getByText(/unverified/i).first()).toBeVisible();
  await expect(page.getByText(/unanswered/i).first()).toBeVisible();

  // Explicit separation: unanswered and unverified are distinct blocks
  await expect(page.getByText(/question 3/i)).toBeVisible();
  await expect(page.getByText(/question 2/i)).toBeVisible();
  await expect(page.getByText(/mark not counted/i)).toBeVisible();

  await captureEvidence(page, '03-result');

  // --- history: back to the landing view
  await page.getByRole('button', { name: /Back to timed practice/i }).click();
  await expect(page.getByRole('heading', { name: 'Timed practice', level: 1 })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/Past results/i)).toBeVisible();
  await expect(page.getByText(/0\/3/)).toBeVisible();
  await expect(page.getByText(/unverified: 1/i)).toBeVisible();
  await expect(page.getByText(/submitted/i).first()).toBeVisible();

  // "Load older" is honestly absent with a single archived result
  await expect(page.getByRole('button', { name: /Load older/i })).toHaveCount(0);

  await captureEvidence(page, '04-landing-history');

  // Live here — nothing went external and nothing threw
  expect(side.external).toEqual([]);
  expect(side.pageErrors).toEqual([]);
  expect(side.consoleErrors.filter((e) => !isBenignConsoleError(e))).toEqual([]);

  // HTTP results captured for this journey
  const start = httpLog.filter((r) => r.method === 'POST' && r.url.includes('/api/mock/sessions') && !r.url.includes('/answers/') && !r.url.includes('/finish') && !r.url.includes('/result'));
  expect(start.some((r) => r.status === 201)).toBe(true);
  const saves = httpLog.filter((r) => r.method === 'PUT' && r.url.includes('/api/mock/sessions/') && r.url.includes('/answers/'));
  expect(saves.length).toBeGreaterThanOrEqual(2);
  expect(saves.every((r) => r.status === 200)).toBe(true);
  const finish = httpLog.filter((r) => r.method === 'POST' && r.url.includes('/finish'));
  expect(finish.length).toBe(1);
  expect(finish[0].status).toBe(200);
  const historyReads = httpLog.filter((r) => r.method === 'GET' && r.url.includes('/api/mock/history'));
  expect(historyReads.some((r) => r.status === 200)).toBe(true);
  const activeReads = httpLog.filter((r) => r.method === 'GET' && r.url.includes('/api/mock/sessions/active'));
  expect(activeReads.some((r) => r.status === 200 || r.status === 404)).toBe(true);

  // Back to Today
  await page.getByRole('link', { name: /Back to Today/i }).first().click();
  await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible();
});

// --- the mobile bounds scenario ────────────────────────────────────────────────

test('mobile (390): landing and sitting fit the viewport without horizontal scroll', async ({ page }) => {
  test.setTimeout(120_000);
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachSideEffects(page, side);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(stack.baseUrl, { waitUntil: 'domcontentloaded' });
  await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60_000 });

  const timedPractice = page.getByRole('link', { name: /Timed practice/i });
  await expect(timedPractice).toBeVisible();
  await timedPractice.click();
  await expect(page.getByRole('heading', { name: 'Timed practice', level: 1 })).toBeVisible({ timeout: 20_000 });

  const scrollLanding = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(scrollLanding).toBeLessThanOrEqual(390 + 2);

  await captureEvidence(page, '05-mobile-landing');

  // Start via Enter
  await focusByTabText(page, 'Start');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('timer')).toBeVisible({ timeout: 30_000 });

  const scrollActive = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(scrollActive).toBeLessThanOrEqual(390 + 2);
  await expect(page.getByText(/Question 1 of 3/)).toBeVisible();
  await expect(page.getByText(/Question 3 of 3/)).toBeVisible();

  await captureEvidence(page, '06-mobile-sitting');

  expect(side.external).toEqual([]);
  expect(side.pageErrors).toEqual([]);
  expect(side.consoleErrors.filter((e) => !isBenignConsoleError(e))).toEqual([]);
});

// --- EXAM08-R1 regression scenarios (trusted server clock + save/finish races) ---
//
// Focused scenarios on the same isolated stack:
//  A. Skewed fast client never finishes early (device clock unreliable).
//  B. Delayed PUT + newer typing + concurrent other-item save preserves typed text.
//  C. Double confirm with a pending save fires no duplicate requests.
//  D. Save failure and finish failure recover without losing typed text.
//
// EXAM08-R2 adds two more: A2 strengthens A to a +24h device-clock skew (a
// 3-minute skew is NOT past the 5-minute budget, so the old A could not
// actually distinguish a device-clock deadline from a trusted one), and
// a new controlled regression proves Finish never races a pending save.
// R2c: Finish never fires before a pending PUT is acknowledged; the
// reverted saved draft A is re-saved and the archived answer/score is A,
// never the in-flight B.

async function startOrResumeSitting(page: Page): Promise<void> {
  await page.goto(`${stack.baseUrl}/exams`, { waitUntil: 'domcontentloaded' });
  await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60_000 });
  // When a sitting is already active the page restores straight onto the
  // sitting — no Start button is rendered. In that case the timer is already
  // visible. Otherwise the landing is shown — click Start and wait for the
  // sitting to come up.
  const timer = page.getByRole('timer');
  try {
    await timer.waitFor({ state: 'visible', timeout: 8_000 });
    return;
  } catch { /* landing next */ }
  const start = page.getByRole('button', { name: /^Start$/i });
  await start.waitFor({ state: 'visible', timeout: 60_000 });
  await start.click();
  await expect(timer).toBeVisible({ timeout: 30_000 });
}

test('EXAM08-R2: skewed fast client never finishes early', async ({ page }) => {
  test.setTimeout(120_000);
  const httpLog: HttpRecord[] = [];
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachHttpLog(page, httpLog);
  attachSideEffects(page, side);

  // The device clock is a full DAY ahead of real time — far past the
  // 5-minute server budget. A device-clock deadline check would fire
  // immediately and POST /finish; the trusted-anchor path must not.
  const SKEW_MS = 24 * 60 * 60 * 1000;
  await page.addInitScript((skewMs) => {
    const realNow = Date.now.bind(Date);
    Date.now = () => realNow() + skewMs;
  }, SKEW_MS);

  await page.setViewportSize({ width: 1280, height: 800 });
  await startOrResumeSitting(page);

  // Explicit test precondition: the skewed device clock is genuinely a day
  // ahead of the real server, and the server's real deadline is behind the
  // skewed clock — so a device-clock deadline check WOULD have fired, and
  // the only thing that can hold the client off is the trusted anchor.
  const activeRes = await page.request.get(`${stack.baseUrl}/api/mock/sessions/active`);
  expect(activeRes.ok()).toBe(true);
  const activeView = await activeRes.json();
  const skewMs = (await page.evaluate(() => Date.now())) - Date.now();
  const skewedNowMs = await page.evaluate(() => Date.now());
  const serverDeadlineMs = Date.parse(activeView.deadline);
  expect(skewMs).toBeGreaterThan(SKEW_MS - 60_000);
  expect(Number.isFinite(serverDeadlineMs)).toBe(true);
  expect(skewedNowMs).toBeGreaterThan(serverDeadlineMs);
  // The server's own real remaining time is positive and inside the 5-minute
  // budget — this is what the client must anchor to.
  expect(activeView.remaining_seconds).toBeGreaterThan(0);
  // At sitting start the budget is exactly 300s; later reads are smaller.
  expect(activeView.remaining_seconds).toBeLessThanOrEqual(300);

  const timer = page.getByRole('timer');
  await expect(timer).not.toHaveText(/0:00/);
  await expect(timer).not.toHaveText(/Time up/);

  // Well past the skewed deadline — the client must not finish early.
  await page.waitForTimeout(5_000);
  const finishes = httpLog.filter((r) => r.method === 'POST' && r.url.includes('/finish'));
  expect(finishes).toEqual([]);
  await expect(page.getByRole('button', { name: /Finish exam/i })).toBeVisible();

  expect(side.external).toEqual([]);
  expect(side.pageErrors).toEqual([]);
  await captureEvidence(page, '07-skew-no-early-finish');
});

test('EXAM08-R1: delayed PUT + newer typing + concurrent other-item save preserve typed text', async ({ page }) => {
  test.setTimeout(120_000);
  const httpLog: HttpRecord[] = [];
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachHttpLog(page, httpLog);
  attachSideEffects(page, side);

  // Delay only the Q1 (count-on) answer write — keep the response slow.
  await page.route(/\/answers\/count-on/, async (route) => {
    await new Promise((r) => setTimeout(r, 4_000));
    await route.continue();
  });

  await page.setViewportSize({ width: 1280, height: 800 });
  await startOrResumeSitting(page);

  const q1 = page.locator('li').filter({ has: page.getByLabel('Answer to question 1') });
  const q2 = page.locator('li').filter({ has: page.getByLabel('Answer to question 2') });
  const q1Input = page.getByLabel('Answer to question 1');
  const q2Input = page.getByLabel('Answer to question 2');

  // Q1: type, save (in flight), then type more before the response arrives.
  await q1Input.focus();
  await page.keyboard.type('111');
  await q1.getByRole('button', { name: 'Save answer' }).click();
  await expect(q1.getByRole('status')).toContainText('Saving');
  await q1Input.focus();
  await page.keyboard.type('2');

  // Q2: typed and saved concurrently — unaffected by Q1's delay.
  await q2Input.focus();
  await page.keyboard.type('22');
  await q2.getByRole('button', { name: 'Save answer' }).click();
  await expect(q2.getByRole('status')).toContainText('Saved', { timeout: 20_000 });

  // After the delayed Q1 response, the newer Q1 text must survive.
  await expect(q1Input).toHaveValue('1112', { timeout: 20_000 });
  await expect(q1.getByRole('status')).toContainText(/Unsaved/);
  // Q2's save must not be clobbered by Q1's stale snapshot.
  await expect(q2Input).toHaveValue('22');

  const q1Saves = httpLog.filter((r) => r.method === 'PUT' && r.url.includes('/answers/count-on'));
  const q2Saves = httpLog.filter((r) => r.method === 'PUT' && r.url.includes('/answers/count-back'));
  expect(q1Saves).toHaveLength(1);
  expect(q2Saves).toHaveLength(1);

  expect(side.pageErrors).toEqual([]);
  await captureEvidence(page, '08-delayed-put');
});

test('EXAM08-R1: double confirm with a pending save fires no duplicate requests', async ({ page }) => {
  test.setTimeout(120_000);
  const httpLog: HttpRecord[] = [];
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachHttpLog(page, httpLog);
  attachSideEffects(page, side);

  await page.setViewportSize({ width: 1280, height: 800 });
  await startOrResumeSitting(page);

  const q3 = page.locator('li').filter({ has: page.getByLabel('Answer to question 3') });
  const q3Input = page.getByLabel('Answer to question 3');
  await q3Input.focus();
  await page.keyboard.type('15');

  await page.getByRole('button', { name: /Finish exam/i }).click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();

  // Double-confirm: focus "Save & finish" and press Enter twice in quick
  // succession — a double-invocation attempt that must never fire a second
  // request for the pending save or the finish.
  const saveFinish = dialog.getByRole('button', { name: /Save & finish/i });
  await saveFinish.focus();
  await page.keyboard.press('Enter');
  await page.keyboard.press('Enter');

  // The single finish must land exactly once.
  await expect(page.getByRole('heading', { name: /Timed practice — result/i, level: 1 })).toBeVisible({ timeout: 30_000 });

  const finish = httpLog.filter((r) => r.method === 'POST' && r.url.includes('/finish'));
  const q3Saves = httpLog.filter((r) => r.method === 'PUT' && r.url.includes('/answers/two-groups'));
  expect(finish).toHaveLength(1);
  expect(finish[0].status).toBe(200);
  expect(q3Saves).toHaveLength(1);
  expect(q3Saves[0].status).toBe(200);

  expect(side.external).toEqual([]);
  expect(side.pageErrors).toEqual([]);
  await captureEvidence(page, '09-double-confirm');
});

test('EXAM08-R1: save failures and finish failures recover', async ({ page }) => {
  test.setTimeout(120_000);
  const httpLog: HttpRecord[] = [];
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachHttpLog(page, httpLog);
  attachSideEffects(page, side);

  // Q1 (count-on) save fails once, then recovers when un-intercepted.
  await page.route(/\/answers\/count-on/, async (route) => {
    await route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'simulated save failure' }) });
  });

  await page.setViewportSize({ width: 1280, height: 800 });
  await startOrResumeSitting(page);

  const q1 = page.locator('li').filter({ has: page.getByLabel('Answer to question 1') });
  const q1Input = page.getByLabel('Answer to question 1');
  await q1Input.focus();
  await page.keyboard.type('99');
  await q1.getByRole('button', { name: 'Save answer' }).click();

  await expect(q1.getByRole('status')).toContainText(/Save failed|simulated save failure/i, { timeout: 20_000 });
  // The typed text is kept on failure.
  await expect(q1Input).toHaveValue('99');

  // Recover: remove the interception and retry.
  await page.unroute(/\/answers\/count-on/);
  await q1.getByRole('button', { name: 'Retry save' }).click();
  await expect(q1.getByRole('status')).toContainText('Saved', { timeout: 20_000 });

  // Finish fails once, then recovers through the normal manual finish.
  await page.route(/\/finish/, async (route) => {
    await route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'simulated finish failure' }) });
  });

  const q2Input = page.getByLabel('Answer to question 2');
  await q2Input.focus();
  await page.keyboard.type('15');

  await page.getByRole('button', { name: /Finish exam/i }).click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: /Save & finish/i }).click();

  // A failed finish must keep the sitting open and show the error.
  await expect(page.getByRole('alert').filter({ hasText: /finish/i }).first()).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('heading', { name: /Timed practice — result/i })).toHaveCount(0);
  // Typed text is preserved while the sitting remains open.
  await expect(q2Input).toHaveValue('15');

  // Recover: remove the interception and retry the finish.
  await page.unroute(/\/finish/);
  await page.getByRole('button', { name: /Retry finish/i }).click();
  await expect(page.getByRole('heading', { name: /Timed practice — result/i, level: 1 })).toBeVisible({ timeout: 30_000 });

  const finish = httpLog.filter((r) => r.method === 'POST' && r.url.includes('/finish'));
  expect(finish.length).toBeGreaterThanOrEqual(2);

  expect(side.external).toEqual([]);
  expect(side.pageErrors).toEqual([]);
  await captureEvidence(page, '10-failures-recover');
});

// --- EXAM08-R2 regression: finish must never race a pending save ────────────
//
// Scenario (controlled): A is saved. Save B is requested and held by a route
// delay, so the response has not arrived. The user reverts the input to the
// saved A before the response lands. Pressing Finish must NOT fire a finish
// before the pending PUT is acknowledged — the finish must wait for the ack,
// re-save the reverted A, and only then grade, so the archived answer and
// score are A, never B.
test('EXAM08-R2: pending save reverted to a saved draft never finishes early', async ({ page }) => {
  test.setTimeout(150_000);
  const httpLog: HttpRecord[] = [];
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachHttpLog(page, httpLog);
  attachSideEffects(page, side);

  // Held delayed response for the '14' save — the user must revert to the
  // saved '13' before the response arrives. Everything else is fast.
  await page.route(/\/answers\/count-on/, async (route) => {
    const body = route.request().postData() ?? '';
    if (body.includes('"14"')) {
      await new Promise((r) => setTimeout(r, 3_500));
    }
    await route.continue();
  });

  await page.setViewportSize({ width: 1280, height: 800 });
  await startOrResumeSitting(page);

  // Session id from the live sitting (Node-side; not a page-initiated
  // response) so the archived result can be read back after the finish.
  const activeRes = await page.request.get(`${stack.baseUrl}/api/mock/sessions/active`);
  expect(activeRes.ok()).toBe(true);
  const activeView = await activeRes.json();
  const sessionId = activeView.session_id as string;
  expect(sessionId).toBeTruthy();

  const q1 = page.locator('li').filter({ has: page.getByLabel('Answer to question 1') });
  const q1Input = page.getByLabel('Answer to question 1');

  // A is saved first ('13').
  await q1Input.focus();
  await page.keyboard.type('13');
  await q1.getByRole('button', { name: 'Save answer' }).click();
  await expect(q1.getByRole('status')).toContainText('Saved', { timeout: 20_000 });

  // Request save B ('14') — held by the route delay.
  await q1Input.fill('14');
  await q1.getByRole('button', { name: 'Save answer' }).click();
  await expect(q1.getByRole('status')).toContainText('Saving', { timeout: 10_000 });

  // Revert to A before the response arrives.
  await q1Input.fill('13');

  // Finish: the confirmation must not send a finish while the save is in flight.
  await page.getByRole('button', { name: /Finish exam/i }).click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: /Save & finish/i }).click();

  // During the held save: editing, Cancel and Esc are locked, and NO finish
  // may be sent before the pending PUT is acknowledged.
  await page.waitForTimeout(800);
  const finishesEarly = httpLog.filter((r) => r.method === 'POST' && r.url.includes('/finish'));
  expect(finishesEarly).toEqual([]);
  await expect(dialog.getByRole('button', { name: /Cancel/i })).toBeDisabled();
  await expect(q1Input).toBeDisabled();

  // The held save lands, the fix re-saves the reverted A, and the finish
  // follows only after the acknowledgements.
  const resultHeading = page.getByRole('heading', { name: /Timed practice — result/i, level: 1 });
  await expect(resultHeading).toBeVisible({ timeout: 30_000 });

  const finishes = httpLog.filter((r) => r.method === 'POST' && r.url.includes('/finish'));
  const q1Saves = httpLog.filter((r) => r.method === 'PUT' && r.url.includes('/answers/count-on'));
  expect(finishes).toHaveLength(1);
  expect(finishes[0].status).toBe(200);
  // Initial '13', held '14', and the re-save of the reverted '13'.
  expect(q1Saves).toHaveLength(3);
  expect(q1Saves.every((r) => r.status === 200)).toBe(true);

  // The archived final answer and score must be the saved '13', not '14'.
  const resultRes = await page.request.get(`${stack.baseUrl}/api/mock/sessions/${encodeURIComponent(sessionId)}/result`);
  expect(resultRes.ok()).toBe(true);
  const archived = await resultRes.json();
  expect(archived.answers['count-on']).toBe('13');
  expect(archived.score.verified_count).toBe(1);
  expect(archived.score.awarded_marks).toBe('1');
  expect(archived.score.items.find((i: { item_id: string }) => i.item_id === 'count-on')?.status).toBe('verified');

  expect(side.external).toEqual([]);
  expect(side.pageErrors).toEqual([]);
  await captureEvidence(page, '11-pending-save-revert-finish');
});

// EXAM-NET-02 — red coverage draft. Additive snippet for
// frontend/e2e/mock-exam-journey.spec.ts (insert after the EXAM08-R2 test).
// It relies on the file's existing helpers (attachHttpLog, attachSideEffects,
// startOrResumeSitting, captureEvidence) and its IsolatedStack `stack`.
//
// Scenario: one answer PUT is held with a deterministic route gate, so its
// outcome is unknown — the server may or may not have applied it. Opening and
// confirming Finish must wait for the pending save, but only for a bounded
// time. When that bound elapses the confirmation must release its lock and
// report that the save is still pending; the typed answer survives, and no
// POST /finish is ever sent while the PUT is unacknowledged.
//
// Harness assumption: the app's own pending-save bound is shorter than
// PENDING_SAVE_RELEASE_MS (20s; this test pins "bounded", not the constant).
// The held route is released only in cleanup — no fixed route delay and no
// fake browser timers. Run this last: the sitting is deliberately left open.

test('EXAM-NET-02: a stalled answer save releases the finish confirmation and reports it still pending', async ({ page }) => {
  test.setTimeout(120_000);
  const httpLog: HttpRecord[] = [];
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachHttpLog(page, httpLog);
  attachSideEffects(page, side);

  // Request-level evidence: a POST /finish that never gets a response would
  // not show up in the response-based httpLog.
  const finishRequests: string[] = [];
  page.on('request', (req) => {
    if (req.method() === 'POST' && req.url().includes('/finish')) finishRequests.push(req.url());
  });

  // Deterministic held PUT: count-on answer writes wait on this gate and are
  // only released in the cleanup block below.
  let releaseHeldSave: () => void = () => {};
  const heldSaveGate = new Promise<void>((resolve) => { releaseHeldSave = resolve; });
  let heldSaves = 0;
  await page.route(/\/answers\/count-on/, async (route) => {
    heldSaves += 1;
    await heldSaveGate;
    try { await route.continue(); } catch { /* page closed during cleanup */ }
  });

  try {
    await page.setViewportSize({ width: 1280, height: 800 });
    await startOrResumeSitting(page);

    const q1 = page.locator('li').filter({ has: page.getByLabel('Answer to question 1') });
    const q1Input = page.getByLabel('Answer to question 1');

    // The one PUT this scenario holds: type, save, observe "Saving…".
    await q1Input.fill('17');
    await q1.getByRole('button', { name: 'Save answer' }).click();
    await expect(q1.getByRole('status')).toContainText('Saving', { timeout: 10_000 });
    await expect.poll(() => heldSaves, { timeout: 5_000 }).toBe(1);

    // Open and confirm Finish while the PUT is still unacknowledged.
    await page.getByRole('button', { name: /Finish exam/i }).click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('Unsaved edits');
    await dialog.getByRole('button', { name: /Save & finish/i }).click();

    // While the save is held the sequence is locked and no finish may fire.
    await expect(dialog.getByRole('button', { name: /Saving and finishing/i })).toBeVisible();
    await page.waitForTimeout(800);
    expect(finishRequests).toEqual([]);
    await expect(dialog.getByRole('button', { name: /Cancel/i })).toBeDisabled();
    await expect(q1Input).toBeDisabled();

    // Bounded wait: the confirmation must not stay locked forever. It has to
    // unlock and report the still-pending save (the PUT's outcome is unknown).
    const PENDING_SAVE_RELEASE_MS = 20_000;
    const saveFinish = dialog.getByRole('button', { name: /Save & finish/i });
    await expect(saveFinish).toBeEnabled({ timeout: PENDING_SAVE_RELEASE_MS });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('alert')).toContainText(/still (saving|pending|in flight)|save.*(pending|unconfirmed)|not (yet )?(saved|confirmed)|unconfirmed/i);
    await expect(dialog.getByRole('button', { name: /Cancel/i })).toBeEnabled();

    // The typed answer survives the stalled save, and the item still reports
    // it as in flight — never silently lost, never marked saved.
    await expect(q1Input).toBeEnabled();
    await expect(q1Input).toHaveValue('17');
    await expect(q1.getByRole('status')).toContainText('Saving');

    // No finish was sent while the PUT outcome is unknown, and no result page
    // exists.
    expect(finishRequests).toEqual([]);
    expect(httpLog.filter((r) => r.method === 'POST' && r.url.includes('/finish'))).toEqual([]);
    await expect(page.getByRole('heading', { name: /Timed practice — result/i, level: 1 })).toHaveCount(0);

    expect(side.external).toEqual([]);
    expect(side.pageErrors).toEqual([]);
    await captureEvidence(page, '12-hung-save-release');
  } finally {
    // Release the held PUT and remove the interception after the assertions.
    releaseHeldSave();
    await page.unroute(/\/answers\/count-on/).catch(() => { /* best effort */ });
  }
});

// EXAM-NET-05 — red coverage draft for the remaining stalled-save case:
// the answer PUT is started by the Finish confirmation itself.
//
// Scenario: type an answer but never press Save answer, so nothing is in
// flight when the confirmation opens. Confirming Finish must save the dirty
// answer first; that PUT is held here with a deterministic route gate, so its
// outcome is unknown. The confirmation must unlock within a bounded time,
// report that the save is still pending, keep the typed text exactly as typed,
// and never send a POST /finish while the PUT is unacknowledged.
//
// Expected RED today: confirmFinish()'s dirty-answer loop awaits saveItem()
// with no bound, so a PUT that only starts on confirmation keeps the dialog
// and the sitting locked forever. The release assertion below fails after
// PENDING_SAVE_RELEASE_MS; the held route is always released in finally.
// Harness assumption (same as EXAM-NET-02): the app's pending-save bound is
// shorter than PENDING_SAVE_RELEASE_MS. No fixed route delay, no fake timers.
// Run this last: the sitting is deliberately left open.

test('EXAM-NET-05: a finish-confirmation-started save that stalls releases the confirmation and keeps the typed answer', async ({ page }) => {
  test.setTimeout(120_000);
  const httpLog: HttpRecord[] = [];
  const side = { consoleErrors: [] as ConsoleError[], pageErrors: [] as string[], external: [] as string[] };
  attachHttpLog(page, httpLog);
  attachSideEffects(page, side);

  // Request-level evidence: a POST /finish that never gets a response would
  // not show up in the response-based httpLog.
  const finishRequests: string[] = [];
  page.on('request', (req) => {
    if (req.method() === 'POST' && req.url().includes('/finish')) finishRequests.push(req.url());
  });

  // Deterministic held PUT: count-on answer writes wait on this gate and are
  // only released in the cleanup block below.
  let releaseHeldSave: () => void = () => {};
  const heldSaveGate = new Promise<void>((resolve) => { releaseHeldSave = resolve; });
  let heldSaves = 0;
  await page.route(/\/answers\/count-on/, async (route) => {
    heldSaves += 1;
    await heldSaveGate;
    try { await route.continue(); } catch { /* page closed during cleanup */ }
  });

  try {
    await page.setViewportSize({ width: 1280, height: 800 });
    await startOrResumeSitting(page);

    const q1 = page.locator('li').filter({ has: page.getByLabel('Answer to question 1') });
    const q1Input = page.getByLabel('Answer to question 1');

    // Type the answer but never press Save answer: nothing is in flight when
    // the finish confirmation opens.
    await q1Input.fill('19');
    await expect(q1.getByRole('status')).toContainText('Unsaved');
    await expect.poll(() => heldSaves, { timeout: 5_000 }).toBe(0);

    // Open and confirm Finish. The confirmation itself now starts the PUT for
    // the dirty answer — no per-item Save was ever pressed.
    await page.getByRole('button', { name: /Finish exam/i }).click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('Unsaved edits');
    await dialog.getByRole('button', { name: /Save & finish/i }).click();

    await expect.poll(() => heldSaves, { timeout: 5_000 }).toBe(1);
    await expect(dialog.getByRole('button', { name: /Saving and finishing/i })).toBeVisible();

    // While the save is held the sequence is locked and no finish may fire.
    await page.waitForTimeout(800);
    expect(finishRequests).toEqual([]);
    await expect(dialog.getByRole('button', { name: /Cancel/i })).toBeDisabled();
    await expect(q1Input).toBeDisabled();
    await expect(q1.getByRole('status')).toContainText('Saving');

    // Bounded wait: the confirmation must not stay locked forever. It has to
    // unlock and report the still-pending save (the PUT's outcome is unknown).
    const PENDING_SAVE_RELEASE_MS = 20_000;
    const saveFinish = dialog.getByRole('button', { name: /Save & finish/i });
    await expect(saveFinish).toBeEnabled({ timeout: PENDING_SAVE_RELEASE_MS });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('alert')).toContainText(/still (saving|pending|in flight)|save.*(pending|unconfirmed)|not (yet )?(saved|confirmed)|unconfirmed/i);
    await expect(dialog.getByRole('button', { name: /Cancel/i })).toBeEnabled();

    // The typed answer survives the stalled save, untouched, and the item
    // still reports it as in flight — never silently lost, never marked saved.
    await expect(q1Input).toBeEnabled();
    await expect(q1Input).toHaveValue('19');
    await expect(q1.getByRole('status')).toContainText('Saving');

    // No finish was sent while the PUT outcome is unknown, and no result page
    // exists.
    expect(finishRequests).toEqual([]);
    expect(httpLog.filter((r) => r.method === 'POST' && r.url.includes('/finish'))).toEqual([]);
    await expect(page.getByRole('heading', { name: /Timed practice — result/i, level: 1 })).toHaveCount(0);

    expect(side.external).toEqual([]);
    expect(side.pageErrors).toEqual([]);
    await captureEvidence(page, '13-confirm-started-hung-save');
  } finally {
    // Release the held PUT and remove the interception after the assertions.
    releaseHeldSave();
    await page.unroute(/\/answers\/count-on/).catch(() => { /* best effort */ });
  }
});
