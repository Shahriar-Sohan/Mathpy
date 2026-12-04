// Edge e2e regression for the scholarship deadline form (AWARD06-G).
//
// Runs on the isolated temporary SQLite stack: a fresh database, a temporary
// Next.js build pinned to the isolated backend origin, and free loopback
// ports, in a 390px viewport. The shared production build and the live learner
// database are never touched.
//
// One real mobile-width save: open /scholarships, fill the Award name, pick
// the native "Date only" date (2027-01-21) with a source reference and version,
// submit Save deadline, and verify the confirmation and exactly one matching
// row with the exact stored date. After a reload the same single row must
// reappear verbatim. The full page must fit 390px with no horizontal overflow.
import { test, expect, type Page } from '@playwright/test';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

const FORM_DATA = {
  display_name: 'Award 06 mobile form sample',
  precision: 'date' as const,
  iso_value: '2027-01-21',
  source: { reference: 'award06-form-notice.pdf', version: '2027-02-01' },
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
  // Enter through Today's real Scholarship deadlines link by keyboard, never
  // a direct route open: the learner-facing entry point is part of the
  // regression, same as the list spec.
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

test.describe('scholarship deadline form (isolated Edge, mobile width)', () => {
  test('one real 390px save and reload through the form', async ({ page }, testInfo) => {
    test.setTimeout(120_000);

    await page.setViewportSize({ width: 390, height: 844 });
    await openScholarships(page);

    // Fresh isolated database: honest empty copy, nothing rendered yet.
    const list = page.getByRole('list', { name: 'Saved scholarship deadlines' });
    await expect(
      page.getByText('No deadlines saved yet.', { exact: true }),
    ).toBeVisible({ timeout: 30000 });
    await expect(list).toHaveCount(0);

    // Fill the form the way a learner does at 390px.
    await page.getByLabel('Award name').fill(FORM_DATA.display_name);
    await page.getByLabel('Deadline precision').selectOption('date');
    await page.getByLabel('Date').fill(FORM_DATA.iso_value);
    await page.getByLabel('Source reference').fill(FORM_DATA.source.reference);
    await page.getByLabel('Source version').fill(FORM_DATA.source.version);

    await page.getByRole('button', { name: 'Save deadline' }).click();

    // Confirmation: the saved record is announced, never a silent save.
    await expect(
      page.getByRole('status').filter({ hasText: 'Deadline saved.' }),
    ).toBeVisible({ timeout: 30000 });

    // Exactly one matching row appears with the exact stored date.
    const row = list.getByRole('listitem').filter({ hasText: FORM_DATA.display_name });
    await expect(row).toBeVisible({ timeout: 30000 });
    await expect(list.getByRole('listitem')).toHaveCount(1);
    await expect(row).toContainText('Date only');
    const instant = row.locator('time');
    await expect(instant).toHaveCount(1);
    await expect(instant).toHaveText(FORM_DATA.iso_value);
    await expect(instant).toHaveAttribute('datetime', FORM_DATA.iso_value);
    await expect(row).toContainText(FORM_DATA.source.reference);
    await expect(row).toContainText(`version ${FORM_DATA.source.version}`);

    // Reload: the same single record must reappear verbatim, not duplicated.
    await page.reload();
    await expect(
      page.getByRole('heading', { name: 'Scholarship deadlines', level: 1 }),
    ).toBeVisible({ timeout: 60000 });

    const reloadedRow = list.getByRole('listitem').filter({ hasText: FORM_DATA.display_name });
    await expect(reloadedRow).toBeVisible({ timeout: 30000 });
    await expect(list.getByRole('listitem')).toHaveCount(1);
    await expect(reloadedRow).toContainText('Date only');
    await expect(reloadedRow).toContainText(FORM_DATA.iso_value);
    const reloadedInstant = reloadedRow.locator('time');
    await expect(reloadedInstant).toHaveCount(1);
    await expect(reloadedInstant).toHaveText(FORM_DATA.iso_value);
    await expect(reloadedInstant).toHaveAttribute('datetime', FORM_DATA.iso_value);
    await expect(reloadedRow).toContainText(FORM_DATA.source.reference);
    await expect(reloadedRow).toContainText(`version ${FORM_DATA.source.version}`);
    await expect(
      page.getByText('No deadlines saved yet.', { exact: true }),
    ).toHaveCount(0);

    // 390px: the page must not widen the viewport.
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(scrollWidth).toBeLessThanOrEqual(392);

    // Rendered evidence for Astra: a full-page capture at 390px, scoped to
    // the synthetic isolated fixture (never the live learner database).
    await page.screenshot({
      path: testInfo.outputPath('scholarship-form-390-full.png'),
      fullPage: true,
    });
  });
});
