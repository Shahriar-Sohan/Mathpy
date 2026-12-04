// FOUND-02F: browser acceptance spec for the gated "Place value" lesson and
// its accessible native place-value table.
//
// This spec is written before the place-value activation: the current default
// graph does not yet expose sn.place_value, so the first real GET is 404 today
// and this spec is intentionally RED at that gate. It becomes green only when
// sn.place_value is wired into the graph after sn.fraction_parts (default
// manifest, or a scratch graph supplied through MATHMENTOR_DATA_DIR — the same
// env is inherited by the isolated backend and the seed subprocess). No skip,
// mock, or bypass may paper over that gate.
//
// One isolated Edge case on the existing disposable stack helper:
// a temp SQLite database under <repo>/.scratch, free loopback ports, and a
// temporary Next.js build pinned to the isolated backend origin. The shared
// production database, the running stack on :3100, and the production .next
// build are never touched.
//
// The flow is the real learner gate, in order:
//   1. at 320x844, a real GET through the isolated frontend proxy for
//      /api/skills/sn.place_value must be 403 (known but gated) — never
//      404/unknown;
//   2. counting, equal-groups and fraction-parts mastery is seeded ONLY into
//      stack.dbPath by a short venv Python subprocess that uses the real
//      exported Store start_checkpoint / checkpoint_private /
//      submit_checkpoint methods and an injected fake UTC clock advanced one
//      day per confirmation. The subprocess gets an explicit projectRoot cwd,
//      explicit PYTHONPATH and an explicit MATHMENTOR_DB_PATH; there is no
//      default/live DB fallback. The three skills are seeded in dependency
//      order: counting -> equal groups -> fraction parts;
//   3. the browser reloads Today, opens the Place value skill card by
//      keyboard, and verifies the heading, the exact accessible native table
//      ("Place value in 5050"), the fixed 5050 digits/contributions (two
//      repeated 5 digits and zero contributions), the non-colour Tens
//      highlight cue, the worked-example answer 50, no horizontal overflow at
//      320px, and zero uncaught pageerror;
//   4. optionally, Begin practice must show the independently generated
//      server prompt, with no place-value table and no place_value_table field
//      in the practice response (grading is covered by the backend journey,
//      so nothing is submitted).
import { test, expect, type Page, type TestInfo } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';
const SKILL_ID = 'sn.place_value';
const SKILL_TITLE = 'Place value';
const TABLE_NAME = 'Place value in 5050';
const VIEWPORT_WIDTH = 320;
const MAX_DOCUMENT_WIDTH = VIEWPORT_WIDTH + 2;
const PRACTICE_PROMPT =
  /^In the number \d{2,4}, what value does the digit in the (ones|tens|hundreds|thousands) place contribute\? Give the exact value as a whole number\.$/;

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

let stack: IsolatedStack;

// Seeding uses the real Store on the disposable DB only. The fake clock moves
// forward one UTC day per confirmation, because confirmation must start on a
// strictly later UTC date than the passing checkpoint. The script asserts the
// prerequisites are genuinely mastered and that the gated place-value skill is
// eligible afterwards, then prints one machine-readable line.
const SEED_SCRIPT = `
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mathmentor.store import Store

db_env = os.environ.get("MATHMENTOR_DB_PATH", "")
assert db_env, "MATHMENTOR_DB_PATH must be explicit - refusing a default/live DB"
argv_db = sys.argv[1] if len(sys.argv) > 1 else ""
assert argv_db, "the stack DB path must be passed explicitly as argv[1]"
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
assert store.db_path.resolve() == db_path, (str(store.db_path), str(db_path))

def pass_checkpoint(skill_id, kind):
    started = store.start_checkpoint(skill_id, kind=kind)
    questions = store.checkpoint_private(started["id"])
    assert len(questions) == 10, (skill_id, kind, len(questions))
    result = store.submit_checkpoint(
        started["id"], [q["answer_value"] for q in questions]
    )
    # Store returns the raw SQLite row here: passed is 1/0, not a Python bool.
    assert result["passed"], (skill_id, kind, result)
    assert result["score"] == 10, (skill_id, kind, result)
    return result

# The place-value prerequisite chain, in dependency order.
for skill_id in ("sn.counting", "sn.equal_groups", "sn.fraction_parts"):
    pass_checkpoint(skill_id, "checkpoint")
    clock.advance_day()  # the confirmation must start on a later UTC date
    confirmed = pass_checkpoint(skill_id, "confirmation")
    assert confirmed["mastered"] is True, (skill_id, confirmed)
    assert store.mastered(skill_id) is True, skill_id

print("SEEDED " + json.dumps({
    "db_path": str(store.db_path),
    "mastered": {
        "sn.counting": store.mastered("sn.counting"),
        "sn.equal_groups": store.mastered("sn.equal_groups"),
        "sn.fraction_parts": store.mastered("sn.fraction_parts"),
    },
    "place_value_lock_reason": store.lock_reason("sn.place_value"),
}))
`;

