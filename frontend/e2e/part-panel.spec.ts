import { type APIRequestContext, expect, test } from '@playwright/test';

import {
  ADMIN,
  basicAuth,
  findPart,
  getPart,
  login,
  openFeature,
  READER
} from './helpers';

/** A resistor of the demo dataset to work on. */
const PART_NAME = 'R_100K_0603_1%';
const FEATURE = 'part_description';
const ORIGINAL = {
  description: '100K resistor in 0603 SMD package',
  keywords: 'resistor smd 0603'
};

async function resetPart(request: APIRequestContext, id: number) {
  const response = await request.patch(`/api/part/${id}/`, {
    data: ORIGINAL,
    headers: basicAuth(ADMIN)
  });
  expect(response.ok()).toBeTruthy();
}

test.describe('Part panel: description and keywords', () => {
  let partId: number;

  test.beforeEach(async ({ request }) => {
    partId = await findPart(request, PART_NAME);
    await resetPart(request, partId);
  });

  test('suggest, edit, approve: the part is updated', async ({
    page,
    request
  }) => {
    await login(page, ADMIN);
    const section = await openFeature(page, partId, FEATURE);
    await expect(page.getByTestId('ai-backend')).toBeVisible();

    await section.getByRole('button', { name: 'Suggest' }).click();
    const proposal = section.getByTestId('ai-proposal').first();
    await expect(proposal).toBeVisible({ timeout: 60_000 });
    await expect(proposal).toContainText(`Now: ${ORIGINAL.description}`);

    // Nothing is written before the click on Approve.
    let part = await getPart(request, partId);
    expect(part.description).toBe(ORIGINAL.description);

    await page.screenshot({ path: 'e2e/output/part-panel.png' });
    const field = proposal.getByLabel('Suggested description');
    const edited = `${await field.inputValue()} - checked`;
    await field.fill(edited);
    await proposal.getByRole('button', { name: 'Approve and save' }).click();

    await expect(
      page.getByText('The suggestion was applied to this record.')
    ).toBeVisible();
    await expect(section.getByTestId('ai-proposal')).toHaveCount(0);
    part = await getPart(request, partId);
    expect(part.description).toBe(edited);
    expect(part.keywords).toContain('resistor');
  });

  test('reject leaves the part alone', async ({ page, request }) => {
    await login(page, ADMIN);
    const section = await openFeature(page, partId, FEATURE);
    await section.getByRole('button', { name: 'Suggest' }).click();
    const proposal = section.getByTestId('ai-proposal').first();
    await expect(proposal).toBeVisible({ timeout: 60_000 });
    await proposal.getByRole('button', { name: 'Reject' }).click();
    await expect(page.getByText('Nothing was changed.')).toBeVisible();
    await expect(section.getByTestId('ai-proposal')).toHaveCount(0);
    const part = await getPart(request, partId);
    expect(part.description).toBe(ORIGINAL.description);
  });

  test('a read-only user cannot ask for a suggestion', async ({ page }) => {
    await login(page, READER);
    const section = await openFeature(page, partId, FEATURE);
    await expect(
      section.getByRole('button', { name: 'Suggest' })
    ).toBeDisabled();
    await expect(
      page
        .getByTestId('ai-feature-part_duplicates')
        .getByRole('button', { name: 'Check' })
    ).toBeDisabled();
  });
});
