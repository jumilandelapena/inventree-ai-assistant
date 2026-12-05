import { type APIRequestContext, expect, type Page } from '@playwright/test';

/** Logins of the InvenTree demo dataset. */
export type User = { username: string; password: string };
export const ADMIN: User = { username: 'admin', password: 'inventree' };
export const READER: User = { username: 'reader', password: 'readonly' };

export function basicAuth(user: User) {
  const token = Buffer.from(`${user.username}:${user.password}`).toString(
    'base64'
  );
  return { Authorization: `Basic ${token}` };
}

const headers = basicAuth(ADMIN);

/** The rows of a list answer, whether it came in pages or not. */
export function rows(data: any): any[] {
  return Array.isArray(data) ? data : data.results;
}

export async function getPart(request: APIRequestContext, id: number) {
  const response = await request.get(`/api/part/${id}/`, { headers });
  expect(response.ok()).toBeTruthy();
  return response.json();
}

export async function findPart(
  request: APIRequestContext,
  name: string
): Promise<number> {
  const response = await request.get('/api/part/', {
    params: { search: name, limit: 20 },
    headers
  });
  expect(response.ok()).toBeTruthy();
  const part = rows(await response.json()).find((p) => p.name === name);
  expect(part, `demo part ${name}`).toBeTruthy();
  return part.pk;
}

export async function findCategory(
  request: APIRequestContext,
  path: string
): Promise<number> {
  const response = await request.get('/api/part/category/', {
    params: { search: path.split('/').pop() ?? path },
    headers
  });
  expect(response.ok()).toBeTruthy();
  const category = rows(await response.json()).find(
    (c) => c.pathstring === path
  );
  expect(category, `demo category ${path}`).toBeTruthy();
  return category.pk;
}

/** Remove parts left behind by an earlier run (a part must be inactive to be deleted). */
export async function deleteParts(request: APIRequestContext, name: string) {
  const response = await request.get('/api/part/', {
    params: { search: name, limit: 50 },
    headers
  });
  for (const part of rows(await response.json())) {
    if (part.name !== name) {
      continue;
    }
    await request.patch(`/api/part/${part.pk}/`, {
      data: { active: false },
      headers
    });
    await request.delete(`/api/part/${part.pk}/`, { headers });
  }
}

/**
 * Create a part. By default InvenTree also gives it the parameters of its
 * category, empty or with the category's default value.
 */
export async function createPart(
  request: APIRequestContext,
  data: { name: string; description: string; category: number },
  categoryParameters = true
): Promise<number> {
  await deleteParts(request, data.name);
  const response = await request.post('/api/part/', {
    data: {
      ...data,
      component: true,
      copy_category_parameters: categoryParameters
    },
    headers
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  return (await response.json()).pk;
}

export async function partParameters(
  request: APIRequestContext,
  id: number
): Promise<Record<string, string>> {
  const response = await request.get('/api/parameter/', {
    params: { model_type: 'part.part', model_id: id },
    headers
  });
  expect(response.ok()).toBeTruthy();
  return Object.fromEntries(
    rows(await response.json()).map((p) => [p.template_detail.name, p.data])
  );
}

export async function relatedParts(
  request: APIRequestContext,
  id: number
): Promise<number[]> {
  const response = await request.get('/api/part/related/', {
    params: { part: id },
    headers
  });
  expect(response.ok()).toBeTruthy();
  return rows(await response.json()).map((r) =>
    r.part_1 === id ? r.part_2 : r.part_1
  );
}

export async function login(page: Page, user: User) {
  await page.goto('/web/login');
  await page.getByLabel('login-username').fill(user.username);
  await page.getByLabel('login-password').fill(user.password);
  await page.getByRole('button', { name: 'Log In' }).click();
  await page.waitForURL(/\/web\/home/);
}

/** Open the AI Assistant panel of a part and return one feature's section. */
export async function openFeature(page: Page, partId: number, feature: string) {
  await page.goto(`/web/part/${partId}/inventree-ai-panel`);
  const section = page.getByTestId(`ai-feature-${feature}`);
  await expect(section).toBeVisible();
  return section;
}

/** A list from InvenTree's API or from the plugin's (then with its own headers). */
export async function list(
  request: APIRequestContext,
  url: string,
  params: Record<string, string | number | boolean>,
  auth: Record<string, string> = headers
): Promise<any[]> {
  const response = await request.get(url, {
    params: { limit: 200, ...params },
    headers: auth
  });
  expect(response.ok(), `${url}: ${await response.text()}`).toBeTruthy();
  return rows(await response.json());
}

/** The id of a purchase, sales or return order of the demo dataset. */
export async function findOrder(
  request: APIRequestContext,
  kind: 'po' | 'so' | 'ro',
  reference: string
): Promise<number> {
  const found = await list(request, `/api/order/${kind}/`, {
    search: reference
  });
  const order = found.find((item) => item.reference === reference);
  expect(order, `demo order ${reference}`).toBeTruthy();
  return order.pk;
}

/** Wait until no toast covers the page (they stay open under the mouse). */
export async function quiet(page: Page) {
  await page.mouse.move(5, 5);
  await expect(page.locator('.mantine-Notification-root')).toHaveCount(0, {
    timeout: 15_000
  });
}

/** Open the AI Assistant panel of a record and return one feature's section. */
export async function openPanel(page: Page, path: string, feature: string) {
  await page.goto(`/web/${path}/inventree-ai-panel`);
  const section = page.getByTestId(`ai-feature-${feature}`);
  await expect(section).toBeVisible();
  return section;
}

export type Section = Awaited<ReturnType<typeof openPanel>>;

/** Start a feature and wait for its findings. */
export async function run(section: Section, button: string) {
  await section.getByRole('button', { name: button, exact: true }).click();
  await expect(section.getByTestId('ai-advice')).toBeVisible({
    timeout: 60_000
  });
  await expect(
    section.getByRole('button', { name: button, exact: true })
  ).toBeEnabled({ timeout: 60_000 });
}

export function finding(section: Section, title: string) {
  return section.getByTestId('ai-finding').filter({ hasText: title }).first();
}

export function proposal(section: Section, title: string) {
  return section.getByTestId('ai-proposal').filter({ hasText: title });
}