interface SeedEvidence {
  db_path: string;
  mastered: Record<string, boolean>;
  place_value_lock_reason: string | null;
}

interface PlaceValueLessonPayload {
  lesson: {
    place_value_table?: {
      number?: number;
      highlight_place?: string;
    };
  } | null;
  worked_example: {
    prompt?: string;
    answer?: string;
  } | null;
}

interface PracticePayload {
  prompt: string;
  attempt_id: string;
  place_value_table?: unknown;
}

function seedPrerequisites(): SeedEvidence {
  // Fail closed on isolation before any write: the helper owns a per-run temp
  // DB under <repo>/.scratch; the shared .scratch/mathmentor.db is never used.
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
  if (!line) {
    throw new Error(`seeding produced no evidence line:\n${run.stdout}\n${run.stderr}`);
  }
  return JSON.parse(line.slice('SEEDED '.length)) as SeedEvidence;
}

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

// Failure-only layout evidence: when a 320px document assertion fails, dump the
// crossing descendants (with computed styles) so a failing run shows the actual
// culprit. Never relaxes the assertion — the same expect() still runs.
async function dumpLayoutFailure(page: Page, testInfo: TestInfo, step: string): Promise<void> {
  const payload = await page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    const de = document.documentElement;
    const crossing: Array<Record<string, unknown>> = [];
    for (const el of Array.from(de.querySelectorAll('body *'))) {
      const r = (el as HTMLElement).getBoundingClientRect();
      const right = Math.max(
        r.right + window.scrollX,
        r.left + window.scrollX + (el as HTMLElement).scrollWidth,
        r.right,
      );
      if (right > vw + 1) {
        const cs = getComputedStyle(el);
        crossing.push({
          tag: el.tagName.toLowerCase(),
          cls: (typeof (el as HTMLElement).className === 'string' ? (el as HTMLElement).className : '').slice(0, 140),
          right: Math.round(right),
          width: Math.round(r.width * 10) / 10,
          clientWidth: (el as HTMLElement).clientWidth,
          scrollWidth: (el as HTMLElement).scrollWidth,
          minWidth: cs.minWidth,
          widthCss: cs.width,
          maxWidth: cs.maxWidth,
          display: cs.display,
          fontSize: cs.fontSize,
          letterSpacing: cs.letterSpacing,
          whiteSpace: cs.whiteSpace,
          overflowX: cs.overflowX,
          gridTemplateColumns: cs.gridTemplateColumns,
        });
      }
    }
    const table = document.querySelector('table');
    let tableInfo = null;
    if (table) {
      const r = table.getBoundingClientRect();
      const cs = getComputedStyle(table);
      tableInfo = {
        caption: table.querySelector('caption')?.textContent?.trim() ?? null,
        right: Math.round(r.right + window.scrollX),
        width: Math.round(r.width * 10) / 10,
        clientWidth: table.clientWidth,
        scrollWidth: table.scrollWidth,
        tableLayout: cs.tableLayout,
        minWidth: cs.minWidth,
      };
    }
    crossing.sort((a, b) => (b.right as number) - (a.right as number));
    return {
      viewport: vw,
      documentScrollWidth: de.scrollWidth,
      count: crossing.length,
      top: crossing.slice(0, 14),
      table: tableInfo,
    };
  });
  await fs.promises.writeFile(
    testInfo.outputPath(`place-value-lesson-320-${step}-overflow.json`),
    JSON.stringify(payload, null, 2),
  );
}

