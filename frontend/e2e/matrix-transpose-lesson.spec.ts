// CBSE12-MAT-02Q: browser acceptance spec for the gated "Transposing a matrix"
// lesson and its accessible native transpose tables, on the 320x844 mobile
// viewport.
//
// The exact skill sn.unit-ii.matrix-transpose is graph v7 content whose sole
// prerequisite is sn.unit-ii.matrix-entry. The default graph does not expose it
// fully played until that prerequisite is mastered, so the first real GET is
// 403 today and this spec is locked at that gate until the prerequisites are
// seeded through the real Store. No skip, mock or bypass may paper over that
// gate.
//
// One isolated Edge case on e2e/stack.ts: temp DB under <repo>/.scratch, free
// loopback ports, temp Next build pinned to the isolated backend. Shared DB,
// the :3100 stack and the production .next build are never touched.
//
// 1. At 320x844, graph v7: direct GET /api/skills/sn.unit-ii.matrix-transpose
//    is 403 before seeding (locked, not unknown).
// 2. counting -> equal-groups -> fraction-parts -> place-value ->
//    signed-number-order -> matrix-entry mastery is seeded ONLY into
//    stack.dbPath via the real Store (explicit argv/env) with a fake UTC
//    clock; real checkpoint/confirmation ids must exist and differ.
// 3. Reload, open the card by keyboard, verify heading, exact lesson DTO
//    transpose_visual, the paired native tables (exact captions, exact
//    contents, scoped headers), the first-row/first-column emphasis, the
//    visible legend, the worked answer, no horizontal overflow, no pageerror.
// 4. Begin practice by keyboard: no table/transpose_visual, answer inputMode
//    text, displayed prompt equals the public response; the labelled prompt
//    is parsed in TypeScript to compute the expected transpose independently;
//    the answer is typed with the keyboard, submitted with Enter, verified and
//    canonical parsed feedback present; widths <= 322, no pageerrors.
import { test, expect, type Page, type TestInfo, type Locator } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';
const SKILL_ID = 'sn.unit-ii.matrix-transpose';
const SKILL_TITLE = 'Transposing a matrix';
const ORIGINAL_CAPTION = 'Original: 2 rows × 3 columns';
const TRANSPOSED_CAPTION = 'Transposed: 3 rows × 2 columns';
const WORKED_TITLE = 'Example: transposing a 2 × 3 matrix';
const WORKED_PROMPT =
  'The original matrix is [[2, -1, 4], [0, 3, -2]], with 2 rows and 3 columns. What is its transpose? Write the transpose with a comma between columns, a semicolon between rows, and no brackets.';
const WORKED_ANSWER = '2, 0; -1, 3; 4, -2';
const LEGEND_TEXT = 'First row becomes first column.';
const PRACTICE_PROMPT_PATTERN =
  /^A matrix has [23] rows and [23] columns\. Row 1: [\d, -]+\. Row 2: [\d, -]+\.( Row 3: [\d, -]+\.)? What is its transpose\?/;
const VIEWPORT_WIDTH = 320;
const MAX_DOCUMENT_WIDTH = VIEWPORT_WIDTH + 2;

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

let stack: IsolatedStack;

// Real Store on the disposable DB only. The fake clock moves one UTC day per
// confirmation. Every id is read back from the Store, checked against its
// skill/kind, and asserted distinct.
const SEED_SKILLS = [
  'sn.counting',
  'sn.equal_groups',
  'sn.fraction_parts',
  'sn.place_value',
  'sn.signed_number_order',
  'sn.unit-ii.matrix-entry',
];

