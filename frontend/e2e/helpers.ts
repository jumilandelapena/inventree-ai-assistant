import {
  type APIRequestContext,
  type Page,
  expect
} from '@playwright/test';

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

function rows(data: any): any[] {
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
