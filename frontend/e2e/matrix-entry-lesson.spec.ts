// CBSE12-MAT-01I: browser acceptance spec for the gated "Reading matrix entries"
// lesson and its accessible matrix table.
//
// The exact skill sn.unit-ii.matrix-entry ("Reading matrix entries") is a future
// graph v6 skill whose sole prerequisite is sn.signed_number_order. The current
// default graph (v5) does not expose it yet, so the first real GET is 404 today
// and this spec is intentionally RED at that gate. It turns green when graph v6
// wires sn.unit-ii.matrix-entry after sn.signed_number_order (default manifest,
// or a scratch graph supplied via MATHMENTOR_DATA_DIR — inherited by both the
// isolated backend and the seed subprocess). No skip, mock or bypass may paper
// over that gate.
//
// One isolated Edge case on e2e/stack.ts: temp DB under <repo>/.scratch, free
// loopback ports, temp Next build pinned to the isolated backend. Shared DB,
// the :3100 stack and the production .next build are never touched.
//
// 1. At 320x844 GET /api/skills/sn.unit-ii.matrix-entry is 403 (known but
//    gated) before seeding.
// 2. counting -> equal-groups -> fraction-parts -> place-value ->
//    signed-number-order mastery is seeded ONLY into stack.dbPath via the
//    real Store (explicit argv/env) with a fake UTC clock; real
//    checkpoint/confirmation ids must exist and differ.
// 3. Reload, open the card by keyboard, verify heading, DTO matrix_table
//    [[4,-2,7],[0,5,-3]] with target row 2 column 3, the native caption
//    "Matrix with 2 rows and 3 columns" with proper row/col scopes, exactly one
//    highlighted cell (-3, hidden marker excluded) and the visible legend, the
//    exact authored worked prompt and -3 (never the unrendered worked title),
//    width <= 322, no pageerror.
// 4. Begin practice by keyboard: exact real public prompt, no matrix_table
//    field and no practice table, width <= 322.
import { test, expect, type Page, type TestInfo } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';
const SKILL_ID = 'sn.unit-ii.matrix-entry';
const SKILL_TITLE = 'Reading matrix entries';
const CAPTION = 'Matrix with 2 rows and 3 columns';
const WORKED_TITLE = 'Example: reading a₂₃ from the table';
const WORKED_PROMPT =
  'Using the 2 × 3 matrix table, what is the entry in row 2, column 3? Give the exact integer.';
const PRACTICE_PROMPT =
  /^A matrix has [23] rows and [23] columns\.(?: Row \d: \[[-\d, ]+\]\.)+ Rows are numbered from 1 starting at the top, and columns are numbered from 1 starting at the left\. What is the entry in row [123], column [123]\? Give the exact integer\.$/;
const VIEWPORT_WIDTH = 320;
const MAX_DOCUMENT_WIDTH = VIEWPORT_WIDTH + 2;

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

let stack: IsolatedStack;

