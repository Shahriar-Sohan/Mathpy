// Edge e2e regression for the read-only scholarship deadline list (AWARD06-C).
//
// Runs on the isolated temporary SQLite stack: a fresh database, a temporary
// Next.js build pinned to the isolated backend origin, and free loopback
// ports. The shared production build and the live learner database are never
// touched.
//
// The fresh database must show honest empty copy. One exact-time deadline is
// then seeded through the loaded page's own real same-origin JSON POST
// (fetch('/api/scholarships/deadlines') through the Next rewrite) — no mocked
// route, no simulated API and no form. After a reload the list must show the
// award, its source and the original offset-aware instant verbatim, with no
// conversion away from +05:30. The populated list must also fit 390px without
// horizontal overflow.
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

// Canonical offset-aware instant: stored and displayed exactly as supplied.
const SEED_DEADLINE = {
  award_id: 'award06-exact-time',
  display_name: 'Award 06 exact-time sample',
  precision: 'instant',
  iso_value: '2027-03-14T09:30:00+05:30',
  source: { reference: 'award06-notice.pdf', version: '2027-01-05' },
} as const;

let stack: IsolatedStack;

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

async function openScholarships(page: Page) {
  // Enter through Today's real Scholarship deadlines link by keyboard, never a
  // direct route open: the learner-facing entry point is part of the regression.
  await page.goto(stack.baseUrl, { waitUntil: 'domcontentloaded' });
  await expect(
    page.getByRole('button', { name: /Continue Learning/i }).first(),
  ).toBeVisible({ timeout: 60000 });

  const link = page.getByRole('link', { name: 'Scholarship deadlines', exact: true });
  await expect(link).toHaveAttribute('href', '/scholarships');
  await link.focus();
  await page.keyboard.press('Enter');

  await expect(page).toHaveURL(/\/scholarships$/);
  await expect(
    page.getByRole('heading', { name: 'Scholarship deadlines', level: 1 }),
  ).toBeVisible({ timeout: 60000 });
}

test.describe('scholarship deadline list (isolated Edge)', () => {
  test('fresh database is honestly empty, then one exact-time record survives reload verbatim at 390px', async ({ page }, testInfo) => {
    test.setTimeout(120_000);

    await page.setViewportSize({ width: 1280, height: 800 });
    await openScholarships(page);

    // Fresh isolated database: honest empty copy, no fabricated rows.
    await expect(
      page.getByText('No deadlines saved yet.', { exact: true }),
    ).toBeVisible({ timeout: 30000 });
    await expect(
      page.getByRole('list', { name: 'Saved scholarship deadlines' }),
    ).toHaveCount(0);

    // Seed one record through the page's real same-origin JSON endpoint.
    // page.evaluate runs in the loaded page, so the POST goes through the
    // application's own /api rewrite exactly as a browser client would.
    const seed = await page.evaluate(async (payload) => {
      const response = await fetch('/api/scholarships/deadlines', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      return { status: response.status, body: await response.json() };
    }, SEED_DEADLINE);

    expect(seed.status, `seed POST body: ${JSON.stringify(seed.body)}`).toBe(200);
    expect(seed.body).toMatchObject(SEED_DEADLINE);
    expect(seed.body).toMatchObject({ payload_version: 1 });

    await page.reload();

    const list = page.getByRole('list', { name: 'Saved scholarship deadlines' });
    const row = list
      .getByRole('listitem')
      .filter({ hasText: SEED_DEADLINE.display_name });

    await expect(row).toBeVisible({ timeout: 30000 });
    await expect(list.getByRole('listitem')).toHaveCount(1);
    await expect(
      page.getByText('No deadlines saved yet.', { exact: true }),
    ).toHaveCount(0);

    // Award, source and precision label are shown as stored.
    await expect(row.getByText('Exact time', { exact: true })).toBeVisible();
    await expect(row).toContainText(SEED_DEADLINE.source.reference);
    await expect(row).toContainText(`version ${SEED_DEADLINE.source.version}`);

    // The original offset-aware instant is displayed verbatim: same text,
    // same dateTime attribute, still +05:30 — never normalized to UTC.
    const instant = row.locator('time');
    await expect(instant).toHaveCount(1);
    await expect(instant).toHaveText(SEED_DEADLINE.iso_value);
    await expect(instant).toHaveAttribute('datetime', SEED_DEADLINE.iso_value);
    await expect(row.getByText(SEED_DEADLINE.iso_value, { exact: true })).toBeVisible();
    await expect(row).not.toContainText('2027-03-14T04:00:00');

    // 390px: the long stored instant must wrap, not widen the page.
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(row).toBeVisible();
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(scrollWidth).toBeLessThanOrEqual(390 + 2);

    // Rendered evidence for Astra at the already-checked 390px viewport:
    // a full-page capture and a small DOM snapshot, both scoped to the
    // synthetic isolated fixture (never the live learner database).
    await page.screenshot({
      path: testInfo.outputPath('scholarship-list-390-full.png'),
      fullPage: true,
    });

    const viewport = await page.evaluate(() => ({
      width: window.innerWidth,
      height: window.innerHeight,
    }));
    const headings = await page.locator('h1, h2, h3').evaluateAll((nodes) =>
      nodes.map((node) => ({
        tag: node.tagName.toLowerCase(),
        text: (node.textContent ?? '').trim(),
      })),
    );
    const domSnapshot = {
      viewport,
      scrollWidth,
      headings,
      deadlineText: (await row.innerText()).trim(),
    };
    fs.writeFileSync(
      testInfo.outputPath('scholarship-list-390-dom.json'),
      JSON.stringify(domSnapshot, null, 2),
    );
  });
});
