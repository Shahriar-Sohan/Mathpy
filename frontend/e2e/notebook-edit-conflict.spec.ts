// NOTES-08F: Notebook two-tab edit conflict (isolated Edge, 390x844).
//
// Runs on the isolated temporary SQLite stack: a fresh database, a temporary
// Next.js build pinned to the isolated backend origin, and free loopback
// ports. The shared production build and the live learner database are never
// touched.
//
// One synthetic note (never real learner data) is seeded through a real
// same-origin POST by tab one. The same note is opened in two pages of the
// same isolated context; both pages display rev 1 and both open Edit note.
// The first tab saves a distinct draft and wins the revision race. The second
// tab then attempts its own save against the stale rev 1: it must be refused
// with the visible conflict message, an untouched draft and, from the same
// origin, a detail fetch that shows the winner's body at rev 2 — with no raw
// error rendered. No mocking: the seed POST, both saves and the final detail
// GET all go through the loaded app's own same-origin /api rewrite.
import { test, expect, type Locator, type Page } from '@playwright/test';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

// Canonical lowercase UUID v4; never a real learner id. The fixture is plain
// ASCII with LF line endings so the title/body normalization is an identity —
// the stored text is what the browser submits.
const NOTE_ID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee';
const NOTE_TITLE = 'Edge conflict synthetic note';
const SEED_BODY =
  'Synthetic seed body, first line.\nSecond line of the synthetic seed.';
const FIRST_DRAFT = 'First-tab draft body.\nWritten by the first tab.';
const SECOND_DRAFT = 'Second-tab draft body.\nWritten by the second tab.';

// Local test DTO, mirroring the stored note record shape (lib/note-api.ts).
interface DetailRecord {
  note_id: string;
  title: string;
  body: string;
  revision: number;
}

let stack: IsolatedStack;

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

// List rows, scoped to the synthetic title so the New-note form's controls
// can never be mistaken for the row.
const noteRow = (page: Page): Locator =>
  page
    .getByRole('list', { name: 'Saved notes', exact: true })
    .getByRole('listitem')
    .filter({ hasText: NOTE_TITLE });

// The outer detail region (role=region, labelled by the row's toggle button
// text). The editor is a nested <section> with implicit role region too, so
// the outer region is selected by its title-carrying accessible name and the
// editor by its own 'Edit note' accessible name.
const noteRegion = (row: Locator): Locator =>
  row.getByRole('region', { name: new RegExp(NOTE_TITLE) });

const noteEditor = (row: Locator): Locator =>
  row.getByRole('region', { name: 'Edit note', exact: true });

async function bodyTextOf(region: Locator): Promise<string | null> {
  return region.evaluate((node) => {
    const divs = Array.from(node.querySelectorAll('div'));
    const body = divs.find(
      (d) => (d as HTMLElement).style.whiteSpace === 'pre-wrap',
    );
    return body ? body.textContent : null;
  });
}

// The detail is only ready once the pre-wrap body div renders the stored
// body — the region becoming visible does not imply the fetch is done.
async function waitForReadyDetail(row: Locator, expectedBody: string): Promise<void> {
  await expect
    .poll(() => bodyTextOf(noteRegion(row)), { timeout: 30000 })
    .toBe(expectedBody);
  await expect(noteRegion(row).getByText('rev 1', { exact: true })).toBeVisible();
}

// Fresh notebook page (no seeding — the seed happens once, in tab one), open
// the note detail and wait for the stored body to render.
async function openExistingNote(page: Page): Promise<Locator> {
  await page.goto(`${stack.baseUrl}/notebook`, { waitUntil: 'domcontentloaded' });
  await expect(
    page.getByRole('heading', { name: 'Notebook', level: 1 }),
  ).toBeVisible({ timeout: 60000 });

  const row = noteRow(page);
  await expect(row).toBeVisible({ timeout: 30000 });
  await row.getByRole('button', { name: /Show details/ }).click();
  await waitForReadyDetail(row, SEED_BODY);
  return row;
}

// Open the editor and wait for the prefilled draft to land — the ready
// contract for the edit surface.
async function openEditor(row: Locator): Promise<Locator> {
  await row.getByRole('button', { name: 'Edit note', exact: true }).click();
  const editor = noteEditor(row);
  await expect(editor).toBeVisible({ timeout: 30000 });
  await expect(
    editor.getByRole('textbox', { name: 'Note', exact: true }),
  ).toHaveValue(SEED_BODY);
  await expect(
    editor.getByRole('textbox', { name: 'Title', exact: true }),
  ).toHaveValue(NOTE_TITLE);
  return editor;
}

