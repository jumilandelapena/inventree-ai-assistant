import { expect, test } from '@playwright/test';

import {
  ADMIN,
  createPart,
  deleteParts,
  findCategory,
  findPart,
  getPart,
  login,
  openFeature,
  partParameters,
  READER,
  relatedParts
} from './helpers';

/**
 * Category, parameters, duplicates, alternatives and search, on the demo
 * dataset with the mock backend. Each test creates the parts it needs and
 * removes them again.
 */
const RESISTOR = 'R_100K_0603_1%';
const RESISTORS = 'Electronics/Passives/Resistors';
const FASTENERS = 'Mechanical/Fasteners';

const MISFILED = 'E2E_R_47K_0805_5%';
const BARE = 'E2E_R_33K_0603_1%';
const TWIN = 'R 100K 0603 1%';

test.afterAll(async ({ request }) => {
  for (const name of [MISFILED, BARE, TWIN]) {
    await deleteParts(request, name);
  }
});

test('category: a misfiled part is moved after approval', async ({
  page,
  request
}) => {
  const resistors = await findCategory(request, RESISTORS);
  const partId = await createPart(request, {
    name: MISFILED,
    description: '47K resistor in 0805 SMD package',
    category: await findCategory(request, FASTENERS)
  });

  await login(page, ADMIN);
  const section = await openFeature(page, partId, 'part_category');
  await section.getByRole('button', { name: 'Suggest' }).click();
  const proposal = section.getByTestId('ai-proposal');
  await expect(proposal).toBeVisible({ timeout: 60_000 });
  await expect(proposal).toContainText(`Now: ${FASTENERS}`);
  await expect(proposal).toContainText(RESISTORS);
  await section.screenshot({ path: 'e2e/output/category.png' });

  await proposal.getByRole('button', { name: 'Approve and save' }).click();
  await expect(
    page.getByText('The suggestion was applied to this record.')
  ).toBeVisible();
  expect((await getPart(request, partId)).category).toBe(resistors);
});

test('parameters: empty and default values are filled, one row is left out', async ({
  page,
  request
}) => {
  const partId = await createPart(request, {
    name: BARE,
    description: '33K resistor in 0603 SMD package',
    category: await findCategory(request, RESISTORS)
  });

  await login(page, ADMIN);
  const section = await openFeature(page, partId, 'part_parameters');
  await section.getByRole('button', { name: 'Suggest' }).click();
  const proposal = section.getByTestId('ai-proposal');
  await expect(proposal).toBeVisible({ timeout: 60_000 });
  await expect(proposal.getByLabel('Suggested resistance (ohms)')).toHaveValue(
    '33kohm'
  );
  // The new part got the category's default package, which the name contradicts.
  const packageRow = proposal
    .locator('[data-testid^="ai-row-"]')
    .filter({ hasText: 'Package' });
  await expect(packageRow).toContainText('Now: 0805');
  await expect(proposal.getByLabel('Suggested package')).toHaveValue('0603');
  await section.screenshot({ path: 'e2e/output/parameters.png' });

  // Nothing is written before the click on Approve.
  const before = await partParameters(request, partId);
  expect(before.Package).toBe('0805');
  expect(before.Resistance).toBe('');

  await proposal.getByLabel('Include tolerance (percent)').uncheck();
  await proposal.getByRole('button', { name: 'Approve and save' }).click();
  await expect(
    page.getByText('The suggestion was applied to this record.')
  ).toBeVisible();
  const after = await partParameters(request, partId);
  expect(after.Resistance).toBe('33kohm');
  expect(after.Package).toBe('0603');
  expect(after.Tolerance).toBe('');
});

test('duplicates: the twin is found and linked after approval', async ({
  page,
  request
}) => {
  const partId = await findPart(request, RESISTOR);
  // Entered a second time, without the parameters of the category.
  const twinId = await createPart(
    request,
    {
      name: TWIN,
      description: '100K resistor 0603',
      category: await findCategory(request, RESISTORS)
    },
    false
  );

  await login(page, ADMIN);
  const section = await openFeature(page, partId, 'part_duplicates');
  await section.getByRole('button', { name: 'Check' }).click();
  const twin = section.locator(
    '[data-testid="ai-match"][data-verdict="duplicate"]'
  );
  await expect(twin).toHaveCount(1, { timeout: 60_000 });
  await expect(twin).toContainText(TWIN);
  await expect(twin).toContainText('Likely duplicate');

  const proposal = section.getByTestId('ai-proposal');
  await expect(proposal).toContainText(TWIN);
  await section.screenshot({ path: 'e2e/output/duplicates.png' });
  expect(await relatedParts(request, partId)).not.toContain(twinId);

  await proposal.getByRole('button', { name: 'Approve and save' }).click();
  await expect(
    page.getByText('The suggestion was applied to this record.')
  ).toBeVisible();
  expect(await relatedParts(request, partId)).toContain(twinId);
});

test('alternatives: candidates are graded, the rest is ruled out', async ({
  page,
  request
}) => {
  const partId = await findPart(request, RESISTOR);
  await login(page, ADMIN);
  const section = await openFeature(page, partId, 'part_alternatives');
  await section.getByRole('button', { name: 'Find' }).click();
  const result = section.getByTestId('ai-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  // Which of the two comes first depends on the parameters the parts have.
  await expect(result).toContainText('R_100K_0402_1%');
  await expect(result).toContainText('R_100K_0805_1%');
  await expect(result).toContainText('Needs a check');
  await expect(result).toContainText('ruled out');
  await section.screenshot({ path: 'e2e/output/alternatives.png' });
});

test('search page: plain words find parts', async ({ page, request }) => {
  const capacitor = await findPart(request, 'C_100nF_0603');
  await login(page, ADMIN);
  await page.getByRole('tab', { name: 'AI Search' }).click();
  await expect(page).toHaveURL(/\/web\/plugin\/inventree-ai\/search/);

  await page
    .getByLabel('Search parts in plain words')
    .fill('100 nF caps in 0603');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  const hits = page.getByTestId('ai-search-hit');
  await expect(hits.first()).toContainText('C_100nF_0603', { timeout: 60_000 });
  await expect(hits.first()).toContainText('Matches: 100nf, capacitor, 0603');
  await expect(page.getByTestId('ai-search-result')).toContainText(
    'Understood as:'
  );
  await page
    .getByTestId('ai-search')
    .screenshot({ path: 'e2e/output/search.png' });

  await hits.first().getByRole('link', { name: 'C_100nF_0603' }).click();
  await expect(page).toHaveURL(new RegExp(`/web/part/${capacitor}/`));
});

test('search page: nothing found says so, and a read-only user can search', async ({
  page
}) => {
  await login(page, READER);
  await page.goto('/web/plugin/inventree-ai/search');
  const box = page.getByLabel('Search parts in plain words');
  await box.fill('zzzqqq xyzzy');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(page.getByTestId('ai-note')).toContainText('No part matches', {
    timeout: 60_000
  });

  await page.getByRole('button', { name: 'RS232 transceiver' }).click();
  await expect(page.getByTestId('ai-search-hit').first()).toContainText(
    'MAX232',
    { timeout: 60_000 }
  );
});