const SEED_SCRIPT = `
import json, os, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from mathmentor.store import Store

db_env = os.environ.get("MATHMENTOR_DB_PATH", "")
argv_db = sys.argv[1] if len(sys.argv) > 1 else ""
assert db_env and argv_db, "explicit MATHMENTOR_DB_PATH and argv[1] required"
db_path = Path(db_env).resolve()
assert Path(argv_db).resolve() == db_path, (argv_db, db_env)

class FakeClock:
    def __init__(self):
        self._dt = datetime(2026, 1, 1, 9, 0, 0, tzinfo=timezone.utc)
    def __call__(self):
        return self._dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    def advance_day(self):
        self._dt += timedelta(days=1)

clock = FakeClock()
store = Store(db_path=db_path, clock=clock)
assert store.db_path.resolve() == db_path

def pass_checkpoint(skill_id, kind):
    started = store.start_checkpoint(skill_id, kind=kind)
    checkpoint_id = started["id"]
    assert isinstance(checkpoint_id, str) and checkpoint_id.startswith("ck_"), checkpoint_id
    stored = store.get_checkpoint(checkpoint_id)
    assert stored and stored["skill_id"] == skill_id and stored["kind"] == kind, stored
    questions = store.checkpoint_private(checkpoint_id)
    assert len(questions) == 10, (skill_id, kind, len(questions))
    result = store.submit_checkpoint(checkpoint_id, [q["answer_value"] for q in questions])
    assert result["passed"] and result["score"] == 10, (skill_id, kind, result)
    return checkpoint_id

ids = {}
for skill_id in (
${SEED_SKILLS.map((id) => `    "${id}",`).join('\n')}
):
    checkpoint_id = pass_checkpoint(skill_id, "checkpoint")
    clock.advance_day()
    confirmation_id = pass_checkpoint(skill_id, "confirmation")
    assert checkpoint_id != confirmation_id, skill_id
    confirmed = store.get_checkpoint(confirmation_id)
    assert confirmed["kind"] == "confirmation" and confirmed["passed"] == 1, confirmed
    assert store.mastered(skill_id) is True, skill_id
    ids[skill_id] = {"checkpoint": checkpoint_id, "confirmation": confirmation_id}

print("SEEDED " + json.dumps({
    "db_path": str(store.db_path),
    "mastered": {skill_id: store.mastered(skill_id) for skill_id in ids},
    "ids": ids,
    "matrix_entry_lock_reason": store.lock_reason("sn.unit-ii.matrix-entry"),
    "matrix_transpose_lock_reason": store.lock_reason("sn.unit-ii.matrix-transpose"),
}))
`;

interface SeedEvidence {
  db_path: string;
  mastered: Record<string, boolean>;
  ids: Record<string, { checkpoint: string; confirmation: string }>;
  matrix_entry_lock_reason: string | null;
  matrix_transpose_lock_reason: string | null;
}

interface LessonPayload {
  title: string;
  lesson: {
    transpose_visual?: { original: number[][]; transposed: number[][] };
    steps?: string[];
  } | null;
  worked_example: { title?: string; prompt?: string; answer?: string } | null;
}

interface PracticePayload {
  prompt: string;
  attempt_id: string;
  [key: string]: unknown;
}

interface SubmitPayload {
  correct: boolean;
  verified: boolean;
  graded: boolean;
  parsed: string | null;
  [key: string]: unknown;
}

function seedPrerequisites(): SeedEvidence {
  // Fail closed on isolation before any write.
  expect(fs.existsSync(stack.python), `venv python missing at ${stack.python}`).toBe(true);
  expect(
    path.resolve(stack.dbPath).startsWith(path.resolve(projectRoot, '.scratch') + path.sep),
    `refusing a non-isolated DB path: ${stack.dbPath}`,
  ).toBe(true);

  const run = spawnSync(stack.python, ['-c', SEED_SCRIPT, stack.dbPath], {
    cwd: projectRoot,
    env: {
      ...process.env,
      PYTHONPATH: path.join(projectRoot, 'src'),
      MATHMENTOR_DB_PATH: stack.dbPath,
      PYTHONUTF8: '1',
      PYTHONDONTWRITEBYTECODE: '1',
    },
    encoding: 'utf8',
    timeout: 120_000,
    maxBuffer: 16 * 1024 * 1024,
  });
  if (run.error) throw run.error;
  expect(run.status, `${run.stdout}\n${run.stderr}`).toBe(0);
  const line = run.stdout.split(/\r?\n/).find((entry) => entry.startsWith('SEEDED '));
  if (!line) throw new Error(`seeding produced no evidence line:\n${run.stdout}\n${run.stderr}`);
  return JSON.parse(line.slice('SEEDED '.length)) as SeedEvidence;
}

