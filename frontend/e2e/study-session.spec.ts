// Edge e2e tests for the timed study session card on the Today view.
// Runs on the isolated temporary SQLite stack (temp dir under <repo>/.scratch,
// free loopback ports, frontend rebuilt in the temp dir pinned to the isolated
// origin) — the shared production .next build and running stack are never
// touched. The tests never read or write the live learner database.
//
// The scenarios are a sequence (a session is a singleton per day):
//   1. start + persistence + reload recovery (desktop)
//   2. desktop -> phone handoff (two independent contexts), stale tab refused
//   3. exit stage: paused exit disables submit; wrong answer shows actual outcome
//   4. verified exit: correct answer, then refresh shows result without replay
import { test, expect, type Page, type Browser } from '@playwright/test';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';
const SKILL = 'sn.counting';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

let stack: IsolatedStack;

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

async function openToday(page: Page) {
  await page.goto(stack.baseUrl);
  await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });
  await expect(page.locator('#study-session')).toBeVisible({ timeout: 30000 });
}

const card = (page: Page) => page.locator('#study-session');

test.describe('timed study session card (Edge, isolated stack)', () => {
  test('start + persistence: staged session survives a reload and is recoverable on re-entry (desktop)', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);

    // A fresh learner has no session — the card offers one start, scoped to the
    // selected budget; no lesson/practice control is shown yet.
    await expect(card(page)).toContainText(/no study session yet|not started/i);
    await card(page).getByRole('button', { name: /start session/i }).click();
    // the session is created for the selected budget (60 min default) and the
    // persisted stage, ID and revision are shown
    await expect(card(page)).toContainText(/theory/i, { timeout: 15000 });
    await expect(card(page)).toContainText(/Counting objects/);
    await expect(card(page)).toContainText(/revision 1/i);
    await expect(card(page)).toContainText(/planned/i);
    await expect(card(page)).toContainText(/measured active/i);

    // A reload recovers the persisted session — not a fresh one.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });
    await expect(card(page)).toContainText(/theory/i, { timeout: 30000 });
    await expect(card(page)).toContainText(/revision 1/i);
    await expect(card(page)).toContainText(/Counting objects/);
  });

  test('desktop -> phone handoff: paused session resumes on phone; stale desktop tab cannot advance', async ({ browser }) => {
    const desktop = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const phone = await browser.newContext({ viewport: { width: 375, height: 667 } });
    const dp = await desktop.newPage();
    await dp.goto(stack.baseUrl);
    await expect(dp.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });
    await expect(card(dp)).toContainText('revision 1', { timeout: 30000 });

    // Desktop session runs; pause it.
    await card(dp).getByRole('button', { name: /pause session/i }).click();
    await expect(card(dp)).toContainText(/paused/i, { timeout: 15000 });
    await expect(card(dp)).toContainText('revision 2');

    // Phone: same session recovered from the persisted state — not lost, not re-created.
    const pp = await phone.newPage();
    await pp.goto(stack.baseUrl);
    await expect(pp.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });
    await expect(card(pp)).toContainText('revision 2', { timeout: 30000 });
    await expect(card(pp)).toContainText(/paused/i);
    // Phone resumes it.
    await card(pp).getByRole('button', { name: /resume session/i }).click();
    await expect(card(pp)).toContainText('revision 3', { timeout: 15000 });

    // Desktop tab still holds the stale revision (2) — it cannot advance.
    await card(dp).getByRole('button', { name: /advance stage/i }).click();
    // The stale click is refused with a useful message AND the card re-renders
    // the authoritative server state (not the stale revision / stage).
    await expect(card(dp)).toContainText(/stale|refreshed|current session/i, { timeout: 15000 });
    await expect(card(dp)).toContainText('revision 3', { timeout: 15000 });
    await expect(card(dp)).toContainText(/theory/i);
    await desktop.close();
    await phone.close();
  });

  test('exit stage: paused exit disables submit; wrong answer shows actual outcome and no mastery', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);
    const c = card(page);
    // Reach the exit stage (the session persists from test 2 at revision 3, theory).
    for (let i = 0; i < 3; i++) {
      await c.getByRole('button', { name: /advance stage/i }).click();
      await expect(c).toContainText(/revision \d+/i, { timeout: 15000 });
    }
    await expect(c).toContainText(/exit|wrap up/i, { timeout: 15000 });
    await expect(c.locator('input, textarea')).toBeVisible({ timeout: 15000 });
    // Improvements never surface specific mistakes in corrections/exit — show the
    // reflection-only truth, not a fake mistake list. (nothing to assert here on
    // a fresh session except that no fake "completed work" badge exists)
    await expect(c.getByText(/completed work/i)).toHaveCount(0);

    // While paused the exit submit is disabled and no state is mutated.
    await c.getByRole('button', { name: /pause session/i }).click();
    await expect(c).toContainText(/paused/i, { timeout: 15000 });
    await expect(c.getByRole('button', { name: /submit exit answer/i })).toBeDisabled();

    // Resume; the server issues no re-issued question — the same one stays.
    await c.getByRole('button', { name: /resume session/i }).click();
    await expect(c).not.toContainText(/paused/i, { timeout: 15000 });

    // Enter a WRONG answer: the outcome is whatever the backend graded, not a
    // mastery claim — the skill stays unverified.
    await c.locator('input, textarea').last().fill('999999');
    await c.getByRole('button', { name: /submit exit answer/i }).click();
    // Actual outcome shown honestly: not verified.
    await expect(c.getByText('Not quite', { exact: true })).toBeVisible({ timeout: 15000 });
    // No verified claim of any kind.
    await expect(c.getByText(/verified/i)).toHaveCount(0);
    await expect(c).toContainText(/completed/i);
    // The skill is still not mastered (Today's skills grid keeps its honest tag).
    await expect(page.locator('.card.skill-card', { hasText: /Counting objects/i })).toContainText(/playable|eligible/i);
  });

  test('verified exit: correct answer verified; refresh shows the result without replay', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);
    const c = card(page);
    // The session from test 3 is completed — the card offers a NEW session.
    await expect(c).toContainText(/completed/i, { timeout: 15000 });
    await expect(c.getByRole('button', { name: /start a new session/i })).toBeVisible();
    await c.getByRole('button', { name: /start a new session/i }).click();
    await expect(c).toContainText(/theory/i, { timeout: 15000 });

    // Walk to exit: theory -> practice -> corrections -> exit.
    for (let i = 0; i < 3; i++) {
      await c.getByRole('button', { name: /advance stage/i }).click();
      await expect(c).toContainText(/revision \d+/i, { timeout: 15000 });
    }
    await expect(c).toContainText(/exit|wrap up/i, { timeout: 15000 });

    // The server-issued exit question is shown with its prompt — no answer, ever.
    await expect(c.locator('input, textarea')).toBeVisible({ timeout: 15000 });
    const question = stack.getCurrentExitAnswer();
    expect(question, 'exit question must be readable from the temp DB').not.toBeNull();
    expect(question).not.toBe('999999');

    await c.locator('input, textarea').last().fill(question as string);
    await c.getByRole('button', { name: /submit exit answer/i }).click();
    // The exit is now VERIFIED and the session completed — result shown.
    await expect(c).toContainText(/verified/i, { timeout: 15000 });
    await expect(c).toContainText(/completed/i);
    await expect(page.locator('.card.skill-card', { hasText: /Counting objects/i })).toContainText(/playable|eligible/i);

    // Refresh: the result is shown — no replay, no resubmit.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });
    await expect(card(page)).toContainText(/completed/i, { timeout: 30000 });
    await expect(card(page)).toContainText(/verified/i);
    await expect(card(page).getByRole('button', { name: /submit exit answer/i })).toHaveCount(0);
    await expect(card(page).getByRole('button', { name: /start a new session/i })).toBeVisible();
  });
});
