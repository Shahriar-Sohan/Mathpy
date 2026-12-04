// FOUND-04I: browser acceptance spec for the gated "Tenths and hundredths"
// decimal-place-value lesson and its accessible hundredths grid.
//
// The current default graph (v4) does not expose sn.decimal_place_value yet,
// so the first real GET is 404 today and this spec is intentionally RED at
// that gate. It turns green when graph v5 wires sn.decimal_place_value after
// sn.signed_number_order (default manifest, or a scratch graph supplied via
// MATHMENTOR_DATA_DIR — inherited by both the isolated backend and the seed
// subprocess). No skip, mock, or bypass may paper over that gate.
//
// One isolated Edge case on e2e/stack.ts: temp DB under <repo>/.scratch, free
// loopback ports, temp Next build pinned to the isolated backend. Shared DB,
// the :3100 stack and the production .next build are never touched.
//
// 1. At 320x844 GET /api/skills/sn.decimal_place_value is 403 (known but
//    gated) before seeding.
// 2. counting -> equal-groups -> fraction-parts -> place-value ->
//    signed-number-order mastery is seeded ONLY into stack.dbPath via the
//    real Store (explicit argv/env) with a fake UTC clock; real
//    checkpoint/confirmation ids must exist and differ.
// 3. Reload, open the card by keyboard, verify heading, DTO decimal_grid
//    7/100, native SVG role=img named "7 of 100 equal parts" with its
//    accessible description, exactly seven shaded cells and seven diagonal
//    marks, figcaption "7/100 = 0.07", the exact authored worked prompt and
//    answer 0.07 (never the unrendered worked title), width <= 322, no
//    pageerror.
// 4. Begin practice by keyboard: exact real public prompt, no decimal_grid
//    field and no SVG, width <= 322.
import { test, expect, type Page, type TestInfo } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';
const SKILL_ID = 'sn.decimal_place_value';
const SKILL_TITLE = 'Tenths and hundredths';
const GRID_NAME = '7 of 100 equal parts';
const GRID_DESC =
  'A single whole divided into 100 equal parts, 10 columns by 10 rows. ' +
  'Reading left to right and top to bottom, the first 7 parts are shaded, ' +
  'and each shaded part also carries a diagonal mark. 7/100 = 0.07.';
const CAPTION = '7/100 = 0.07';
const WORKED_TITLE = 'Example: writing 7/100 as an exact decimal';
const WORKED_PROMPT =
  'Give the exact decimal for 7/100. Answer with the exact decimal only, not an approximation.';
