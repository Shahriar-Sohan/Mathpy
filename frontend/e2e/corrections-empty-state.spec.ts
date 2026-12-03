// Edge e2e test for the corrections stage empty state (REMEDY-01).
//
// A fresh learner (no practice, no mistakes) walks a session from theory to
// corrections and the corrections stage must honestly report that there is
// nothing to review — no fake mistake list, no claim of completed work.
//
// Runs on the isolated temporary SQLite stack — the shared production build
// and running stack are never touched, and no test reads or writes the live
// learner database.
import { test, expect, type Page } from '@playwright/test';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';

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

test.describe('corrections stage — empty state (isolated Edge)', () => {
  test('no practice mistakes: honest empty state, nothing claimed', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);

    await card(page).getByRole('button', { name: /start session/i }).click();
    await expect(card(page)).toContainText(/theory/i, { timeout: 15000 });

    // theory -> practice -> corrections
    await card(page).getByRole('button', { name: /advance stage/i }).click();
    await expect(card(page)).toContainText(/practice/i, { timeout: 15000 });
    await card(page).getByRole('button', { name: /advance stage/i }).click();
    await expect(card(page)).toContainText(/corrections/i, { timeout: 15000 });

    // Honest empty state — no fake mistakes, no claims of completed work.
    await expect(card(page).getByText(/no recent practice mistakes/i)).toBeVisible({ timeout: 15000 });
    await expect(card(page)).not.toContainText(/verified/i);
    await expect(card(page)).not.toContainText(/completed work/i);
  });
});
