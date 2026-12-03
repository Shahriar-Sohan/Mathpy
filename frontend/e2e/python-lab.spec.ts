// Browser acceptance tests for the beginner Python labs (PYLAB-01).
//
// Real Edge interactions against an isolated, disposable backend (temp SQLite
// under .scratch/python-lab/review/ — never the live DB). These tests pin the
// behaviour of the Step-through flow and the visual maths:
//
//   - Run (full): reveals every event, banner "Done", prediction check enabled.
//   - Step: can START the program from the beginning and single-step one event
//     at a time (never disabled on load), and can REPLAY from a finished run.
//   - Meta / output / trace reflect the revealed PREFIX, never the final answer.
//   - Edits invalidate in-flight results and clear stale visuals.
//   - The rover covers negative and earlier extrema and keeps ticks bounded.
//   - Cargo rows never claim multiplication that isn't justified and cap the
//     drawn dots while keeping exact numeric answers.
//   - The prediction box is whole-number-strict and never truncates.
//
// Screenshots are written under .scratch/python-lab/review/.
import { test, expect, type Page } from '@playwright/test';
import path from 'node:path';
import fs from 'node:fs';
import { startPythonLabStack, type PythonLabStack } from './python-lab-stack';

const EDGE_CHANNEL = 'msedge';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const REVIEW_DIR = path.join(projectRoot, '.scratch', 'python-lab', 'acceptance');

const ROVER_SKILL = 'sn.counting';
const CARGO_SKILL = 'sn.equal_groups';

const ROVER_STARTER = `# Rover trail — move the rover one step per loop.
step = 1

for i in range(5):
    move(step)

print(step)
print(i)
`;

const CARGO_STARTER = `# Cargo rows — add one row per loop (repeated addition).
groups = 3
parts = 4
total = 0

for i in range(groups):
    move(parts)
    total = total + parts

print(total)
`;

let stack: PythonLabStack;

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startPythonLabStack(projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

async function openLab(page: Page, skillId: string) {
  const resp = await page.goto(`${stack.baseUrl}/api/labs/python/${skillId}`, {
    waitUntil: 'domcontentloaded',
  });
  expect(resp?.status(), `GET ${skillId}`).toBe(200);
}

function trackedScreenshots() {
  return REVIEW_DIR;
}

// Wait until the Step counter reads exactly "Events shown: n of N".
async function expectCounter(page: Page, revealed: number, total: number) {
  await expect(page.locator('#stepCounter')).toHaveText(
    `Events shown: ${revealed} of ${total}`,
    { timeout: 20000 },
  );
}

async function clickStep(page: Page) {
  await page.locator('#stepBtn').click();
}

async function shot(page: Page, name: string) {
  const dir = trackedScreenshots();
  fs.mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, name), fullPage: true });
}

