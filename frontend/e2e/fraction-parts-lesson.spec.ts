// FOUND-01I: browser verification for the gated "Fractions as equal parts"
// lesson and its accessible equal-parts strip.
//
// One isolated Edge case on the existing disposable stack helper: a temp
// SQLite database under <repo>/.scratch, free loopback ports, and a temporary
// Next.js build pinned to the isolated backend origin. The shared production
// database, the running stack on :3100, and the production .next build are
// never touched.
//
// The flow is the real learner gate, in order:
//   1. at 390x844, a real GET through the isolated frontend proxy for
//      /api/skills/sn.fraction_parts must be 403 (known but gated) — never
//      404/unknown;
//   2. counting and equal-groups mastery is seeded ONLY into stack.dbPath by a
//      short venv Python subprocess that uses the real exported Store
//      start_checkpoint / checkpoint_private / submit_checkpoint methods and
//      an injected fake UTC clock advanced one day per confirmation. The
//      subprocess gets an explicit projectRoot cwd, explicit PYTHONPATH and an
//      explicit MATHMENTOR_DB_PATH; there is no default/live DB fallback;
//   3. the browser reloads Today, opens the Fractions skill card by keyboard,
//      and verifies the heading, the exact accessible SVG (role="img",
//      name "One strip split into 4 equal parts; 2 shaded."), the worked
//      example answer, no horizontal overflow at 390px, and zero uncaught
//      pageerror;
//   4. optionally, Begin practice must show an independently generated
//      textual question with no strip/SVG in the independent practice area
//      (grading is covered by the backend journey, so nothing is submitted).
//
// IMPORTANT: the default manifest still has graph activation pending, so the
// first real GET is 404 today and this spec is intentionally RED at that
// assertion. It becomes green when sn.fraction_parts is activated (default
// manifest, or a scratch graph supplied via MATHMENTOR_DATA_DIR — the same
// env is inherited by the isolated backend and the seed subprocess). No
// skip, mock, or bypass may paper over that gate.
import { test, expect, type Page, type TestInfo } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';
const SKILL_ID = 'sn.fraction_parts';
const STRIP_LABEL = 'One strip split into 4 equal parts; 2 shaded.';
const PRACTICE_PROMPT =
  /^One whole strip is split into \d+ equal sections, and \d+ of those sections are shaded\. What fraction of the whole strip is shaded\? Give the exact fraction; an equivalent fraction is accepted\.$/;

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

let stack: IsolatedStack;

// Seeding uses the real Store on the disposable DB only. The fake clock moves
// forward one UTC day per confirmation, because confirmation must start on a
// strictly later UTC date than the passing checkpoint. The script asserts the
// prerequisites are genuinely mastered and prints one machine-readable line.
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

