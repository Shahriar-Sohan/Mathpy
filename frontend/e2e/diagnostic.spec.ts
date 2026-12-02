// Edge e2e for the persisted beginner placement diagnostic (F2g).
// Runs on an isolated temporary SQLite + temp-dir frontend build; it never
// touches the shared production build or the running production stack.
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
  await expect(page.getByText('Placement diagnostic')).toBeVisible({ timeout: 30000 });
}

async function startPlacement(page: Page) {
  await page.getByRole('button', { name: /Try placement/i }).first().click();
  await expect(page.getByText(/Step 1 of 6/i)).toBeVisible({ timeout: 15000 });
}

test.describe('placement diagnostic (Edge, isolated stack)', () => {
  test('incorrect first answer ends the run: counting gap, equal_groups not assessed', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);
    await startPlacement(page);

    // the manageable first counting question is on screen
    const prompt = page.locator('.prompt-box').first();
    await expect(prompt).toBeVisible();
    await expect(prompt).toContainText(/Count the counters/i);

    await page.getByLabel('Your answer').fill('999');
    await page.getByRole('button', { name: /Check answer/i }).click();

    // the gap is recorded and the run ends — the dependent skill never opens
    await expect(page.getByText(/Gap — failed the Easy tier/i)).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/Not assessed/i).first()).toBeVisible();
    await expect(page.getByText(/Strength — 3\/3 tiers correct/i)).toHaveCount(0);
    // no Step 4 of 6 ever appears — the run ended after the counting gap
    await expect(page.getByText(/Step 4 of 6/i)).toHaveCount(0);

    const state = stack.getDiagnosticRunState();
    expect(state.status).toBe('completed');
    expect(state.correct).toBe(0);

    // a completed run is still readable (no error, results still shown)
    await expect(page.getByText(/placement evidence only/i)).toBeVisible();
  });

  test('correct answers advance the skills and complete the run', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);
    await startPlacement(page);

    for (let i = 0; i < 6; i += 1) {
      const answer = stack.getCurrentDiagnosticAnswer();
      expect(answer, `question ${i + 1} must be readable from the temp DB`).not.toBeNull();
      await page.getByLabel('Your answer').fill(answer as string);
      await page.getByRole('button', { name: /Check answer/i }).click();
      await expect(page.getByText(new RegExp(`Correct ✓`, 'i'))).toBeVisible({ timeout: 15000 });
    }

    // completed: results shown with strengths / gaps / not-assessed separation
    await expect(page.getByText('Strengths')).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Gaps')).toBeVisible();
    await expect(page.getByText('Not assessed')).toBeVisible();
    await expect(page.getByText(/Strength — 3\/3 tiers correct/i)).toHaveCount(2);
    await expect(page.getByText(/placement evidence only/i)).toBeVisible();

    const state = stack.getDiagnosticRunState();
    expect(state.status).toBe('completed');
    expect(state.count).toBe(6);
    expect(state.correct).toBe(6);

    // a reload keeps the completed run readable — no new run, no new questions
    await page.reload();
    await expect(page.getByText(/Strengths/i)).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/Strength — 3\/3 tiers correct/i)).toHaveCount(2);
    const stateAfterReload = stack.getDiagnosticRunState();
    expect(stateAfterReload.status).toBe('completed');
    expect(stateAfterReload.count).toBe(6);
    expect(stateAfterReload.correct).toBe(6);
  });

  test('reassessment explicitly restarts from the beginning', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);
    await startPlacement(page);

    // answer one easy question, then explicitly reassess
    const answer = stack.getCurrentDiagnosticAnswer();
    await page.getByLabel('Your answer').fill(answer as string);
    await page.getByRole('button', { name: /Check answer/i }).click();
    await expect(page.getByText(/Step 2 of 6/i)).toBeVisible({ timeout: 15000 });

    await page.getByRole('button', { name: /Reassess/i }).click();
    await expect(page.getByText(/Step 1 of 6/i)).toBeVisible({ timeout: 15000 });

    const state = stack.getDiagnosticRunState();
    expect(state.status).toBe('in_progress');
    expect(state.count).toBe(6);
    expect(state.correct).toBe(0);
  });

  test('start from beginning: opens the counting lesson directly, no diagnostic run', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);

    const runsBefore = stack.getDiagnosticRowCount();
    await page.getByRole('button', { name: /Start from beginning/i }).first().click();

    // the counting lesson opens — no diagnostic run, no questions
    await expect(page.getByRole('heading', { name: /Counting objects/i })).toBeVisible({ timeout: 15000 });
    const runsAfter = stack.getDiagnosticRowCount();
    expect(runsAfter).toBe(runsBefore);
  });

  test('mobile viewport: diagnostic card fits without horizontal overflow', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await openToday(page);

    // the card renders in whatever state the shared stack leaves it in
    await expect(page.getByText('Placement diagnostic')).toBeVisible();

    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(scrollWidth).toBeLessThanOrEqual(375 + 2);
  });
});