test.describe('Python labs (isolated Edge)', () => {
  test.describe('rover — Step-through and truthful visuals', () => {
    test('load: Step is enabled, prediction check is disabled (no premature check)', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      await expect(page.locator('#stepBtn')).toBeEnabled();
      await expect(page.locator('#runBtn')).toBeEnabled();
      await expect(page.locator('#checkBtn')).toBeDisabled();
      await expect(page.locator('#visual')).toContainText(/trail draws itself/i);
      await expect(page.locator('#trace')).toContainText(/nothing to show/i);
    });

    test('Run (full) reveals every event, then offers the prediction check', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await expect(page.locator('#stepCounter')).toHaveText('Events shown: 14 of 14');
      await expect(page.locator('#trace tbody tr').first()).toBeVisible();
      // meta / output reflect the full trace
      await expect(page.locator('#meta')).toContainText(/position\s+5/i);
      const output = await page.locator('#outputBox').textContent();
      expect(output).toContain('1');
      expect(output).toContain('4');
      // prediction check is enabled and works
      await expect(page.locator('#checkBtn')).toBeEnabled();
      await page.locator('#predictInput').fill('5');
      await page.locator('#checkBtn').click();
      await expect(page.locator('#predictionNote')).toContainText(/match/i);
      // wrong prediction is reported, not hidden
      await page.locator('#predictInput').fill('7');
      await page.locator('#checkBtn').click();
      await expect(page.locator('#predictionNote')).toContainText(/predicted 7/i);
      await shot(page, 'rover-run-full.png');
    });

    test('Step starts the program from the beginning and single-steps one event at a time', async ({
      page,
    }) => {
      await openLab(page, ROVER_SKILL);
      // first Step click starts the program (never disabled)
      await clickStep(page);
      await expectCounter(page, 1, 14);
      // only the `start` event is revealed: position 0, no variables, no output
      await expect(page.locator('#meta')).toContainText(/position\s+0/i);
      await expect(page.locator('#trace tbody tr')).toHaveCount(1);
      await expect(page.locator('#outputBox')).toContainText(/nothing printed/i);

      // single-step the rover through: start, assign step=1, loop i=0, move(1)
      for (let i = 0; i < 3; i++) await clickStep(page);
      await expectCounter(page, 4, 14);
      await expect(page.locator('#meta')).toContainText(/position\s+1/i);
      await expect(page.locator('#meta')).toContainText(/step=1/i);
      await expect(page.locator('#trace tbody tr')).toHaveCount(4);
      await expect(page.locator('#outputBox')).toContainText(/nothing printed/i);
      await shot(page, 'rover-steps-1-to-4.png');

      // keep stepping: the position advances one move at a time
      await clickStep(page); // loop i=1
      await clickStep(page); // move -> position 2
      await expectCounter(page, 6, 14);
      await expect(page.locator('#meta')).toContainText(/position\s+2/i);
    });

    test('Replay: Step rewinds a finished run and walks it again from the beginning', async ({
      page,
    }) => {
      await openLab(page, ROVER_SKILL);
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await expect(page.locator('#stepCounter')).toHaveText('Events shown: 14 of 14');

      // replay: Step rewinds to 1 event (the start event)
      await clickStep(page);
      await expectCounter(page, 1, 14);
      await expect(page.locator('#meta')).toContainText(/position\s+0/i);
      await expect(page.locator('#outputBox')).toContainText(/nothing printed/i);

      // and can walk forward again
      await clickStep(page);
      await expectCounter(page, 2, 14);
      await expect(page.locator('#meta')).toContainText(/step=1/i);
    });

    test('edits invalidate stale state and in-flight results', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await expect(page.locator('#meta')).toContainText(/position\s+5/i);

      // editing the code must clear the rendered program, visual and output
      await page.locator('#code').fill(
        'step = 3\n\nfor i in range(2):\n    move(step)\n\nprint(step)\nprint(i)',
      );
      await expect(page.locator('#visual')).toContainText(/trail draws itself/i, {
        timeout: 5000,
      });
      await expect(page.locator('#meta')).toBeEmpty();
      await expect(page.locator('#trace tbody tr')).toHaveCount(0);
      await expect(page.locator('#stepCounter')).toHaveText('No run yet.');

      // the edited program runs fresh (position 6, i max 1)
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await expect(page.locator('#meta')).toContainText(/position\s+6/i);
      await expect(page.locator('#outputBox')).toContainText('3');
      await expect(page.locator('#outputBox')).toContainText('1');
    });

    test('negative and out-and-back positions stay visible with bounded ticks', async ({
      page,
    }) => {
      await openLab(page, ROVER_SKILL);
      // out-and-back: 0 -> 6 -> 2 -> -1 (earlier extrema above and below)
      await page.locator('#code').fill('move(6)\nmove(-4)\nmove(-3)');
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      const svg = await page.locator('#visual').innerHTML();
      // the SVG reaches both extremes of the journey (max 6, min -1): ticks
      // cover the negative region, not clipped to [0, 5] like before
      expect(svg).toContain('-2');
      expect(svg).toContain('6');
      expect(svg).toContain('position -1');
      // ticks are bounded (well under a hundred)
      const tickCount = (svg.match(/<line /g) || []).length;
      expect(tickCount).toBeLessThan(40);
      // final position is honest
      await expect(page.locator('#meta')).toContainText(/position\s+-1/i);
      await shot(page, 'rover-negative-out-and-back.png');
    });

    test('bounded tick count stays bounded on large positions', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      await page.locator('#code').fill('for i in range(10):\n    move(100)');
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      const svg = await page.locator('#visual').innerHTML();
      const tickCount = (svg.match(/<line /g) || []).length;
      expect(tickCount).toBeLessThan(40);
      // exact numeric answer still shown
      await expect(page.locator('#meta')).toContainText(/position\s+1000/i);
    });

    test('wrong code fails recoverably with a visible error, no stale visuals', async ({
      page,
    }) => {
      await openLab(page, ROVER_SKILL);
      await page.locator('#code').fill('for i in range(2):\n    move(nope)');
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/did not complete/i, {
        timeout: 15000,
      });
      // no misleading SVG claiming success
      await expect(page.locator('#visual')).not.toContainText(/ended at position/i);
    });
  });

  test.describe('cargo — Step-through and honest maths', () => {
    test('load: Step enabled, prediction check disabled', async ({ page }) => {
      await openLab(page, CARGO_SKILL);
      await expect(page.locator('#stepBtn')).toBeEnabled();
      await expect(page.locator('#checkBtn')).toBeDisabled();
    });

    test('Run (full): equal groups shows correct repeated addition and multiplication', async ({
      page,
    }) => {
      await openLab(page, CARGO_SKILL);
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await expect(page.locator('#stepCounter')).toHaveText('Events shown: 14 of 14');
      await expect(page.locator('#meta')).toContainText(/position\s+12/i);
      await expect(page.locator('#meta')).toContainText(/iterations\s+3/i);
      await expect(page.locator('#outputBox')).toContainText('12');
      const svg = await page.locator('#visual').innerHTML();
      expect(svg).toContain('4 + 4 + 4 = 12');
      expect(svg).toContain('3 groups');
      expect(svg).toContain('× 4');
      // exact dot count: 3 rows × 4 dots = 12 dots (class="dot")
      const dotCount = (svg.match(/class="dot"/g) || []).length;
      expect(dotCount).toBe(12);
      await shot(page, 'cargo-run-full.png');
    });

    test('Step from the beginning and prefix-based output', async ({ page }) => {
      await openLab(page, CARGO_SKILL);
      await clickStep(page);
      await expectCounter(page, 1, 14);
      await expect(page.locator('#meta')).toContainText(/position\s+0/i);
      await expect(page.locator('#outputBox')).toContainText(/nothing printed/i);
      // step through the first row: start, assigns, loop i=0, move(4)
      // (5 more steps: assigns x3 + loop + move)
      for (let i = 0; i < 4; i++) await clickStep(page);
      await expectCounter(page, 5, 14);
      await expect(page.locator('#meta')).toContainText(/position\s+0/i);
      // first row complete: the visual shows 4 dots and the running total
      for (let i = 0; i < 2; i++) await clickStep(page);
      await expectCounter(page, 7, 14);
      await expect(page.locator('#meta')).toContainText(/position\s+4/i);
      await expect(page.locator('#outputBox')).toContainText(/nothing printed/i);
      const svg = await page.locator('#visual').innerHTML();
      expect((svg.match(/class="dot"/g) || []).length).toBe(4);
      await shot(page, 'cargo-steps-1-to-7.png');
    });

    test('unequal rows never claim 3 × k multiplication', async ({ page }) => {
      await openLab(page, CARGO_SKILL);
      await page.locator('#code').fill('for i in range(3):\n    move(i)');
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await expect(page.locator('#meta')).toContainText(/position\s+3/i);
      const svg = await page.locator('#visual').innerHTML();
      // repeated addition is truthful
      expect(svg).toContain('0 + 1 + 2 = 3');
      // but the multiplication equation is NOT claimed
      expect(svg).not.toContain('groups ×');
      expect(svg).not.toContain('× 0');
    });

    test('dots are capped with an honest aggregate, never one circle per item', async ({
      page,
    }) => {
      await openLab(page, CARGO_SKILL);
      await page.locator('#code').fill('for i in range(2):\n    move(100)');
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await expect(page.locator('#meta')).toContainText(/position\s+200/i);
      const svg = await page.locator('#visual').innerHTML();
      const dotCount = (svg.match(/class="dot"/g) || []).length;
      // at most 2 rows × 18 dots = 36 circles, never 200
      expect(dotCount).toBeLessThanOrEqual(36);
      // the exact numeric answer still shows
      expect(svg).toContain('× 100');
      expect(svg).toContain('200');
    });

    test('large counts (MAX_INT) get an aggregate, not thousands of circles', async ({
      page,
    }) => {
      await openLab(page, CARGO_SKILL);
      await page.locator('#code').fill('move(5000)');
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      const svg = await page.locator('#visual').innerHTML();
      const dotCount = (svg.match(/class="dot"/g) || []).length;
      expect(dotCount).toBeLessThanOrEqual(18);
      expect(svg).toContain('5000');
    });

    test('zero groups: honest empty visual, no fabricated multiplication', async ({
      page,
    }) => {
      await openLab(page, CARGO_SKILL);
      await page.locator('#code').fill('for i in range(0):\n    move(4)');
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await expect(page.locator('#meta')).toContainText(/position\s+0/i);
      await expect(page.locator('#visual')).toContainText(/no rows yet/i);
      const svg = await page.locator('#visual').innerHTML();
      expect(svg).not.toContain('groups ×');
    });
  });

  test.describe('prediction box (safe whole numbers)', () => {
    test('rejects non-whole numbers instead of truncating them', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await page.locator('#predictInput').fill('5.9');
      await page.locator('#checkBtn').click();
      const note = await page.locator('#predictionNote').textContent();
      expect(note).toMatch(/whole|integer|number/i);
      expect(note).not.toContain('predicted 5 ');
    });

    test('rejects unsafe integers (precision loss) with a friendly message', async ({
      page,
    }) => {
      await openLab(page, ROVER_SKILL);
      await page.locator('#runBtn').click();
      await expect(page.locator('#banner')).toContainText(/done/i, { timeout: 15000 });
      await page.locator('#predictInput').fill('9007199254740993');
      await page.locator('#checkBtn').click();
      const note = await page.locator('#predictionNote').textContent();
      expect(note).toMatch(/whole/i);
      // must NOT pretend this equals anything
      expect(note).not.toMatch(/match/i);
    });
  });
  test.describe('keyboard focus retention (PYLAB-01)', () => {
    // Activation in these tests is always a real keyboard press (page.keyboard.press),
    // never locator.press() — which would re-focus its target and mask the bug this
    // suite pins down. Focus is established via Tab navigation exactly like a keyboard
    // user establishes it, and never re-established between presses.
    async function localRunDelay(page: Page, delayMs: number) {
      // Delayed local response: hold the run request open, then let it through to the
      // real isolated backend. Each hit is counted so duplicate execution is observable.
      let hits = 0;
      await page.route('**/api/labs/python/**/run', async (route) => {
        hits += 1;
        await new Promise((resolve) => setTimeout(resolve, delayMs));
        await route.continue();
      });
      return () => hits;
    }

    async function expectFocused(page: Page, id: string) {
      await expect(page.locator(`#${id}`)).toBeFocused();
    }

    test('Step retains focus while pending, fires exactly one fetch, and advances one event per Enter', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      const hits = await localRunDelay(page, 900);

      // keyboard-only navigation: code → Run → Step
      await page.keyboard.press('Tab');
      await expectFocused(page, 'code');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'runBtn');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'stepBtn');

      await page.keyboard.press('Enter'); // Step — the run is now pending
      await expect(page.locator('#banner')).toContainText(/running/i, { timeout: 5000 });

      // focus is retained while the action is pending...
      await expectFocused(page, 'stepBtn');
      // ...and duplicate presses during the pending window never re-fire the fetch
      await page.keyboard.press('Enter');
      await page.keyboard.press('Enter');
      expect(hits()).toBe(1);

      // completion must not steal focus; the revealed prefix survives
      await expectCounter(page, 1, 14);
      await expectFocused(page, 'stepBtn');

      // repeated Enter after completion advances one event — no re-focus needed
      await page.keyboard.press('Enter');
      await expectCounter(page, 2, 14);
      await expectFocused(page, 'stepBtn');
      await page.keyboard.press('Enter');
      await expectCounter(page, 3, 14);
      await expectFocused(page, 'stepBtn');
      expect(hits()).toBe(1); // advancing the revealed prefix never re-fetches
    });

    test('Run keeps focus while pending and executes exactly once', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      const hits = await localRunDelay(page, 900);

      // keyboard-only navigation: code → Run
      await page.keyboard.press('Tab');
      await expectFocused(page, 'code');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'runBtn');

      await page.keyboard.press('Enter'); // Run — the run is now pending
      await expect(page.locator('#banner')).toContainText(/running/i, { timeout: 5000 });
      await expectFocused(page, 'runBtn');

      // duplicate presses during the pending window must not fire a second run
      await page.keyboard.press('Enter');
      await page.keyboard.press('Enter');
      expect(hits()).toBe(1);

      // completion reveals the full trace and never moves focus off the button
      await expect(page.locator('#stepCounter')).toHaveText('Events shown: 14 of 14', { timeout: 20000 });
      await expectFocused(page, 'runBtn');
      expect(hits()).toBe(1);
    });

    test('Step on the cargo lab keeps focus and advances one event per Enter (shared shell)', async ({ page }) => {
      await openLab(page, CARGO_SKILL);
      const hits = await localRunDelay(page, 900);

      await page.keyboard.press('Tab');
      await expectFocused(page, 'code');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'runBtn');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'stepBtn');

      await page.keyboard.press('Enter'); // Step — pending
      await expect(page.locator('#banner')).toContainText(/running/i, { timeout: 5000 });
      await expectFocused(page, 'stepBtn');

      await page.keyboard.press('Enter'); // duplicate attempt — ignored
      expect(hits()).toBe(1);

      await expectCounter(page, 1, 14);
      await expectFocused(page, 'stepBtn');
      await page.keyboard.press('Enter');
      await expectCounter(page, 2, 14);
      await expectFocused(page, 'stepBtn');
      expect(hits()).toBe(1);
    });

    test('Reset stays available while a run is pending and cancels the stale in-flight result', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      const hits = await localRunDelay(page, 1500);

      // keyboard-only navigation: code → Run → Step
      await page.keyboard.press('Tab');
      await expectFocused(page, 'code');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'runBtn');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'stepBtn');

      await page.keyboard.press('Enter'); // Step — pending
      await expect(page.locator('#banner')).toContainText(/running/i, { timeout: 5000 });

      // Reset is reachable and enabled while the run is pending
      await page.keyboard.press('Tab');
      await expectFocused(page, 'resetBtn');
      await expect(page.locator('#resetBtn')).toBeEnabled();

      await page.keyboard.press('Enter'); // Reset — cancels the in-flight run
      await expect(page.locator('#stepCounter')).toHaveText('No run yet.');

      // wait out the pending window — the stale result must never re-render
      await new Promise((resolve) => setTimeout(resolve, 1800));
      await expect(page.locator('#stepCounter')).toHaveText('No run yet.');
      await expect(page.locator('#meta')).toBeEmpty();
      await expect(page.locator('#trace tbody tr')).toHaveCount(0);
      expect(hits()).toBe(1);
    });

    test('completion never steals focus from a user who tabbed away mid-run', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      const hits = await localRunDelay(page, 1200);

      // keyboard-only navigation: code → Run → Step
      await page.keyboard.press('Tab');
      await expectFocused(page, 'code');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'runBtn');
      await page.keyboard.press('Tab');
      await expectFocused(page, 'stepBtn');

      await page.keyboard.press('Enter'); // Step — pending
      await expect(page.locator('#banner')).toContainText(/running/i, { timeout: 5000 });

      // the user tabs on to the prediction box while the run is pending
      await page.keyboard.press('Tab'); // → Reset
      await page.keyboard.press('Tab'); // → prediction input
      await expectFocused(page, 'predictInput');
      const focusIdBefore = await page.evaluate(
        () => (document.activeElement as HTMLElement | null)?.id ?? '',
      );

      // completion must not steal focus back to the button or the body
      await expectCounter(page, 1, 14);
      await expect(page.locator('#banner')).toContainText(/step mode/i, { timeout: 5000 });
      const focusIdAfter = await page.evaluate(
        () => (document.activeElement as HTMLElement | null)?.id ?? '',
      );
      expect(focusIdAfter).toBe(focusIdBefore);
      expect(focusIdAfter).toBe('predictInput');
      expect(hits()).toBe(1);
    });

    test('error completion never steals focus from a user who tabbed away mid-run', async ({ page }) => {
      await openLab(page, ROVER_SKILL);
      await page.locator('#code').fill('move(nope)'); // deliberately invalid program
      const hits = await localRunDelay(page, 1200);

      // keyboard-only navigation from the editor: code → Run
      await page.keyboard.press('Tab');
      await expectFocused(page, 'runBtn');
      await page.keyboard.press('Enter'); // Run — pending
      await expect(page.locator('#banner')).toContainText(/running/i, { timeout: 5000 });

      // the user tabs on to the Step button while the run is pending
      await page.keyboard.press('Tab');
      await expectFocused(page, 'stepBtn');

      // the error lands without stealing focus or rendering a false success
      await expect(page.locator('#banner')).toContainText(/did not complete/i, { timeout: 15000 });
      await expectFocused(page, 'stepBtn');
      await expect(page.locator('#banner')).not.toContainText(/done/i);
      expect(hits()).toBe(1);
    });
  });
});
