import { type APIRequestContext, type Page, expect, test } from '@playwright/test';

/** Demo dataset login with full rights, and a resistor to work on. */
const ADMIN = { username: 'admin', password: 'inventree' };
const READER = { username: 'reader', password: 'readonly' };
const PART_NAME = 'R_100K_0603_1%';
const ORIGINAL = {
  description: '100K resistor in 0603 SMD package',
  keywords: 'resistor smd 0603'
};

function basicAuth(user: { username: string; password: string }) {
  const token = Buffer.from(`${user.username}:${user.password}`).toString('base64');
  return { Authorization: `Basic ${token}` };
}

async function findPart(request: APIRequestContext): Promise<number> {
  const response = await request.get('/api/part/', {
    params: { search: PART_NAME, limit: 1 },
    headers: basicAuth(ADMIN)
  });
  expect(response.ok()).toBeTruthy();
  const data = await response.json();
  return data.results[0].pk;
}

async function resetPart(request: APIRequestContext, id: number) {
  const response = await request.patch(`/api/part/${id}/`, {
    data: ORIGINAL,
    headers: basicAuth(ADMIN)
  });
  expect(response.ok()).toBeTruthy();
}

async function login(page: Page, user: { username: string; password: string }) {
  await page.goto('/web/login');
  await page.getByLabel('login-username').fill(user.username);
  await page.getByLabel('login-password').fill(user.password);
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.waitForURL(/\/web\/home/);
}

async function openPanel(page: Page, partId: number) {
  await page.goto(`/web/part/${partId}/inventree-ai-panel`);
  await expect(page.getByTestId('ai-feature-part_description')).toBeVisible();
}

test.describe('Part panel: description and keywords', () => {
  let partId: number;

  test.beforeEach(async ({ request }) => {
    partId = await findPart(request);
    await resetPart(request, partId);
  });

  test('suggest, edit, approve: the part is updated', async ({ page, request }) => {
    await login(page, ADMIN);
    await openPanel(page, partId);
    await expect(page.getByTestId('ai-backend')).toBeVisible();

    await page.getByRole('button', { name: 'Suggest' }).click();
    const proposal = page.getByTestId('ai-proposal').first();
    await expect(proposal).toBeVisible({ timeout: 60_000 });
    await expect(proposal).toContainText(`Now: ${ORIGINAL.description}`);

    // Nothing is written before the click on Approve.
    let part = await (
      await request.get(`/api/part/${partId}/`, { headers: basicAuth(ADMIN) })
    ).json();
    expect(part.description).toBe(ORIGINAL.description);

    await page.screenshot({ path: 'e2e/output/part-panel.png' });
    const field = proposal.getByLabel('Suggested description');
    const edited = `${await field.inputValue()} - checked`;
    await field.fill(edited);
    await proposal.getByRole('button', { name: 'Approve and save' }).click();

    await expect(page.getByText('The suggestion was applied to this record.')).toBeVisible();
    await expect(page.getByTestId('ai-proposal')).toHaveCount(0);
    part = await (
      await request.get(`/api/part/${partId}/`, { headers: basicAuth(ADMIN) })
    ).json();
    expect(part.description).toBe(edited);
    expect(part.keywords).toContain('resistor');
  });

  test('reject leaves the part alone', async ({ page, request }) => {
    await login(page, ADMIN);
    await openPanel(page, partId);
    await page.getByRole('button', { name: 'Suggest' }).click();
    const proposal = page.getByTestId('ai-proposal').first();
    await expect(proposal).toBeVisible({ timeout: 60_000 });
    await proposal.getByRole('button', { name: 'Reject' }).click();
    await expect(page.getByText('Nothing was changed.')).toBeVisible();
    await expect(page.getByTestId('ai-proposal')).toHaveCount(0);
    const part = await (
      await request.get(`/api/part/${partId}/`, { headers: basicAuth(ADMIN) })
    ).json();
    expect(part.description).toBe(ORIGINAL.description);
  });

  test('a read-only user cannot ask for a suggestion', async ({ page }) => {
    await login(page, READER);
    await openPanel(page, partId);
    await expect(page.getByRole('button', { name: 'Suggest' })).toBeDisabled();
  });
});