// Parses the labelled rows from the public practice prompt and returns the
// matrix; the stated dimensions are cross-checked against the labels. The
// canonical transpose answer is then computed independently.
function parseLabelledPrompt(prompt: string): number[][] {
  const dims = prompt.match(/^A matrix has (\d+) rows and (\d+) columns\./);
  if (!dims) throw new Error(`prompt is missing its stated dimensions: ${prompt}`);
  const labelled: number[][] = [];
  const rowPattern = /Row (\d+):\s*([\d,\s-]+?)\./g;
  let match: RegExpExecArray | null;
  while ((match = rowPattern.exec(prompt)) !== null) {
    const values = match[2].split(',').map((cell) => Number(cell.trim()));
    if (values.some((v) => !Number.isInteger(v))) {
      throw new Error(`unparseable row in prompt: ${match[0]}`);
    }
    labelled.push(values);
  }
  if (labelled.length === 0) throw new Error(`no labelled rows in prompt: ${prompt}`);
  const width = labelled[0].length;
  if (labelled.some((row) => row.length !== width)) throw new Error('ragged labelled rows in prompt');
  if (labelled.length !== Number(dims[1]) || width !== Number(dims[2])) {
    throw new Error(
      `stated dimensions (${dims[1]}x${dims[2]}) do not match labelled rows (${labelled.length}x${width})`,
    );
  }
  return labelled;
}

function transposeAnswer(rows: number[][]): string {
  const transposed = rows[0].map((_, column) => rows.map((row) => row[column]));
  return transposed.map((row) => row.map(String).join(', ')).join('; ');
}

interface TableShape {
  caption: string | null;
  colHeaders: { text: string; scope: string | null; outlined: boolean }[];
  rowHeaders: { text: string; scope: string | null; outlined: boolean }[];
  rows: string[][];
  outlinedCells: number;
}

async function tableShape(table: Locator): Promise<TableShape> {
  return table.evaluate((el) => {
    const html = el as HTMLElement;
    const headCells = Array.from(html.querySelectorAll<HTMLElement>('thead th')).map((th) => ({
      text: (th.textContent ?? '').trim(),
      scope: th.getAttribute('scope'),
      outlined: th.style.outline.includes('4px'),
    }));
    const rowHeaderCells = Array.from(html.querySelectorAll<HTMLElement>('tbody th')).map((th) => ({
      text: (th.textContent ?? '').trim(),
      scope: th.getAttribute('scope'),
      outlined: th.style.outline.includes('4px'),
    }));
    const rows = Array.from(html.querySelectorAll<HTMLTableRowElement>('tbody tr')).map((tr) =>
      Array.from(tr.querySelectorAll<HTMLTableCellElement>('td')).map((td) => (td.textContent ?? '').trim()),
    );
    const outlinedCells = Array.from(html.querySelectorAll<HTMLTableCellElement>('tbody td')).filter(
      (td) => td.style.outline.includes('4px'),
    ).length;
    return {
      caption: html.querySelector('caption')?.textContent?.trim() ?? null,
      colHeaders: headCells,
      rowHeaders: rowHeaderCells,
      rows,
      outlinedCells,
    };
  });
}

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

// Asserts and returns the document width; on failure dumps the crossing
// descendants plus a screenshot so the actual 320px culprit is named.
async function expectNoOverflow(page: Page, testInfo: TestInfo, step: string): Promise<number> {
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  if (width > MAX_DOCUMENT_WIDTH) {
    const payload = await page.evaluate(() => {
      const vw = document.documentElement.clientWidth;
      const crossing = Array.from(document.querySelectorAll<HTMLElement>('body *'))
        .map((el) => {
          const r = el.getBoundingClientRect();
          const cs = getComputedStyle(el);
          return {
            tag: el.tagName.toLowerCase(),
            cls: (typeof el.className === 'string' ? el.className : '').slice(0, 140),
            right: Math.round(Math.max(r.right + window.scrollX, r.left + window.scrollX + el.scrollWidth)),
            width: Math.round(r.width * 10) / 10,
            scrollWidth: el.scrollWidth,
            minWidth: cs.minWidth,
            overflowX: cs.overflowX,
          };
        })
        .filter((entry) => entry.right > vw + 1)
        .sort((a, b) => b.right - a.right)
        .slice(0, 12);
      return { viewport: vw, documentScrollWidth: document.documentElement.scrollWidth, top: crossing };
    });
    fs.writeFileSync(
      testInfo.outputPath(`matrix-transpose-320-${step}-overflow.json`),
      JSON.stringify(payload, null, 2),
    );
    await page.screenshot({
      path: testInfo.outputPath(`matrix-transpose-320-${step}-overflow.png`),
      fullPage: true,
    });
  }
  expect(width).toBeLessThanOrEqual(MAX_DOCUMENT_WIDTH);
  return width;
}