test.describe('notebook two-tab edit conflict (isolated Edge, 390x844)', () => {
  test('winner save wins the revision race; stale second tab is refused with draft preserved', async ({ browser }, testInfo) => {
    test.setTimeout(120_000);

    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
    });
    try {
      // Tab one owns the seeding.
      const pageA = await context.newPage();
      await pageA.goto(`${stack.baseUrl}/notebook`, { waitUntil: 'domcontentloaded' });
      await expect(
        pageA.getByRole('heading', { name: 'Notebook', level: 1 }),
      ).toBeVisible({ timeout: 60000 });

      // Fresh isolated database: the honest empty copy proves the list
      // fetch completed before anything is seeded.
      await expect(
        pageA.getByText('No notes saved yet.', { exact: true }),
      ).toBeVisible({ timeout: 30000 });

      // Seed through the page's own real same-origin POST (through the app's
      // /api rewrite), never a mock or a direct backend call.
      const seed = await pageA.evaluate(async (payload) => {
        const response = await fetch('/api/notes', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        return { status: response.status, body: await response.json() };
      }, { note_id: NOTE_ID, title: NOTE_TITLE, body: SEED_BODY });
      expect(seed.status, `seed POST body: ${JSON.stringify(seed.body)}`).toBe(200);
      expect(seed.body).toMatchObject({
        note_id: NOTE_ID,
        revision: 1,
        title: NOTE_TITLE,
        body: SEED_BODY,
      });

      // Reload: tab one re-fetches the list and shows the seeded row.
      await pageA.reload({ waitUntil: 'domcontentloaded' });
      await expect(
        pageA.getByRole('heading', { name: 'Notebook', level: 1 }),
      ).toBeVisible({ timeout: 60000 });
      const rowA = await openExistingNote(pageA);
      const editorA = await openEditor(rowA);

      // Tab two is an independent fresh navigation of the same context (the
      // seed above is never re-run).
      const pageB = await context.newPage();
      const rowB = await openExistingNote(pageB);
      const editorB = await openEditor(rowB);

      // Both tabs display the same initial rev before either saves.
      await expect(noteRegion(rowA).getByText('rev 1', { exact: true })).toBeVisible({ timeout: 30000 });
      await expect(noteRegion(rowB).getByText('rev 1', { exact: true })).toBeVisible({ timeout: 30000 });

      // Tab one fills its textarea with its distinct draft and saves.
      const textareaA = editorA.getByRole('textbox', { name: 'Note', exact: true });
      await textareaA.fill(FIRST_DRAFT);
      await expect(textareaA).toHaveValue(FIRST_DRAFT);
      await editorA.getByRole('button', { name: 'Save changes', exact: true }).click();

      // The save is announced, and tab one lands on the winner record:
      // rev 2 and the first draft body.
      await expect(
        pageA.getByText('Changes saved.', { exact: true }),
      ).toBeAttached({ timeout: 30000 });
      await expect
        .poll(() => bodyTextOf(noteRegion(rowA)), { timeout: 30000 })
        .toBe(FIRST_DRAFT);
      await expect(noteRegion(rowA).getByText('rev 2', { exact: true })).toBeVisible();

      // Tab two then attempts its own save against the stale rev 1.
      const textareaB = editorB.getByRole('textbox', { name: 'Note', exact: true });
      await textareaB.fill(SECOND_DRAFT);
      await expect(textareaB).toHaveValue(SECOND_DRAFT);
      await editorB.getByRole('button', { name: 'Save changes', exact: true }).click();

      // The refusal is visible, scoped to the editor, and the draft is preserved.
      const conflictAlert = editorB.getByRole('alert');
      await expect(conflictAlert).toBeVisible({ timeout: 30000 });
      await expect(conflictAlert).toHaveText(
        'This note changed elsewhere. Your draft is still here.',
      );
      await expect(textareaB).toHaveValue(SECOND_DRAFT);

      // The edit surface is still mounted with the draft intact: no reload,
      // no silent overwrite of the second tab's unsaved text.
      await expect(editorB).toBeVisible();

      // Same-origin detail fetch: the winner's body at rev 2, no raw error.
      const detail: { status: number; body: DetailRecord } = await pageB.evaluate(async (id) => {
        const response = await fetch(`/api/notes/${id}`, { cache: 'no-store' });
        return { status: response.status, body: await response.json() };
      }, NOTE_ID);
      expect(detail.status).toBe(200);
      expect(detail.body).toMatchObject({
        note_id: NOTE_ID,
        revision: 2,
        title: NOTE_TITLE,
        body: FIRST_DRAFT,
      });

      // Nothing raw leaks into the page: no backend detail, no generic error.
      const bodyText = await pageB.locator('body').innerText();
      expect(bodyText).not.toContain('notebook note revision is stale');
      expect(bodyText).not.toContain('Could not save the note');

      // Optional: the row must not widen the 390px layout.
      const scrollWidth = await pageB.evaluate(
        () => document.documentElement.scrollWidth,
      );
      expect(scrollWidth).toBeLessThanOrEqual(392);

      // Synthetic evidence for a later run.
      await pageA.screenshot({
        path: testInfo.outputPath('notebook-edit-conflict-winner-390.png'),
        fullPage: true,
      });
      await pageB.screenshot({
        path: testInfo.outputPath('notebook-edit-conflict-conflict-390.png'),
        fullPage: true,
      });
    } finally {
      await context.close();
    }
  });
});
