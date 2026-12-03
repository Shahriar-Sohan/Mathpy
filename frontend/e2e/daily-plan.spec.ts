// Edge e2e tests for the time-budgeted daily plan card on the Today view.
// Runs on an isolated temporary SQLite stack (temp dir under <repo>/.scratch,
// free loopback ports, frontend rebuilt in the temp dir pinned to the isolated
// origin) — the shared production .next build and running stack are never
// touched. The tests never read or write the live learner database.
import { test, expect, type Page } from '@playwright/test';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';
const SKILL = 'sn.counting';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

let stack: IsolatedStack;

const questionLabel = (n: number) => new RegExp(`^Answer to question ${n}$`);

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
  await expect(page.locator('#daily-plan')).toBeVisible({ timeout: 30000 });
}

async function passCountingCheckpoint(page: Page) {
  await page.getByRole('button', { name: /Continue Learning/i }).first().click();
  await expect(page.getByRole('heading', { name: /Counting objects/i })).toBeVisible();
  await page.getByRole('button', { name: /Start checkpoint/i }).click();
  await expect(page.getByLabel(questionLabel(1))).toBeVisible({ timeout: 15000 });
  const answers = stack.getCheckpointAnswers(SKILL);
  expect(answers, 'checkpoint answers must be readable from the temp DB').not.toBeNull();
  expect(answers).toHaveLength(10);
  for (let i = 0; i < (answers as string[]).length; i += 1) {
    await page.getByLabel(questionLabel(i + 1)).fill((answers as string[])[i]);
  }
  await page.getByRole('button', { name: /Submit checkpoint/i }).click();
  await expect(page.locator('.feedback')).toBeVisible({ timeout: 15000 });
}

test.describe('daily plan (Edge, isolated stack)', () => {
  test('fresh learner: 60-min plan shows the four stages and a runnable counting stage (desktop + mobile)', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);

    const plan = page.locator('#daily-plan');
    await expect(plan).toContainText('Visual / theory');
    await expect(plan).toContainText('Worked / guided / independent practice');
    await expect(plan).toContainText('Corrections');
    await expect(plan).toContainText('Wrap up');
    // exact fresh split: 10 + 35 + 10 + 5 = 60
    const theoryRow = plan.locator('li', { hasText: 'Visual / theory' });
    const practiceRow = plan.locator('li', { hasText: 'Worked / guided' });
    const correctionsRow = plan.locator('li', { hasText: 'Corrections' });
    const exitRow = plan.locator('li', { hasText: 'Wrap up' });
    await expect(theoryRow).toContainText('10 min');
    await expect(practiceRow).toContainText('35 min');
    await expect(correctionsRow).toContainText('10 min');
    await expect(exitRow).toContainText('5 min');
    // no fake due data on a fresh learner
    await expect(plan).toContainText(/No reviews are due today/i);

    // the theory stage names the counting skill and is startable
    await expect(theoryRow).toContainText('Counting objects');
    await plan.getByRole('button', { name: /Read lesson/i }).click();
    await expect(page.getByRole('heading', { name: /Counting objects/i })).toBeVisible();
    await page.getByRole('button', { name: /← Today/i }).first().click();
    await expect(page.locator('#daily-plan')).toBeVisible({ timeout: 15000 });

    // the practice stage is startable — a real attempt is issued for counting
    await page.locator('#daily-plan').getByRole('button', { name: /Start practice/i }).click();
    await expect(page.locator('.prompt-box')).toBeVisible({ timeout: 15000 });
  });

  test('fresh learner: counting stage startable on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await openToday(page);
    await page.locator('#daily-plan').getByRole('button', { name: /Start practice/i }).click();
    await expect(page.locator('.prompt-box')).toBeVisible({ timeout: 15000 });
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(scrollWidth).toBeLessThanOrEqual(375 + 2);
  });

  test('budget selector re-allocates the plan and the durations sum to the budget', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);

    await page.getByLabel('Daily budget').selectOption('15');
    await expect(page.locator('#daily-plan')).toBeVisible({ timeout: 15000 });
    // 15-minute plan: theory 3 / practice 9 / corrections 2 / exit 1
    await expect(page.locator('#daily-plan').locator('li', { hasText: 'Visual / theory' })).toContainText('3 min');
    await expect(page.locator('#daily-plan').locator('li', { hasText: 'Worked / guided' })).toContainText('9 min');
    await expect(page.locator('#daily-plan').locator('li', { hasText: 'Corrections' })).toContainText('2 min');
    await expect(page.locator('#daily-plan').locator('li', { hasText: 'Wrap up' })).toContainText('1 min');

    await page.getByLabel('Daily budget').selectOption('90');
    await expect(page.locator('#daily-plan').locator('li', { hasText: 'Visual / theory' })).toContainText('15 min');
    await expect(page.locator('#daily-plan').locator('li', { hasText: 'Worked / guided' })).toContainText('53 min');
    await expect(page.locator('#daily-plan').locator('li', { hasText: 'Wrap up' })).toContainText('7 min');
  });

  test('due case: mastered review appears in the plan with a Review now button', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);
    await passCountingCheckpoint(page);
    // Make the seeded (tomorrow) schedule due today, then reload.
    const today = new Date().toISOString().slice(0, 10);
    stack.setReviewDueToday(SKILL, today);
    await openToday(page);

    const plan = page.locator('#daily-plan');
    await expect(plan).toContainText('Counting objects');
    await expect(plan.getByRole('button', { name: /^Review now$/i })).toBeVisible({ timeout: 15000 });
    // the review is inside the practice block, not on top of the hour
    await expect(plan).toContainText(/inside the practice block/i);
  });
});
