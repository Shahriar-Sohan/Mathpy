// Mobile-width Notebook save-and-read journey regression (NOTES-06A).
//
// Runs on the isolated temporary SQLite stack: a fresh database, a temporary
// Next.js build pinned to the isolated backend origin, and free loopback
// ports. The shared production build and the live learner database are never
// touched.
//
// One learner-facing entry: from Today by keyboard (the Continue Learning
// control must still be present) into the Notebook. The fresh database must
// show honest empty copy, then one real save through the actual New note
// form — title and textarea, two lines including literal HTML-looking text —
// must land as exactly one row. Toggling the row open by keyboard must show
// the region with its accessible name, the literal body with line breaks and
// no element interpretation. A reload must keep the note, and reopening it
// must render the same literal body. The page must fit 390x844 with no
// horizontal overflow, and the page must throw no uncaught pageerror on the
// whole path.
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

// Synthetic fixture only — never real learner data. The body is two lines
// including literal HTML-looking text that must be rendered verbatim.
const NOTE_TITLE = 'Edge journey synthetic note';
const NOTE_BODY =
  "Line one: <script>alert('not executed')</script> — about <b>bold</b> text\n" +
  "Line two: plain <em>html-looking</em> line, never interpreted";

let stack: IsolatedStack;

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

async function openNotebookByKeyboard(page: Page) {
  await page.goto(stack.baseUrl, { waitUntil: 'domcontentloaded' });

  // Today's Continue Learning control must still be present — the journey
  // enters the Notebook by its own link, never by leaving the learner stuck.
  await expect(
    page.getByRole('button', { name: /Continue Learning/i }).first(),
  ).toBeVisible({ timeout: 60000 });

  const link = page.getByRole('link', { name: 'Notebook', exact: true });
  await expect(link).toHaveAttribute('href', '/notebook');
  // Enter through Today's real Notebook link by keyboard — not a direct
  // route open: the learner-facing entry point is part of the regression.
  await link.focus();
  await page.keyboard.press('Enter');

  await expect(page).toHaveURL(/\/notebook$/);
  await expect(
    page.getByRole('heading', { name: 'Notebook', level: 1 }),
  ).toBeVisible({ timeout: 60000 });
}

interface DomEvidence {
  viewport: { innerWidth: number; innerHeight: number };
  documentScrollWidth: number;
  headings: Array<{ tag: string; text: string }>;
  rowCount: number;
  rowTitle: string;
  toggle: { id: string | null; ariaExpanded: string | null };
  region: { id: string | null; ariaLabelledBy: string | null };
  bodyText: string | null;
}