test.describe('place value lesson (isolated Edge, 320x844)', () => {
  test('gated prerequisites seed, keyboard lesson, accessible native table, worked answer — no overflow, no pageerror', async ({ page }, testInfo) => {
    test.setTimeout(120_000);

    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(String(err)));

    await page.setViewportSize({ width: VIEWPORT_WIDTH, height: 844 });
    await page.goto(stack.baseUrl, { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 30_000 });

    // 1. Before any seeding: the real proxy answers 403 for the known skill.
    const gated = await page.request.get(`${stack.baseUrl}/api/skills/${SKILL_ID}`);
    expect(gated.status()).toBe(403);
    const gatedBody = (await gated.json()) as { detail?: string };
    const gatedDetail = String(gatedBody.detail ?? '');
    expect(gatedDetail).not.toMatch(/unknown skill/i);
    expect(gatedDetail).toMatch(/locked|pending/i);

    // 2. Seed counting + equal-groups + fraction-parts mastery into ONLY stack.dbPath.
    const seeded = seedPrerequisites();
    expect(path.resolve(seeded.db_path)).toBe(path.resolve(stack.dbPath));
    expect(seeded.mastered['sn.counting']).toBe(true);
    expect(seeded.mastered['sn.equal_groups']).toBe(true);
    expect(seeded.mastered['sn.fraction_parts']).toBe(true);
    // Fraction mastery satisfies the place-value prerequisite at the store
    // level; the served lesson is still verified through the browser below.
    expect(seeded.place_value_lock_reason).toBeNull();

    // 3. Reload Today — the same browser tab now sees the seeded mastery.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 30_000 });

    const placeCard = page.locator('.card.skill-card').filter({
      has: page.getByRole('heading', { name: SKILL_TITLE, level: 3, exact: true }),
    });
    await expect(placeCard).toHaveCount(1, { timeout: 60_000 });
    await expect(placeCard.locator('.tag')).toHaveText('playable');

    // Keyboard entry: focus the real Open lesson control and press Enter.
    const lessonResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === 'GET' &&
        new URL(response.url()).pathname === `/api/skills/${SKILL_ID}`,
    );
    const openLesson = placeCard.getByRole('button', { name: 'Open lesson', exact: true });
    await expect(openLesson).toBeVisible({ timeout: 30_000 });
    await openLesson.focus();
    await page.keyboard.press('Enter');

    const lessonResponse = await lessonResponsePromise;
    expect(lessonResponse.status()).toBe(200);
    const lessonBody = (await lessonResponse.json()) as PlaceValueLessonPayload;
    expect(lessonBody.lesson?.place_value_table).toEqual({
      number: 5050,
      highlight_place: 'tens',
    });
    expect(lessonBody.worked_example?.answer).toBe('50');

    const lessonHeading = page.getByRole('heading', { name: SKILL_TITLE, level: 2, exact: true });
    await expect(lessonHeading).toBeVisible({ timeout: 30_000 });

    // Exact accessible native table contract: a real <table> whose accessible
    // name comes from its caption, with the fixed 5050 place-value columns.
    const table = page.getByRole('table', { name: TABLE_NAME, exact: true });
    await expect(table).toHaveCount(1, { timeout: 30_000 });
    await expect(table).toBeVisible();
    expect(await table.evaluate((el) => el.tagName.toLowerCase())).toBe('table');
    await expect(table.locator('caption')).toHaveText(TABLE_NAME);

    const digitRow = table.locator('tbody tr').nth(0);
    const valueRow = table.locator('tbody tr').nth(1);
    // 5050: the same digit 5 appears twice (thousands and tens), and the two
    // zero digits contribute exactly 0 in their places.
    await expect(digitRow.getByRole('cell')).toHaveText(['5', '0', '5', '0']);
    await expect(valueRow.getByRole('cell')).toHaveText(['5000', '0', '50', '0']);
    await expect(digitRow.getByRole('cell', { name: '5', exact: true })).toHaveCount(2);
    await expect(valueRow.getByRole('cell', { name: '0', exact: true })).toHaveCount(2);

    // The Tens highlight is not colour-only: the header carries a screen-reader
    // cue and the figure carries a visible text legend.
    const tensHeader = table.getByRole('columnheader', { name: /Tens/ });
    await expect(tensHeader).toHaveCount(1);
    await expect(tensHeader).toContainText('(highlighted place)');
    const tableFigure = table.locator('xpath=..');
    const legend = tableFigure.locator('p').filter({ hasText: 'Tens place is highlighted.' });
    await expect(legend).toHaveCount(1);
    await expect(legend).toBeVisible();

    // Worked example: the fixed tens answer is visible and textual.
    const example = page.locator('.example');
    await expect(example).toBeVisible();
    const workedPrompt = (lessonBody.worked_example?.prompt ?? '').trim().replace(/\s+/g, ' ');
    expect(workedPrompt).toBe(
      'In the number 5050, what value does the digit in the tens place contribute? Give the exact value as a whole number.',
    );
    await expect(example).toContainText(workedPrompt);
    await expect(example).toContainText('5 x 10 = 50');
    await expect(example.locator('.mono')).toHaveText('50');

    // 320px: the table and lesson must not widen the document.
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    if (scrollWidth > MAX_DOCUMENT_WIDTH) await dumpLayoutFailure(page, testInfo, 'lesson');
    expect(scrollWidth).toBeLessThanOrEqual(MAX_DOCUMENT_WIDTH);

    // Synthetic fixture evidence only — this run's temp DB and lesson page.
    await page.screenshot({
      path: testInfo.outputPath('place-value-lesson-320-full.png'),
      fullPage: true,
    });
    const box = await table.boundingBox();
    const viewport = await page.evaluate(() => ({
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
    }));
    const evidence = {
      viewport,
      documentScrollWidth: scrollWidth,
      lessonHeading: ((await lessonHeading.textContent()) ?? '').trim(),
      table: {
        tag: await table.evaluate((el) => el.tagName.toLowerCase()),
        caption: ((await table.locator('caption').textContent()) ?? '').trim(),
        digits: await digitRow.getByRole('cell').allTextContents(),
        contributions: await valueRow.getByRole('cell').allTextContents(),
        highlightCue: ((await tensHeader.textContent()) ?? '').trim(),
        width: box ? Math.round(box.width) : null,
        height: box ? Math.round(box.height) : null,
      },
      workedAnswer: ((await example.locator('.mono').textContent()) ?? '').trim(),
    };
    fs.writeFileSync(
      testInfo.outputPath('place-value-lesson-320-dom.json'),
      JSON.stringify(evidence, null, 2),
    );

    // 4. Optional independent-practice check: a fresh generated question from
    // the real POST, exactly matching the server's public prompt, with no
    // place-value table in the practice area or response. Do not grade — the
    // backend journey owns answer correctness.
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
    expect(practiceBody).not.toHaveProperty('place_value_table');
    await expect(page.locator('.practice-layout table')).toHaveCount(0);
    await expect(page.getByRole('table', { name: TABLE_NAME, exact: true })).toHaveCount(0);

    const practiceScrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    if (practiceScrollWidth > MAX_DOCUMENT_WIDTH) await dumpLayoutFailure(page, testInfo, 'practice');
    expect(practiceScrollWidth).toBeLessThanOrEqual(MAX_DOCUMENT_WIDTH);

    // Nothing threw on the whole path.
    expect(pageErrors).toEqual([]);
  });
});
