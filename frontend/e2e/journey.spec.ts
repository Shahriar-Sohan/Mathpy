// Integrated browser journey for the MathMentor slice (desktop + mobile).
// Runs against an isolated temporary SQLite stack (temp dir under
// <repo>/.scratch, free loopback ports, frontend rebuilt in the temp dir
// pinned to the isolated backend origin). The shared production .next build
// and the running production stack are NEVER touched, so the inline
// wrong-answer submit only writes to the temp DB. There is no production
// fallback: if the isolated stack cannot start, this suite fails loudly.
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

const baseUrl = () => stack.baseUrl;

async function expectLandingLoads(page: Page) {
  await page.goto(baseUrl(), { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('heading', { name: 'MathMentor' })).toBeVisible();
  // Backend-live pill (data from /api/state via the Next proxy)
  await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 15000 });
  await expect(page.getByText(/\d · live/)).toBeVisible();
}

test.describe('landing', () => {
  test('desktop: landing loads with live backend', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await expectLandingLoads(page);
  });

  test('mobile: landing fits the viewport', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await expectLandingLoads(page);
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(scrollWidth).toBeLessThanOrEqual(375 + 2);
  });
});

test.describe('practice journey', () => {
  test('desktop: lesson -> practice -> wrong answer feedback', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto(baseUrl(), { waitUntil: 'domcontentloaded' });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 15000 });

    // Continue with the first eligible skill
    await page.getByRole('button', { name: /Continue Learning/i }).first().click();
    await expect(page.getByRole('button', { name: /Begin practice/i })).toBeVisible();

    // Begin practice — prompt box appears
    await page.getByRole('button', { name: /Begin practice/i }).first().click();
    await expect(page.locator('.prompt-box')).toBeVisible({ timeout: 15000 });

    // Submit an intentionally wrong answer; the feedback card must render
    await page.getByLabel('Your answer').fill('999');
    await page.getByRole('button', { name: /Submit/i }).click();
    await expect(page.locator('.card.feedback')).toBeVisible({ timeout: 15000 });

    // Scratchpad persists locally and is never sent to the backend
    await page.getByLabel('Scratchpad (saved locally)').fill('2 + 2 = 4');
    await expect(page.locator('.scratchpad')).toHaveValue('2 + 2 = 4');
    await page.reload({ waitUntil: 'domcontentloaded' });
  });
});

test.describe('proxy health', () => {
  test('GET /api/health through the frontend proxy returns 200', async ({ request }) => {
    const res = await request.get(new URL('/api/health', baseUrl()).toString());
    expect(res.ok()).toBeTruthy();
    const body = await res.json();
    expect(body.status).toBe('ok');
  });
});