const PRACTICE_PROMPT =
  /^Convert the fraction \d+\/(?:10|100) to a decimal\. Give the exact decimal\. An equivalent exact fraction is also accepted, because the grader compares exact rational values\.$/;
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
    "decimal_place_value_lock_reason": store.lock_reason("sn.decimal_place_value"),
}))
`;

interface SeedEvidence {
  db_path: string;
  mastered: Record<string, boolean>;
  ids: Record<string, { checkpoint: string; confirmation: string }>;
  decimal_place_value_lock_reason: string | null;
}

interface LessonPayload {
  title: string;
  lesson: { decimal_grid?: { numerator?: number; denominator?: number } } | null;
  worked_example: { title?: string; prompt?: string; answer?: string } | null;
}

interface PracticePayload {
  prompt: string;
  attempt_id: string;
  decimal_grid?: unknown;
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
      testInfo.outputPath(`decimal-place-value-320-${step}-overflow.json`),
      JSON.stringify(payload, null, 2),
    );
    await page.screenshot({
      path: testInfo.outputPath(`decimal-place-value-320-${step}-overflow.png`),
      fullPage: true,
    });
  }
  expect(width).toBeLessThanOrEqual(MAX_DOCUMENT_WIDTH);
  return width;
}

test.describe('tenths and hundredths lesson (isolated Edge, 320x844)', () => {
  test('seeded prerequisites, keyboard lesson, accessible decimal grid, worked 0.07, practice — no overflow, no pageerror', async ({ page }, testInfo) => {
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
    expect(seeded.decimal_place_value_lock_reason).toBeNull();

    // 3. Reload Today — the same tab now sees the seeded mastery.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 30_000 });

    const decimalCard = page.locator('.card.skill-card').filter({
      has: page.getByRole('heading', { name: SKILL_TITLE, level: 3, exact: true }),
    });
    await expect(decimalCard).toHaveCount(1, { timeout: 60_000 });
    await expect(decimalCard.locator('.tag')).toHaveText('playable');

    const lessonResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === 'GET' &&
        new URL(response.url()).pathname === `/api/skills/${SKILL_ID}`,
    );
    const openLesson = decimalCard.getByRole('button', { name: 'Open lesson', exact: true });
    await expect(openLesson).toBeVisible({ timeout: 30_000 });
    await openLesson.focus();
    await page.keyboard.press('Enter');

    const lessonResponse = await lessonResponsePromise;
    expect(lessonResponse.status()).toBe(200);
    const lessonBody = (await lessonResponse.json()) as LessonPayload;
    expect(lessonBody.title).toBe(SKILL_TITLE);
    expect(lessonBody.lesson?.decimal_grid).toEqual({ numerator: 7, denominator: 100 });
    expect(lessonBody.worked_example?.title).toBe(WORKED_TITLE);
    expect(lessonBody.worked_example?.prompt).toBe(WORKED_PROMPT);
    expect(lessonBody.worked_example?.answer).toBe('0.07');

    const lessonHeading = page.getByRole('heading', { name: SKILL_TITLE, level: 2, exact: true });
    await expect(lessonHeading).toBeVisible({ timeout: 30_000 });

    // aria-labelledby includes <title> and <desc>; the computed name carries both.
    const grid = page.getByRole('img', { name: /^7 of 100 equal parts\b/ });
    await expect(grid).toHaveCount(1, { timeout: 30_000 });
    await expect(grid).toBeVisible();
    expect(await grid.evaluate((el) => el.tagName.toLowerCase())).toBe('svg');
    await expect(grid).toHaveAttribute('viewBox', '0 0 100 100');
    await expect(grid).toHaveAccessibleName(
      /^7 of 100 equal parts\s+A single whole divided into 100 equal parts, 10 columns by 10 rows\./,
    );
    await expect(grid.locator('desc')).toHaveText(GRID_DESC);

    // Browser accessibility tree: the native <desc> is the image description.
    const cdp = await page.context().newCDPSession(page);
    const { root } = (await cdp.send('DOM.getDocument')) as { root: { nodeId: number } };
    const { nodeId } = (await cdp.send('DOM.querySelector', {
      nodeId: root.nodeId,
      selector: '.lesson figure svg[role="img"]',
    })) as { nodeId: number };
    const { nodes } = (await cdp.send('Accessibility.getPartialAXTree', {
      nodeId,
      fetchRelatives: false,
    })) as {
      nodes: Array<{
        role?: { value?: string };
        name?: { value?: string };
        description?: { value?: string };
      }>;
    };
    const axImage = nodes.find((node) => node.role?.value === 'image');
    expect(axImage?.name?.value).toBe(`${GRID_NAME} ${GRID_DESC}`);
    expect(axImage?.description?.value).toBe(GRID_DESC);
    await cdp.detach();

    // Seven shaded cells and seven diagonal non-colour marks, all scoped to
    // the component's own SVG attributes, reading left to right.
    const fillCells = grid.locator('g rect[fill="var(--accent)"]');
    const diagonalMarks = grid.locator('g line[stroke="var(--panel)"]');
    await expect(fillCells).toHaveCount(7);
    await expect(diagonalMarks).toHaveCount(7);
    await expect(grid.locator('g')).toHaveCount(7);
    const cellOrigins = await fillCells.evaluateAll((cells) =>
      cells.map((cell) => `${cell.getAttribute('x')},${cell.getAttribute('y')}`),
    );
    expect(cellOrigins).toEqual(['0,0', '10,0', '20,0', '30,0', '40,0', '50,0', '60,0']);

    const caption = page.locator('.lesson figcaption');
    await expect(caption).toHaveCount(1);
    await expect(caption).toHaveText(CAPTION);
    await expect(caption).toBeVisible();

    // Worked example: exact authored prompt and 0.07, never the unrendered title.
    const example = page.locator('.example');
    await expect(example).toBeVisible();
    const workedPrompt = (lessonBody.worked_example?.prompt ?? '').trim().replace(/\s+/g, ' ');
    expect(workedPrompt).toBe(WORKED_PROMPT);
    await expect(example).toContainText(workedPrompt);
    await expect(example.locator('.mono')).toHaveText('0.07');
    await expect(page.getByText(WORKED_TITLE, { exact: true })).toHaveCount(0);

    const lessonScrollWidth = await expectNoOverflow(page, testInfo, 'lesson');
    await page.screenshot({
      path: testInfo.outputPath('decimal-place-value-320-lesson.png'),
      fullPage: true,
    });
    const gridBox = await grid.boundingBox();
    const gridText = await grid.evaluate((svg) => ({
      title: (svg.querySelector('title')?.textContent ?? '').trim(),
      description: (svg.querySelector('desc')?.textContent ?? '').trim(),
      viewBox: svg.getAttribute('viewBox'),
    }));
    const evidence = {
      viewport: await page.evaluate(() => ({ innerWidth: window.innerWidth, innerHeight: window.innerHeight })),
      lessonScrollWidth,
      heading: ((await lessonHeading.textContent()) ?? '').trim(),
      decimalGrid: {
        ...gridText,
        fillCells: cellOrigins.length,
        diagonalMarks: 7,
        width: gridBox ? Math.round(gridBox.width) : null,
        height: gridBox ? Math.round(gridBox.height) : null,
      },
      caption: ((await caption.textContent()) ?? '').trim(),
      workedAnswer: ((await example.locator('.mono').textContent()) ?? '').trim(),
      seededIds: seeded.ids,
    };

    // 4. Independent practice: exact public prompt, no decimal_grid field/SVG.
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
    expect(practiceBody).not.toHaveProperty('decimal_grid');
    await expect(page.locator('.practice-layout svg')).toHaveCount(0);
    await expect(page.locator('svg')).toHaveCount(0);

    const practiceScrollWidth = await expectNoOverflow(page, testInfo, 'practice');
    await page.screenshot({
      path: testInfo.outputPath('decimal-place-value-320-practice.png'),
      fullPage: true,
    });
    fs.writeFileSync(
      testInfo.outputPath('decimal-place-value-320-dom.json'),
      JSON.stringify({ ...evidence, practice: { prompt: promptText, practiceScrollWidth } }, null, 2),
    );

    expect(pageErrors).toEqual([]);
  });
});
