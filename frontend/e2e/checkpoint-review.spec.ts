// Edge e2e tests for checkpoint + scheduled reviews on an isolated temporary
// SQLite stack (temp dir under <repo>/.scratch, free loopback ports, frontend
// rebuilt in the temp dir for the isolated origin). The shared production
// .next build is never touched by this suite.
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

async function fillCheckpointAnswers(page: Page, answers: string[]) {
  for (let i = 0; i < answers.length; i += 1) {
    await page.getByLabel(questionLabel(i + 1)).fill(answers[i]);
  }
}

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

test.describe('checkpoint (Edge, isolated stack)', () => {
  test('start + wrong-answer submit renders feedback and per-question marks', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto(stack.baseUrl);
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });

    // Continue with the first eligible skill (sn.counting)
    await page.getByRole('button', { name: /Continue Learning/i }).first().click();
    await expect(page.getByRole('heading', { name: /Counting objects/i })).toBeVisible();

    await page.getByRole('button', { name: /Start checkpoint/i }).click();
    await expect(page.getByLabel(questionLabel(1))).toBeVisible({ timeout: 15000 });

    const total = await page.getByLabel(/^Answer to question \d+$/).count();
    expect(total).toBe(10);
    await fillCheckpointAnswers(page, Array(10).fill('999'));
    await page.getByRole('button', { name: /Submit checkpoint/i }).click();

    await expect(page.locator('.feedback')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.feedback')).toContainText(/Not quite yet/);
    await expect(page.locator('.feedback')).toContainText(/not passed/);
    // per-question marks render
    await expect(page.locator('.feedback .kv')).toHaveCount(10);
  });

  test('start + correct-answer submit passes and schedules a review', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto(stack.baseUrl);
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });

    await page.getByRole('button', { name: /Continue Learning/i }).first().click();
    await expect(page.getByRole('heading', { name: /Counting objects/i })).toBeVisible();
    await page.getByRole('button', { name: /Start checkpoint/i }).click();
    await expect(page.getByLabel(questionLabel(1))).toBeVisible({ timeout: 15000 });

    const answers = stack.getCheckpointAnswers(SKILL);
    expect(answers, 'checkpoint answers must be readable from the temp DB').not.toBeNull();
    expect(answers).toHaveLength(10);
    await fillCheckpointAnswers(page, answers as string[]);
    await page.getByRole('button', { name: /Submit checkpoint/i }).click();

    await expect(page.locator('.feedback')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.feedback')).toContainText(/Checkpoint passed/);
    await expect(page.locator('.feedback')).toContainText(/review is scheduled for tomorrow/i);
  });

  test('confirmation start is refused same-day (server guard) and the wait message is shown', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto(stack.baseUrl);
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });

    await page.getByRole('button', { name: /Continue Learning/i }).first().click();
    await expect(page.getByRole('heading', { name: /Counting objects/i })).toBeVisible();

    await page.getByRole('button', { name: /Start confirmation/i }).click();

    // The server refuses same-day confirmation; the UI must show the server message
    await expect(page.locator('.error-note')).toContainText(/later UTC date/i, { timeout: 15000 });
  });
});

test.describe('scheduled review (Edge, isolated stack)', () => {
  test('due review start + correct submit via keyboard', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });

    // Make the seeded schedule due today, then reload
    const today = new Date().toISOString().slice(0, 10);
    stack.setReviewDueToday(SKILL, today);
    await page.goto(stack.baseUrl);
    await expect(page.getByText(/Scheduled reviews/)).toBeVisible({ timeout: 30000 });
    await page.getByRole('button', { name: /Review now/i }).first().click();
    await expect(page.locator('.prompt-box')).toBeVisible({ timeout: 15000 });

    const answer = stack.getCurrentReviewAttemptAnswer();
    expect(answer, 'review attempt must be readable from the temp DB').not.toBeNull();

    const input = page.getByLabel('Your answer');
    await input.fill(answer as string);
    await input.press('Enter'); // keyboard submit path

    await expect(page.locator('.feedback')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.feedback')).toContainText(/Correct/i);
    await expect(page.locator('.feedback')).toContainText(/Next review due/i);
  });

  test('mobile viewport: review flow fits without horizontal overflow', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });

    const today = new Date().toISOString().slice(0, 10);
    stack.setReviewDueToday(SKILL, today);
    await page.goto(stack.baseUrl);
    await expect(page.getByText(/Scheduled reviews/)).toBeVisible({ timeout: 30000 });
    await page.getByRole('button', { name: /Review now/i }).first().click();
    await expect(page.locator('.prompt-box')).toBeVisible({ timeout: 15000 });

    const answer = stack.getCurrentReviewAttemptAnswer();
    await page.getByLabel('Your answer').fill(answer as string);
    await page.getByRole('button', { name: /Submit review/i }).click();
    await expect(page.locator('.feedback')).toBeVisible({ timeout: 15000 });

    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(scrollWidth).toBeLessThanOrEqual(375 + 2);
  });
});