test.describe('notebook save-and-read journey (isolated Edge, 390x844)', () => {
  test('keyboard entry, real save, keyboard open, reload persistence — no overflow, no pageerror', async ({ page }, testInfo) => {
    test.setTimeout(120_000);

    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(String(err)));

    await page.setViewportSize({ width: 390, height: 844 });
    await openNotebookByKeyboard(page);

    // Fresh isolated database: honest empty copy, no fabricated rows.
    await expect(
      page.getByText('No notes saved yet.', { exact: true }),
    ).toBeVisible({ timeout: 30000 });
    const list = page.getByRole('list', { name: 'Saved notes' });
    await expect(list).toHaveCount(0);

    // Real form save: fill the title and the note textarea, then submit via
    // the keyboard (Tab to the real submit button, Enter). No mocking.
    await page.getByLabel('Title').fill(NOTE_TITLE);
    await page.getByRole('textbox', { name: 'Note', exact: true }).fill(NOTE_BODY);
    await page.getByRole('button', { name: 'Save note' }).focus();
    await page.keyboard.press('Enter');

    // Verified save: the success status lands and exactly one row appears.
    await expect(
      page.getByText('Note saved.', { exact: true }),
    ).toBeVisible({ timeout: 30000 });
    await expect(list).toHaveCount(1);
    const row = list.getByRole('listitem');
    await expect(row).toBeVisible();
    await expect(row).toContainText(NOTE_TITLE);

    // Toggle the note open by keyboard and verify the region's structure.
    const toggle = row.getByRole('button');
    await toggle.focus();
    await page.keyboard.press('Enter');

    await expect(toggle).toHaveAttribute('aria-expanded', 'true', { timeout: 30000 });
    const toggleId = await toggle.getAttribute('id');
    expect(toggleId).toBeTruthy();

    const region = row.getByRole('region');
    await expect(region).toBeVisible({ timeout: 30000 });
    await expect(region).toHaveAttribute('aria-labelledby', toggleId as string);
    // The region's accessible name comes from the labelled toggle — the
    // journey-synthetic title must be part of it.
    await expect(region).toHaveAccessibleName(new RegExp(NOTE_TITLE));

    // The stored body is rendered verbatim: literal text, literal line
    // breaks, and no element interpretation of the HTML-looking payload.
    // Readiness is not implied by the region becoming visible — the detail
    // fetch is still in flight — so the exact-text assertion polls the real
    // DOM until the pre-wrap body div renders with the stored body.
    const bodyOf = async (el: ReturnType<typeof row.getByRole>) =>
      el.evaluate((node) => {
        const divs = Array.from(node.querySelectorAll('div'));
        const body = divs.find(
          (d) => (d as HTMLElement).style.whiteSpace === 'pre-wrap',
        );
        return body ? body.textContent : null;
      });
    await expect
      .poll(() => bodyOf(region), { timeout: 30000 })
      .toBe(NOTE_BODY);

    const interpreted = await region.evaluate((node) => ({
      tags: Array.from(node.querySelectorAll('*')).map(
        (n) => n.tagName.toLowerCase(),
      ),
      hostile: node.querySelectorAll(
        'script, iframe, embed, object, img, link, style, b, i, em, strong',
      ).length,
    }));
    expect(interpreted.tags.every((t) => t === 'div')).toBe(true);
    expect(interpreted.hostile).toBe(0);

    // Reload keeps the note; reopen by keyboard and expect the same body.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(
      page.getByRole('heading', { name: 'Notebook', level: 1 }),
    ).toBeVisible({ timeout: 60000 });
    await expect(list.getByRole('listitem')).toHaveCount(1);

    const toggleAfterReload = row.getByRole('button');
    await toggleAfterReload.focus();
    await page.keyboard.press('Enter');
    await expect(toggleAfterReload).toHaveAttribute(
      'aria-expanded',
      'true',
      { timeout: 30000 },
    );
    const regionAfterReload = row.getByRole('region');
    await expect(regionAfterReload).toBeVisible({ timeout: 30000 });
    // Same readiness contract as the initial disclosure: the region is
    // visible while the detail fetch is still in flight, so poll the real
    // DOM for the exact stored body before checking it.
    await expect
      .poll(() => bodyOf(regionAfterReload), { timeout: 30000 })
      .toBe(NOTE_BODY);
    const reloadedBodyText = await bodyOf(regionAfterReload);

    // 390x844: the long body must wrap, not widen the page.
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(scrollWidth).toBeLessThanOrEqual(390 + 2);

    // Rendered evidence scoped to the synthetic isolated fixture.
    await page.screenshot({
      path: testInfo.outputPath('notebook-journey-390-full.png'),
      fullPage: true,
    });

    const viewport = await page.evaluate(() => ({
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
    }));
    const headings = await page.locator('h1, h2, h3').evaluateAll((nodes) =>
      nodes.map((node) => ({
        tag: node.tagName.toLowerCase(),
        text: (node.textContent ?? '').trim(),
      })),
    );
    const rowTitle = await row.getByRole('button').textContent();
    const toggleIdAfter = await row.getByRole('button').getAttribute('id');
    const regionId = await regionAfterReload.getAttribute('id');
    const evidence: DomEvidence = {
      viewport,
      documentScrollWidth: scrollWidth,
      headings,
      rowCount: await row.count(),
      rowTitle: (rowTitle ?? '').trim(),
      toggle: {
        id: toggleIdAfter,
        ariaExpanded: await row.getByRole('button').getAttribute('aria-expanded'),
      },
      region: {
        id: regionId,
        ariaLabelledBy: await regionAfterReload.getAttribute('aria-labelledby'),
      },
      bodyText: reloadedBodyText,
    };
    fs.writeFileSync(
      testInfo.outputPath('notebook-journey-390-dom.json'),
      JSON.stringify(evidence, null, 2),
    );

    // Nothing threw on the whole path.
    expect(pageErrors).toEqual([]);
  });
});
