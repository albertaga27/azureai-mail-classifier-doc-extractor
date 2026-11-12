import { expect, test, type Page } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

test.describe.configure({ mode: 'serial' });

test.beforeEach(async ({ request }) => {
  const session = await (await request.get('/api/session')).json();
  expect(session.mode, 'Use only a synthetic local portal with isolated data').toBe('local');
  expect(session.services.fnol.enabled).toBe(true);
  expect(session.services.claims.enabled).toBe(true);
});

async function noOverflow(page: Page) {
  const width = await page.evaluate(() => ({ viewport: innerWidth, content: document.documentElement.scrollWidth }));
  expect(width.content).toBeLessThanOrEqual(width.viewport);
}

test('FNOL upload, evidence and revision-safe handler decision', async ({ page }) => {
  const failures: string[] = [];
  page.on('pageerror', error => failures.push(error.message));
  await page.goto('/fnol');
  await expect(page.getByRole('heading', { name: 'Notification intake', exact: true })).toBeVisible();
  await page.getByText('Submit synthetic notification', { exact: true }).click();
  await page.getByLabel('Email fixture').setInputFiles(fileURLToPath(new URL('../../../tests/fixtures/motor-repair.eml', import.meta.url)));
  await page.getByLabel('I confirm this file contains synthetic data only').check();
  await page.getByRole('button', { name: 'Submit notification', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Notification fields', exact: true })).toBeVisible();
  await expect.poll(async () => {
    const listing = await (await page.request.get('/api/fnol/cases')).json();
    return listing.items[0]?.active_session || listing.items[0]?.pending_events ? 'busy' : listing.items[0]?.status;
  }).not.toMatch(/busy|received|processing/);
  await page.getByRole('button', { name: 'Refresh notifications', exact: true }).click();
  await page.getByRole('tab', { name: 'Evidence', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Supporting documents', exact: true })).toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Original email', exact: true }).first().click();
  const original = await download;
  const originalPath = await original.path();
  expect(await readFile(originalPath!)).toEqual(await readFile(fileURLToPath(new URL('../../../tests/fixtures/motor-repair.eml', import.meta.url))));
  await page.getByRole('tab', { name: 'Review', exact: true }).click();
  await page.getByLabel('Confirm documentary sufficiency', { exact: true }).check();
  await page.getByLabel('Confirm policy match', { exact: true }).check();
  await page.getByLabel('Decision reason', { exact: true }).fill('Browser-tested synthetic notification and attachment evidence.');
  await expect(page.getByRole('button', { name: 'Submit decision', exact: true })).toBeEnabled();
  const accepted = page.waitForResponse(response => response.url().endsWith('/decisions') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Submit decision', exact: true }).click();
  expect((await accepted).status()).toBe(202);
  await expect.poll(async () => (await (await page.request.get('/api/fnol/cases')).json()).items[0]?.documents_confirmed_by).toBe('local-synthetic-reviewer');
  await noOverflow(page);
  await page.screenshot({ path: 'test-results/fnol-desktop.png', fullPage: true });
  expect(failures).toEqual([]);
});

test('claims simulation, grounded recommendations, complete review and exports', async ({ page }) => {
  const failures: string[] = [];
  page.on('pageerror', error => failures.push(error.message));
  await page.goto('/claims');
  await expect(page.getByRole('heading', { name: 'Claim assessments', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Emit update', exact: true })).toBeEnabled();
  await page.getByLabel('Synthetic update scenario', { exact: true }).selectOption('initial');
  await page.getByRole('button', { name: 'Emit update', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Next best actions', exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.locator('.recommendation')).not.toHaveCount(0);
  const runs = await (await page.request.get('/api/claims/runs')).json();
  const initial = runs.items.find((run: { event: { snapshot: { revision: number } } }) => run.event.snapshot.revision === 1);
  const previous = await (await page.request.get(`/api/claims/claims/${initial.caseId}/runs/${initial.id}/bundle`)).json();
  await page.screenshot({ path: 'test-results/claims-desktop.png', fullPage: true });
  await page.getByRole('tab', { name: 'Evidence', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Source documents', exact: true })).toBeVisible();
  await page.getByRole('tab', { name: 'Assessments', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Weather', exact: true })).toBeVisible();
  await page.getByRole('tab', { name: 'Review', exact: true }).click();
  const actions = page.locator('fieldset.action-review');
  const count = await actions.count();
  expect(count).toBeGreaterThan(0);
  for (let index = 0; index < count; index++) {
    const action = actions.nth(index);
    const decision = index === 0 ? 'Approve' : index === 1 ? 'Edit' : 'Reject';
    await action.getByRole('button', { name: decision, exact: true }).click();
    await action.getByLabel('Action reason', { exact: true }).fill(`Synthetic browser review for action ${index + 1}.`);
    if (decision === 'Edit') {
      await action.getByLabel('Edited title', { exact: true }).fill('Handler-reviewed synthetic action');
      await action.getByRole('textbox', { name: 'Edited rationale', exact: true }).fill('Retain the cited evidence and require manual follow-up.');
    }
  }
  await page.getByLabel('Review reason', { exact: true }).fill('All recommendations reviewed against the synthetic claim evidence.');
  const response = page.waitForResponse(result => result.url().endsWith('/reviews') && result.request().method() === 'POST');
  await page.getByRole('button', { name: 'Publish reviewed bundle', exact: true }).click();
  expect((await response).status()).toBe(200);
  await expect(page.locator('.prior-review')).toContainText('All recommendations reviewed');
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'JSON', exact: true }).click();
  const bundle = JSON.parse(await readFile((await (await download).path())!, 'utf8'));
  expect(bundle.bundle_revision).toBe(previous.bundle_revision + 1);
  expect(bundle.status).toBe('reviewed');
  expect(bundle.reviewed_by).toBe('local-synthetic-reviewer');
  expect(bundle.advisory_only).toBe(true);
  expect(bundle.write_back_performed).toBe(false);
  expect(Object.keys(bundle.reviews)).toHaveLength(count);
  await noOverflow(page);
  expect(failures).toEqual([]);
});

test('desktop and mobile layouts retain review controls without page-width overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const route of ['/fnol', '/claims']) {
    await page.goto(route);
    await expect(page.getByRole('tab', { name: 'Review', exact: true })).toBeVisible();
    await noOverflow(page);
    await page.getByRole('tab', { name: 'Review', exact: true }).click();
    await noOverflow(page);
    await page.screenshot({ path: `test-results/${route.slice(1)}-mobile.png`, fullPage: true });
  }
});

test('a later update supersedes the older run and closes its review', async ({ page }) => {
  await page.goto('/claims');
  await page.getByLabel('Synthetic update scenario', { exact: true }).selectOption('updated');
  await page.getByRole('button', { name: 'Emit update', exact: true }).click();
  await expect.poll(async () => (await (await page.request.get('/api/claims/runs')).json()).items.length).toBeGreaterThan(1);
  await page.getByRole('button', { name: 'Refresh assessments', exact: true }).click();
  const older = page.locator('.work-item').filter({ hasText: 'r1' });
  await expect(older).toHaveCount(1);
  await older.click();
  await expect(page.getByText('Superseded assessment. Review is closed.', { exact: true })).toBeVisible();
  await page.getByRole('tab', { name: 'Review', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Publish reviewed bundle', exact: true })).toBeDisabled();
});