for skill_id in ("sn.counting", "sn.equal_groups"):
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
    },
    "fraction_parts_lock_reason": store.lock_reason("sn.fraction_parts"),
}))
`;

interface SeedEvidence {
  db_path: string;
  mastered: Record<string, boolean>;
  fraction_parts_lock_reason: string | null;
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


// Failure-only layout evidence: when a 390px document assertion fails, dump the
// crossing descendants (with computed styles) so a failing run shows the actual
// culprit. Never relaxes the assertion — the same expect() still runs.
async function dumpLayoutFailure(page: Page, testInfo: TestInfo, step: string): Promise<void> {
  const payload = await page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    const de = document.documentElement;
    const crossing: Array<Record<string, unknown>> = [];
    for (const el of Array.from(de.querySelectorAll('body *'))) {
      const r = (el as HTMLElement).getBoundingClientRect();
      const right = Math.max(r.right + window.scrollX, r.left + window.scrollX + (el as HTMLElement).scrollWidth, r.right);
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
    let practiceLayout = null;
    let practiceChain = null;
    const pl = document.querySelector('.practice-layout');
    if (pl) {
      const cs = getComputedStyle(pl);
      practiceLayout = {
        right: Math.round(pl.getBoundingClientRect().right + window.scrollX),
        clientWidth: (pl as HTMLElement).clientWidth,
        scrollWidth: (pl as HTMLElement).scrollWidth,
        width: Math.round(pl.getBoundingClientRect().width * 10) / 10,
        display: cs.display,
        gridTemplateColumns: cs.gridTemplateColumns,
        minWidth: cs.minWidth,
      };
      const aside = pl.querySelector('aside');
      if (aside) {
        const acr = aside.getBoundingClientRect();
        const asideCs = getComputedStyle(aside);
        const visual = aside.querySelector('.visual');
        const visualCs = visual ? getComputedStyle(visual) : null;
        const visualEl = visual as HTMLElement | null;
        practiceChain = {
          aside: {
            right: Math.round(acr.right + window.scrollX),
            width: Math.round(acr.width * 10) / 10,
            clientWidth: aside.clientWidth,
            scrollWidth: aside.scrollWidth,
            minWidth: asideCs.minWidth,
            display: asideCs.display,
            flexDirection: asideCs.flexDirection,
          },
          visual: visualEl
            ? {
                right: Math.round(visualEl.getBoundingClientRect().right + window.scrollX),
                width: Math.round(visualEl.getBoundingClientRect().width * 10) / 10,
                clientWidth: visualEl.clientWidth,
                scrollWidth: visualEl.scrollWidth,
                minWidth: visualCs!.minWidth,
                whiteSpace: visualCs!.whiteSpace,
                letterSpacing: visualCs!.letterSpacing,
                fontSize: visualCs!.fontSize,
                overflowX: visualCs!.overflowX,
                text: String(visualEl.textContent ?? '').slice(0, 120),
              }
            : null,
        };
      }
    }
    crossing.sort((a, b) => (b.right as number) - (a.right as number));
    return {
      viewport: vw,
      documentScrollWidth: de.scrollWidth,
      count: crossing.length,
      top: crossing.slice(0, 14),
      practiceLayout,
      practiceChain,
    };
  });
  await fs.promises.writeFile(
    testInfo.outputPath(`fraction-parts-lesson-390-${step}-overflow.json`),
    JSON.stringify(payload, null, 2),
  );
}

test.describe('fractions as equal parts lesson (isolated Edge, 390x844)', () => {
  test('gated prerequisites seed, keyboard lesson, exact accessible strip, worked answer — no overflow, no pageerror', async ({ page }, testInfo) => {
    test.setTimeout(120_000);

    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(String(err)));

    await page.setViewportSize({ width: 390, height: 844 });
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

    // 2. Seed counting + equal-groups mastery into ONLY stack.dbPath.
    const seeded = seedPrerequisites();
    expect(path.resolve(seeded.db_path)).toBe(path.resolve(stack.dbPath));
    expect(seeded.mastered['sn.counting']).toBe(true);
    expect(seeded.mastered['sn.equal_groups']).toBe(true);
    // Equal-groups mastery satisfies the fractions prerequisite at the store
    // level; the served lesson is still verified through the browser below.
    expect(seeded.fraction_parts_lock_reason).toBeNull();

    // 3. Reload Today — the same browser tab now sees the seeded mastery.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Today', level: 2 })).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 30_000 });

    const fractionCard = page.locator('.card.skill-card').filter({
      has: page.getByRole('heading', { name: 'Fractions as equal parts', level: 3 }),
    });
    await expect(fractionCard).toHaveCount(1, { timeout: 60_000 });
    await expect(fractionCard.locator('.tag')).toHaveText('playable');

    // Keyboard entry: focus the real Open lesson control and press Enter.
    const openLesson = fractionCard.getByRole('button', { name: 'Open lesson', exact: true });
    await expect(openLesson).toBeVisible({ timeout: 30_000 });
    await openLesson.focus();
    await page.keyboard.press('Enter');

    const lessonHeading = page.getByRole('heading', { name: 'Fractions as equal parts', level: 2 });
    await expect(lessonHeading).toBeVisible({ timeout: 30_000 });

    // Exact accessible SVG contract: role image, exact accessible name.
    const strip = page.getByRole('img', { name: STRIP_LABEL, exact: true });
    await expect(strip).toHaveCount(1, { timeout: 30_000 });
    await expect(strip).toBeVisible();
    await expect(strip).toHaveAttribute('role', 'img');
    await expect(strip).toHaveAccessibleName(STRIP_LABEL);
    expect(await strip.evaluate((el) => el.tagName.toLowerCase())).toBe('svg');

    // Worked example: the static 2/4 answer is visible and textual.
    const example = page.locator('.example');
    await expect(example).toBeVisible();
    await expect(example).toContainText('Worked example');
    await expect(example).toContainText('split into 4 equal sections');
    await expect(example).toContainText('2 of those sections are shaded');
    await expect(example.locator('.mono')).toHaveText('2/4');

    // 390px: the strip and lesson must not widen the document.
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    if (scrollWidth > 390 + 2) await dumpLayoutFailure(page, testInfo, 'lesson');
    expect(scrollWidth).toBeLessThanOrEqual(390 + 2);

    // Synthetic fixture evidence only — this run's temp DB and lesson page.
    await page.screenshot({
      path: testInfo.outputPath('fraction-parts-lesson-390-full.png'),
      fullPage: true,
    });
    const box = await strip.boundingBox();
    const viewport = await page.evaluate(() => ({
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
    }));
    const evidence = {
      viewport,
      documentScrollWidth: scrollWidth,
      lessonHeading: ((await lessonHeading.textContent()) ?? '').trim(),
      strip: {
        tag: await strip.evaluate((el) => el.tagName.toLowerCase()),
        role: await strip.getAttribute('role'),
        accessibleName: await strip.getAttribute('aria-label'),
        width: box ? Math.round(box.width) : null,
        height: box ? Math.round(box.height) : null,
      },
      workedAnswer: ((await example.locator('.mono').textContent()) ?? '').trim(),
    };
    fs.writeFileSync(
      testInfo.outputPath('fraction-parts-lesson-390-dom.json'),
      JSON.stringify(evidence, null, 2),
    );

    // 4. Optional independent-practice check: a fresh textual question from
    // the real POST, and no strip/SVG in the practice area. Do not grade —
    // the backend journey owns answer correctness.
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

    const practiceBody = (await practiceResponse.json()) as { prompt: string; attempt_id: string };
    const promptBox = page.locator('.practice-layout .prompt-box');
    await expect(promptBox).toHaveText(practiceBody.prompt, { timeout: 30_000 });
    const promptText = ((await promptBox.textContent()) ?? '').trim();
    expect(promptText).toBe(practiceBody.prompt);
    expect(promptText).toMatch(PRACTICE_PROMPT);
    expect(practiceBody).not.toHaveProperty('fraction_strip');
    await expect(page.locator('.practice-layout svg')).toHaveCount(0);

    const practiceScrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    if (practiceScrollWidth > 390 + 2) await dumpLayoutFailure(page, testInfo, 'practice');
    expect(practiceScrollWidth).toBeLessThanOrEqual(390 + 2);

    // Nothing threw on the whole path.
    expect(pageErrors).toEqual([]);
  });
});