// On failure, dumps the viewport, the page text and a screenshot so the
// precise 320px culprit is named.
async function writeFailureArtifacts(testInfo: TestInfo, page: Page, step: string): Promise<void> {
  try {
    const dom = await page.evaluate(() => ({
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
      documentScrollWidth: document.documentElement.scrollWidth,
      shellText: (document.querySelector('.shell')?.textContent ?? document.body.textContent ?? '').slice(0, 4000),
    }));
    fs.writeFileSync(testInfo.outputPath(`matrix-transpose-320-${step}-fail.json`), JSON.stringify(dom, null, 2));
    await page.screenshot({
      path: testInfo.outputPath(`matrix-transpose-320-${step}-fail.png`),
      fullPage: true,
    });
  } catch { /* best effort */ }
}

test.describe('transposing a matrix lesson (isolated Edge, 320x844)', () => {
  test('seeded prerequisites, keyboard lesson, paired native tables, worked answer, practice — no overflow, no pageerror', async ({ page }, testInfo) => {
    test.setTimeout(120_000);
    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(String(err)));

    try {
      await page.setViewportSize({ width: VIEWPORT_WIDTH, height: 844 });
      await page.goto(stack.baseUrl, { waitUntil: 'domcontentloaded' });
      await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible({ timeout: 60_000 });
      await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 30_000 });

      // 1. Before seeding: known but gated through the real frontend proxy.
      const stateResponse = await page.request.get(`${stack.baseUrl}/api/state`);
      expect(stateResponse.status()).toBe(200);
      const stateBody = (await stateResponse.json()) as { graph?: { version?: number } };
      expect(stateBody.graph?.version).toBe(7);

      const gated = await page.request.get(`${stack.baseUrl}/api/skills/${SKILL_ID}`);
      expect(gated.status()).toBe(403);
      const gatedDetail = String(((await gated.json()) as { detail?: string }).detail ?? '');
      expect(gatedDetail).not.toMatch(/unknown skill/i);
      expect(gatedDetail).toMatch(/locked|pending/i);

      // 2. Seed the six prerequisites in dependency order into ONLY stack.dbPath.
      const seeded = seedPrerequisites();
      expect(path.resolve(seeded.db_path)).toBe(path.resolve(stack.dbPath));
      for (const prereq of SEED_SKILLS) {
        expect(seeded.mastered[prereq], prereq).toBe(true);
        expect(seeded.ids[prereq].checkpoint).toMatch(/^ck_/);
        expect(seeded.ids[prereq].checkpoint).not.toBe(seeded.ids[prereq].confirmation);
      }
      expect(seeded.matrix_entry_lock_reason).toBeNull();
      expect(seeded.matrix_transpose_lock_reason).toBeNull();

      // 3. Reload Today — the same tab now sees the seeded mastery.
      await page.reload({ waitUntil: 'domcontentloaded' });
      await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible({ timeout: 60_000 });
      await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 30_000 });

      const transposeCard = page.locator('.card.skill-card').filter({
        has: page.getByRole('heading', { name: SKILL_TITLE, level: 3, exact: true }),
      });
      await expect(transposeCard).toHaveCount(1, { timeout: 60_000 });
      await expect(transposeCard.locator('.tag')).toHaveText('playable');

      const lessonResponsePromise = page.waitForResponse(
        (response) =>
          response.request().method() === 'GET' &&
          new URL(response.url()).pathname === `/api/skills/${SKILL_ID}`,
      );
      const openLesson = transposeCard.getByRole('button', { name: 'Open lesson', exact: true });
      await expect(openLesson).toBeVisible({ timeout: 30_000 });
      await openLesson.focus();
      await page.keyboard.press('Enter');

      const lessonResponse = await lessonResponsePromise;
      expect(lessonResponse.status()).toBe(200);
      const lessonBody = (await lessonResponse.json()) as LessonPayload;
      expect(lessonBody.title).toBe(SKILL_TITLE);
      expect(lessonBody.lesson?.transpose_visual).toEqual({
        original: [[2, -1, 4], [0, 3, -2]],
        transposed: [[2, 0], [-1, 3], [4, -2]],
      });
      expect(lessonBody.worked_example?.title).toBe(WORKED_TITLE);
      expect(lessonBody.worked_example?.prompt).toBe(WORKED_PROMPT);
      // The authored display text gives the answer, so this is only a prompt
      // comparison; the rendered answer is asserted in step 3's DOM check.
      expect(lessonBody.worked_example?.answer).toBe(WORKED_ANSWER);

      const lessonHeading = page.getByRole('heading', { name: SKILL_TITLE, level: 2, exact: true });
      await expect(lessonHeading).toBeVisible({ timeout: 30_000 });

      // The paired native tables are the accessible names for the figures.
      const originalTable = page.getByRole('table', { name: ORIGINAL_CAPTION });
      const transposedTable = page.getByRole('table', { name: TRANSPOSED_CAPTION });
      await expect(originalTable).toHaveCount(1, { timeout: 30_000 });
      await expect(transposedTable).toHaveCount(1);
      await expect(originalTable).toBeVisible();
      await expect(transposedTable).toBeVisible();

      const originalState = await tableShape(originalTable);
      const transposedState = await tableShape(transposedTable);

      // Exact captions and exact content, scoped headers.
      expect(originalState.caption).toBe(ORIGINAL_CAPTION);
      expect(transposedState.caption).toBe(TRANSPOSED_CAPTION);
      expect(originalState.colHeaders.map((h) => h.text)).toEqual(['Column 1', 'Column 2', 'Column 3']);
      expect(originalState.colHeaders.map((h) => h.scope)).toEqual(['col', 'col', 'col']);
      expect(originalState.rowHeaders.map((h) => h.text)).toEqual(['Row 1', 'Row 2']);
      expect(originalState.rowHeaders.map((h) => h.scope)).toEqual(['row', 'row']);
      expect(originalState.rows).toEqual([['2', '-1', '4'], ['0', '3', '-2']]);
      expect(transposedState.colHeaders.map((h) => h.text)).toEqual(['Column 1', 'Column 2']);
      expect(transposedState.colHeaders.map((h) => h.scope)).toEqual(['col', 'col']);
      expect(transposedState.rowHeaders.map((h) => h.text)).toEqual(['Row 1', 'Row 2', 'Row 3']);
      expect(transposedState.rowHeaders.map((h) => h.scope)).toEqual(['row', 'row', 'row']);
      expect(transposedState.rows).toEqual([['2', '0'], ['-1', '3'], ['4', '-2']]);

      // First row of the original and first column of the transpose are emphasized.
      expect(originalState.outlinedCells).toBe(3); // the whole first row
      expect(originalState.rowHeaders[0].outlined).toBe(true);
      expect(originalState.rowHeaders[1].outlined).toBe(false);
      expect(transposedState.outlinedCells).toBe(3); // the whole first column
      expect(transposedState.colHeaders[0].outlined).toBe(true);
      expect(transposedState.colHeaders[1].outlined).toBe(false);
      expect(transposedState.rowHeaders.every((h) => !h.outlined)).toBe(true);

      // Visible legend.
      const legend = page.locator('.lesson figure figcaption');
      await expect(legend).toHaveCount(1);
      await expect(legend).toContainText(LEGEND_TEXT);
      await expect(legend).toBeVisible();

      // Worked example: exact authored prompt, visible answer, never the unrendered title.
      const example = page.locator('.example');
      await expect(example).toBeVisible();
      await expect(example).toContainText(WORKED_PROMPT);
      await expect(example.locator('.mono')).toHaveText(WORKED_ANSWER);
      await expect(page.getByText(WORKED_TITLE, { exact: true })).toHaveCount(0);

      const lessonScrollWidth = await expectNoOverflow(page, testInfo, 'lesson');
      await page.screenshot({
        path: testInfo.outputPath('matrix-transpose-320-lesson.png'),
        fullPage: true,
      });

      // 4. Independent practice: exact public prompt, no table/transpose_visual.
      const practiceResponsePromise = page.waitForResponse(
        (response) =>
          response.request().method() === 'POST' &&
          new URL(response.url()).pathname === `/api/practice/${SKILL_ID}`,
      );
      const beginPractice = page.getByRole('button', { name: /Begin practice/i });
      await expect(beginPractice).toBeVisible({ timeout: 30_000 });
      await beginPractice.focus();
      await page.keyboard.press('Enter');
      const practiceResponse = await practiceResponsePromise;
      expect(practiceResponse.status()).toBe(200);

      const practiceBody = (await practiceResponse.json()) as PracticePayload;
      expect(practiceBody).not.toHaveProperty('matrix_table');
      expect(practiceBody).not.toHaveProperty('transpose_visual');
      const promptBox = page.locator('.practice-layout .prompt-box');
      await expect(promptBox).toHaveText(practiceBody.prompt, { timeout: 30_000 });
      const promptText = ((await promptBox.textContent()) ?? '').trim();
      expect(promptText).toBe(practiceBody.prompt);
      expect(promptText).toMatch(PRACTICE_PROMPT_PATTERN);

      await expect(page.locator('.practice-layout table')).toHaveCount(0);
      await expect(page.locator('.practice-layout figure')).toHaveCount(0);
      await expect(page.locator('table')).toHaveCount(0);

      // The answer input must be a text input: commas, semicolons and signs
      // are required, which a numeric keyboard would hide.
      const answerInput = page.getByRole('textbox', { name: 'Your answer' });
      await expect(answerInput).toBeVisible({ timeout: 30_000 });
      expect(await answerInput.getAttribute('inputmode')).toBe('text');
      expect(await answerInput.getAttribute('placeholder')).toBe('Separate rows with semicolons…');

      // The canonical transpose is computed from the public prompt alone.
      const rows = parseLabelledPrompt(promptText);
      const expectedAnswer = transposeAnswer(rows);
      expect(expectedAnswer).toMatch(/^-?\d+(, -?\d+)*(; -?\d+(, -?\d+)*)+$/);

      // Type the answer with the keyboard and submit with Enter.
      await answerInput.focus();
      await page.keyboard.type(expectedAnswer, { delay: 5 });

      const submitResponsePromise = page.waitForResponse(
        (response) =>
          response.request().method() === 'POST' &&
          new URL(response.url()).pathname.endsWith('/submit') &&
          response.url().includes(`/api/attempts/${practiceBody.attempt_id}/submit`),
      );
      await page.keyboard.press('Enter');
      const submitResponse = await submitResponsePromise;
      expect(submitResponse.status()).toBe(200);
      const submitBody = (await submitResponse.json()) as SubmitPayload;
      expect(submitBody.correct).toBe(true);
      expect(submitBody.verified).toBe(true);
      expect(submitBody.graded).toBe(true);
      expect(submitBody.parsed).toBe(expectedAnswer);

      // Verified, canonical parsed feedback present in the DOM.
      const feedback = page.locator('.feedback.good');
      await expect(feedback).toBeVisible({ timeout: 30_000 });
      await expect(feedback.getByRole('strong')).toContainText('Correct');
      await expect(feedback.locator('.tag')).toHaveText('verified');
      const parsedLine = feedback.locator('.mono');
      await expect(parsedLine).toContainText(`parsed: ${expectedAnswer}`);

      const practiceScrollWidth = await expectNoOverflow(page, testInfo, 'practice');
      await page.screenshot({
        path: testInfo.outputPath('matrix-transpose-320-practice.png'),
        fullPage: true,
      });

      const evidence = {
        viewport: await page.evaluate(() => ({ innerWidth: window.innerWidth, innerHeight: window.innerHeight })),
        lessonScrollWidth,
        practiceScrollWidth,
        graphVersion: 7,
        heading: SKILL_TITLE,
        tables: {
          original: { caption: ORIGINAL_CAPTION, rowCount: originalState.rows.length, columnCount: originalState.colHeaders.length, outlinedCells: originalState.outlinedCells, contents: originalState.rows },
          transposed: { caption: TRANSPOSED_CAPTION, rowCount: transposedState.rows.length, columnCount: transposedState.colHeaders.length, outlinedCells: transposedState.outlinedCells, contents: transposedState.rows },
        },
        legend: LEGEND_TEXT,
        workedAnswer: WORKED_ANSWER,
        practicePrompt: promptText,
        expectedAnswer,
        canonicalParsed: submitBody.parsed,
        seededIds: seeded.ids,
      };
      fs.writeFileSync(
        testInfo.outputPath('matrix-transpose-320-dom.json'),
        JSON.stringify(evidence, null, 2),
      );

      expect(pageErrors).toEqual([]);
    } catch (error) {
      await writeFailureArtifacts(testInfo, page, 'failure');
      throw error;
    }
  });
});