// Real Store on the disposable DB only. The fake clock moves one UTC day per
// confirmation. Every id is read back from the Store, checked against its
// skill/kind, and asserted distinct.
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
    "sn.counting",
    "sn.equal_groups",
    "sn.fraction_parts",
    "sn.place_value",
    "sn.signed_number_order",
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
}))
`;

interface SeedEvidence {
  db_path: string;
  mastered: Record<string, boolean>;
  ids: Record<string, { checkpoint: string; confirmation: string }>;
  matrix_entry_lock_reason: string | null;
}

interface LessonPayload {
  title: string;
  lesson: {
    matrix_table?: { entries: number[][]; target_row: number; target_column: number };
  } | null;
  worked_example: { title?: string; prompt?: string; answer?: string } | null;
}

interface PracticePayload {
  prompt: string;
  attempt_id: string;
  matrix_table?: unknown;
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
      testInfo.outputPath(`matrix-entry-320-${step}-overflow.json`),
      JSON.stringify(payload, null, 2),
    );
    await page.screenshot({
      path: testInfo.outputPath(`matrix-entry-320-${step}-overflow.png`),
      fullPage: true,
    });
  }
  expect(width).toBeLessThanOrEqual(MAX_DOCUMENT_WIDTH);
  return width;
}

test.describe('reading matrix entries lesson (isolated Edge, 320x844)', () => {
  test('seeded prerequisites, keyboard lesson, accessible matrix table, worked -3, practice — no overflow, no pageerror', async ({ page }, testInfo) => {
    test.setTimeout(120_000);
    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(String(err)));

    await page.setViewportSize({ width: VIEWPORT_WIDTH, height: 844 });
    await page.goto(stack.baseUrl, { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 30_000 });

    // 1. Before seeding: known but gated through the real frontend proxy.
    const gated = await page.request.get(`${stack.baseUrl}/api/skills/${SKILL_ID}`);
    expect(gated.status()).toBe(403);
    const gatedDetail = String(((await gated.json()) as { detail?: string }).detail ?? '');
    expect(gatedDetail).not.toMatch(/unknown skill/i);
    expect(gatedDetail).toMatch(/locked|pending/i);

    // 2. Seed the five prerequisites in dependency order into ONLY stack.dbPath.
    const seeded = seedPrerequisites();
    expect(path.resolve(seeded.db_path)).toBe(path.resolve(stack.dbPath));
    const prereqs = [
      'sn.counting',
      'sn.equal_groups',
      'sn.fraction_parts',
      'sn.place_value',
      'sn.signed_number_order',
    ];
    for (const prereq of prereqs) {
      expect(seeded.mastered[prereq], prereq).toBe(true);
      expect(seeded.ids[prereq].checkpoint).toMatch(/^ck_/);
      expect(seeded.ids[prereq].checkpoint).not.toBe(seeded.ids[prereq].confirmation);
    }
    expect(seeded.matrix_entry_lock_reason).toBeNull();

    // 3. Reload Today — the same tab now sees the seeded mastery.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 30_000 });

    const matrixCard = page.locator('.card.skill-card').filter({
      has: page.getByRole('heading', { name: SKILL_TITLE, level: 3, exact: true }),
    });
    await expect(matrixCard).toHaveCount(1, { timeout: 60_000 });
    await expect(matrixCard.locator('.tag')).toHaveText('playable');

    const lessonResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === 'GET' &&
        new URL(response.url()).pathname === `/api/skills/${SKILL_ID}`,
    );
    const openLesson = matrixCard.getByRole('button', { name: 'Open lesson', exact: true });
    await expect(openLesson).toBeVisible({ timeout: 30_000 });
    await openLesson.focus();
    await page.keyboard.press('Enter');

    const lessonResponse = await lessonResponsePromise;
    expect(lessonResponse.status()).toBe(200);
    const lessonBody = (await lessonResponse.json()) as LessonPayload;
    expect(lessonBody.title).toBe(SKILL_TITLE);
    expect(lessonBody.lesson?.matrix_table).toEqual({
      entries: [[4, -2, 7], [0, 5, -3]],
      target_row: 2,
      target_column: 3,
    });
    expect(lessonBody.worked_example?.title).toBe(WORKED_TITLE);
    expect(lessonBody.worked_example?.prompt).toBe(WORKED_PROMPT);
    expect(lessonBody.worked_example?.answer).toBe('-3');

    const lessonHeading = page.getByRole('heading', { name: SKILL_TITLE, level: 2, exact: true });
    await expect(lessonHeading).toBeVisible({ timeout: 30_000 });

    // The native caption is the table's accessible name (a11y tree, not DOM text).
    const table = page.getByRole('table', { name: CAPTION });
    await expect(table).toHaveCount(1, { timeout: 30_000 });
    await expect(table).toBeVisible();

    const caption = page.locator('.lesson table caption');
    await expect(caption).toHaveCount(1);
    await expect(caption).toHaveText(CAPTION);
    await expect(caption).toBeVisible();

    // Proper row/column scopes: 3 col headers + 2 row headers, all scoped.
    await expect(page.locator('.lesson table thead th[scope="col"]')).toHaveCount(3);
    await expect(page.locator('.lesson table tbody th[scope="row"]')).toHaveCount(2);
    const scopes = await page.locator('.lesson table th').evaluateAll((els) =>
      els.map((el) => el.getAttribute('scope')),
    );
    expect(scopes).toHaveLength(5);
    expect(scopes.every((scope) => scope === 'col' || scope === 'row')).toBe(true);

    // Exactly one highlighted cell, at the DTO's target row/column (target
    // row n, column m, row-major: (n-1)*cols + (m-1) zero-based — the td-only
    // selection excludes the row headers, so row 2 / column 3 is index 5, not
    // 4). Coordinates are asserted directly via td.parentElement and the row's
    // position in tbody, plus the fixed row-major index. The hidden marker span
    // (" (highlighted)") is excluded when comparing the numerical value, so the
    // visible cell text is compared to the exact entry.
    const targetRow = lessonBody.lesson?.matrix_table?.target_row;
    const targetColumn = lessonBody.lesson?.matrix_table?.target_column;
    expect(targetRow).toBe(2);
    expect(targetColumn).toBe(3);
    const tableState = await page.evaluate(
      () => {
        const tds = Array.from(document.querySelectorAll<HTMLTableCellElement>('.lesson table tbody td'));
        const rowEls = Array.from(document.querySelectorAll<HTMLTableRowElement>('.lesson table tbody tr'));
        const index = tds.findIndex((td) => td.style.outline.includes('3px'));
        const highlighted = index >= 0 ? tds[index] : null;
        const rowEl = highlighted ? highlighted.parentElement : null;
        const row = rowEl ? rowEls.indexOf(rowEl as HTMLTableRowElement) + 1 : null; // 1-based
        const cellsInRow = rowEl
          ? Array.from(rowEl.querySelectorAll<HTMLTableCellElement>('td'))
          : [];
        const column = highlighted ? cellsInRow.indexOf(highlighted) + 1 : null; // 1-based
        const rowHeaderText = rowEl
          ? (rowEl.querySelector('th[scope="row"]')?.textContent ?? '').trim()
          : null;
        const colHeaderText =
          column && column >= 1
            ? (document.querySelectorAll('.lesson table thead th[scope="col"]')[column - 1]?.textContent ?? '').trim()
            : null;
        return {
          highlightedCount: tds.filter((td) => td.style.outline.includes('3px')).length,
          index,
          text: index >= 0 ? (tds[index].textContent ?? '') : null,
          cellCount: tds.length,
          row,
          column,
          rowHeaderText,
          colHeaderText,
          rowHeaderCount: rowEls.length,
        };
      },
    );
    expect(tableState.cellCount).toBe(6); // 2 rows x 3 columns
    expect(tableState.highlightedCount).toBe(1);
    expect(tableState.row).toBe(2); // target row, via td.parentElement + tbody position
    expect(tableState.column).toBe(3); // target column, via the row's cell position
    expect(tableState.row).toBe(targetRow);
    expect(tableState.column).toBe(targetColumn);
    expect(tableState.index).toBe((2 - 1) * 3 + (3 - 1)); // row 2, column 3, row-major
    expect(tableState.index).toBe(5); // fixed: 6 data cells, row-major
    expect(tableState.rowHeaderCount).toBe(2); // 2 row headers in the table
    expect(tableState.rowHeaderText).toBe('Row 2');
    expect(tableState.colHeaderText).toBe('Column 3');
    const visibleCellText = (tableState.text ?? '')
      .trim()
      .replace(/\s*\(highlighted\)\s*$/, '')
      .trim();
    expect(visibleCellText).toBe('-3');

    // Visible legend with the target position.
    const legend = page.locator('.lesson figure p');
    await expect(legend).toHaveCount(1);
    await expect(legend).toHaveText('Row 2, column 3 is highlighted.');
    await expect(legend).toBeVisible();

    // Worked example: exact authored prompt and -3, never the unrendered title.
    const example = page.locator('.example');
    await expect(example).toBeVisible();
    expect(WORKED_PROMPT).toBe(
      (lessonBody.worked_example?.prompt ?? '').trim().replace(/\s+/g, ' '),
    );
    await expect(example).toContainText(WORKED_PROMPT);
    await expect(example.locator('.mono')).toHaveText('-3');
    await expect(page.getByText(WORKED_TITLE, { exact: true })).toHaveCount(0);

    const lessonScrollWidth = await expectNoOverflow(page, testInfo, 'lesson');
    await page.screenshot({
      path: testInfo.outputPath('matrix-entry-320-lesson.png'),
      fullPage: true,
    });
    const evidence = {
      viewport: await page.evaluate(() => ({ innerWidth: window.innerWidth, innerHeight: window.innerHeight })),
      lessonScrollWidth,
      heading: ((await lessonHeading.textContent()) ?? '').trim(),
      table: {
        caption: ((await caption.textContent()) ?? '').trim(),
        colHeaders: 3,
        rowHeaders: 2,
        highlightedIndex: tableState.index,
        highlightedCellText: visibleCellText,
        legend: ((await legend.textContent()) ?? '').trim(),
      },
      workedAnswer: ((await example.locator('.mono').textContent()) ?? '').trim(),
      seededIds: seeded.ids,
    };

    // 4. Independent practice: exact public prompt, no matrix_table anywhere.
    const practiceResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' &&
        new URL(response.url()).pathname === `/api/practice/${SKILL_ID}`,
    );
    const beginPractice = page.getByRole('button', { name: /Begin practice/i });
    await beginPractice.focus();
    await page.keyboard.press('Enter');
    const practiceResponse = await practiceResponsePromise;
    expect(practiceResponse.status()).toBe(200);

    const practiceBody = (await practiceResponse.json()) as PracticePayload;
    const promptBox = page.locator('.practice-layout .prompt-box');
    await expect(promptBox).toHaveText(practiceBody.prompt, { timeout: 30_000 });
    const promptText = ((await promptBox.textContent()) ?? '').trim();
    expect(promptText).toBe(practiceBody.prompt);
    expect(promptText).toMatch(PRACTICE_PROMPT);
    expect(practiceBody).not.toHaveProperty('matrix_table');
    await expect(page.locator('.practice-layout table')).toHaveCount(0);
    await expect(page.locator('table')).toHaveCount(0);

    const practiceScrollWidth = await expectNoOverflow(page, testInfo, 'practice');
    await page.screenshot({
      path: testInfo.outputPath('matrix-entry-320-practice.png'),
      fullPage: true,
    });
    fs.writeFileSync(
      testInfo.outputPath('matrix-entry-320-dom.json'),
      JSON.stringify({ ...evidence, practice: { prompt: promptText, practiceScrollWidth } }, null, 2),
    );

    expect(pageErrors).toEqual([]);
  });
});
