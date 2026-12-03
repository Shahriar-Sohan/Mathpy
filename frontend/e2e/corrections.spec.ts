// Edge e2e tests for the REMEDY-01 corrections stage.
//
// A real wrong practice answer → the corrections stage lists the mistake with
// its parsed answer and why-it-matters → the learner expands the honest authored
// worked example → starts a fresh retry → the backend generates a distinct
// question of the same skill → the learner answers it through the shared submit
// route → the graded result shows, with no mastery claim. The empty state
// (no mistakes) must be non-misleading too.
//
// Runs on the isolated temporary SQLite stack — the shared production build
// and running stack are never touched, and no test reads or writes the live
// learner database.
import { test, expect, type Page } from '@playwright/test';
import path from 'node:path';
import { startIsolatedStack, type IsolatedStack } from './stack';

const EDGE_CHANNEL = 'msedge';

test.use({ channel: EDGE_CHANNEL });

const projectRoot = path.resolve(__dirname, '..', '..');
const frontendDir = path.resolve(projectRoot, 'frontend');

let stack: IsolatedStack;

test.beforeAll(async () => {
  test.setTimeout(300_000);
  stack = await startIsolatedStack(frontendDir, projectRoot);
});

test.afterAll(async () => {
  await stack?.stop();
});

async function openToday(page: Page) {
  await page.goto(stack.baseUrl);
  await expect(page.locator('.pill .dot.ok')).toBeVisible({ timeout: 60000 });
  await expect(page.locator('#study-session')).toBeVisible({ timeout: 30000 });
}

const card = (page: Page) => page.locator('#study-session');

test.describe('corrections stage (isolated Edge)', () => {
  test('wrong practice → bounded mistake list → expandable worked example → distinct fresh retry → graded feedback', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openToday(page);

    // Start a session; no corrections panel is rendered before the stage is reached.
    await card(page).getByRole('button', { name: /start session/i }).click();
    await expect(card(page)).toContainText(/theory/i, { timeout: 15000 });
    await expect(card(page)).not.toContainText(/corrections — recover from your recent mistakes/i);

    // Advance to practice and complete a deliberately wrong counting answer.
    await card(page).getByRole('button', { name: /advance stage/i }).click();
    await expect(card(page)).toContainText(/practice/i, { timeout: 15000 });

    await card(page).getByRole('button', { name: /start practice/i }).click();
    await expect(page.getByLabel('Your answer')).toBeVisible({ timeout: 15000 });

    // Capture the missed question while the original practice view is still visible,
    // before any submission.
    const missedPrompt = await page.locator('.practice-layout .prompt-box').first().textContent();
    expect(missedPrompt?.trim().length ?? 0, 'missed practice prompt must not be empty').toBeGreaterThan(0);

    await page.getByLabel('Your answer').fill('999');
    await page.getByRole('button', { name: /^Submit$/i }).click();
    await expect(page.locator('.card.feedback')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.card.feedback')).toContainText(/not quite/i);

    // Back to Today, then advance into the corrections stage.
    await page.getByRole('button', { name: /back to today/i }).click();
    await expect(page.locator('#study-session')).toBeVisible({ timeout: 15000 });
    await card(page).getByRole('button', { name: /advance stage/i }).click();
    await expect(card(page)).toContainText(/corrections/i, { timeout: 15000 });

    // The mistake shown later is the exact prompt the learner just missed.
    const mistakePrompt = await card(page).locator('.card .prompt-box').first().textContent();
    expect(mistakePrompt, 'mistake shown later must be the missed practice prompt').toEqual(missedPrompt);

    // The bounded mistake list shows the learner's own wrong answer honestly.
    await expect(card(page).getByText(/corrections — recover from your recent mistakes/i)).toBeVisible({ timeout: 15000 });
    await expect(card(page)).toContainText(/Counting objects/);
    await expect(card(page)).toContainText(/Not quite/i);
    await expect(card(page)).toContainText(/999/);  // the parse the learner submitted
    await expect(card(page)).toContainText(/why it matters/i);

    // Expand the honest authored worked example (no fabricated misconception).
    await card(page).getByRole('button', { name: /show worked example/i }).first().click();
    const workedExample = card(page).getByText('Worked example — this skill', { exact: true }).locator('xpath=..');
    await expect(workedExample).toBeVisible();
    await expect(workedExample.getByText('Example: counting counters', { exact: true })).toBeVisible();
    await expect(workedExample.locator('.prompt-box')).toHaveText('Count the counters: ● ● ● ● ●');
    await expect(workedExample.getByText('Point at each counter: 1, 2, 3, 4, 5.', { exact: true })).toBeVisible();
    await expect(workedExample.getByText('5', { exact: true })).toBeVisible();  // the example answer is authored content

    // Start a fresh retry: the backend generates a DIFFERENT prompt of the same skill.
    await card(page).getByRole('button', { name: /retry with a fresh question/i }).first().click();
    const retryCard = card(page).locator('.card', { has: page.getByLabel('Fresh retry answer') });
    await expect(retryCard).toBeVisible({ timeout: 15000 });
    const retryPrompt = await retryCard.locator('.prompt-box').textContent();
    expect(retryPrompt, 'fresh retry must not replay the missed prompt').not.toEqual(missedPrompt);
    // The retry is not claimed as progress or mastery — it is a fresh practice item.
    await expect(retryCard).toContainText(/practice through the same submit route/i);

    // The learner answers through the shared submit route; the backend grades it.
    const retryAnswer = stack.getCurrentRetryAnswer();
    expect(retryAnswer, 'fresh retry answer readable from the isolated temp DB').not.toBeNull();
    await retryCard.getByLabel('Fresh retry answer').fill(retryAnswer as string);
    await retryCard.getByRole('button', { name: /submit retry/i }).click();
    // Exact verification heading — a regex /verified/ would also match "Unverified".
    await expect(
      card(page).locator('.card.feedback').getByText('Verified ✓', { exact: true }),
    ).toBeVisible({ timeout: 15000 });

    // The mistake list still honestly shows the original slip (nothing is hidden).
    await expect(card(page)).toContainText(/Counting objects/);
    await expect(card(page)).toContainText(/999/);
  });
});
