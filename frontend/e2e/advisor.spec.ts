import {
  type APIRequestContext,
  expect,
  type Page,
  test
} from '@playwright/test';

import {
  ADMIN,
  basicAuth,
  findPart,
  getPart,
  login,
  openFeature,
  READER
} from './helpers';

/**
 * The advice features on the demo dataset, with the mock backend: the "AI
 * Advisor" page, the BOM check and the storage location on a part, and the
 * risk of one build order.
 *
 * The demo dataset has almost no recent stock history, so run
 * demo/seed_history.py once before these tests (see the README). Run it again
 * when the tests are run weeks later: it moves that history up to today.
 */

const headers = basicAuth(ADMIN);

/** The description the plugin gives a purchase order it creates. */
const ORDER_DESCRIPTION = 'Suggested by the reorder advice of the AI assistant';

/** Wait until no toast covers the page (they stay open under the mouse). */
async function quiet(page: Page) {
  await page.mouse.move(5, 5);
  await expect(page.locator('.mantine-Notification-root')).toHaveCount(0, {
    timeout: 15_000
  });
}

async function openAdvisor(page: Page) {
  await page.goto('/web/plugin/inventree-ai/advisor');
  const advisor = page.getByTestId('ai-advisor');
  await expect(advisor).toBeVisible();
  await expect(advisor.getByTestId('ai-backend')).toHaveText(/Mock backend/);
  return advisor;
}

/** Run one check of the page and return its section once the result is there. */
async function check(page: Page, feature: string) {
  const section = page.getByTestId(`ai-advisor-${feature}`);
  await section.getByRole('button', { name: /^Check/ }).click();
  await expect(section.getByTestId('ai-advice')).toBeVisible({
    timeout: 60_000
  });
  await expect(
    section.getByRole('button', { name: 'Check again' })
  ).toBeEnabled({ timeout: 60_000 });
  return section;
}

/** Open the suggested purchase order of a supplier and return its card. */
async function openOrder(
  section: ReturnType<Page['getByTestId']>,
  supplier: string
) {
  const item = section
    .getByTestId('ai-advisor-order')
    .filter({ hasText: `Purchase order for ${supplier}` });
  const card = item.getByTestId('ai-proposal');
  if (!(await card.isVisible())) {
    await item.getByRole('button', { name: new RegExp(supplier) }).click();
  }
  await expect(card).toBeVisible();
  return card;
}

/** A picture of the top of a section that is too long to show whole. */
async function shootTop(
  page: Page,
  section: ReturnType<Page['getByTestId']>,
  path: string,
  height: number
) {
  // Bring its top just below InvenTree's fixed header.
  await section.evaluate((element) =>
    element.scrollIntoView({ block: 'start' })
  );
  await section.hover({ position: { x: 5, y: 5 }, force: true });
  await page.mouse.wheel(0, -80);
  await page.waitForTimeout(300);
  const box = await section.boundingBox();
  const view = page.viewportSize();
  if (!box || !view) {
    throw new Error('The section is not on the page.');
  }
  const top = Math.max(box.y, 0);
  await page.screenshot({
    path,
    clip: {
      x: box.x,
      y: top,
      width: box.width,
      height: Math.min(box.height, height, view.height - top)
    }
  });
}

function finding(section: ReturnType<Page['getByTestId']>, title: string) {
  return section.getByTestId('ai-finding').filter({ hasText: title }).first();
}

/** Remove the draft purchase orders an earlier run of these tests created. */
async function removeDraftOrders(request: APIRequestContext) {
  const response = await request.get('/api/order/po/', {
    params: { outstanding: true, limit: 200 },
    headers
  });
  expect(response.ok()).toBeTruthy();
  const data = await response.json();
  const orders: any[] = Array.isArray(data) ? data : data.results;
  for (const order of orders) {
    if (order.description !== ORDER_DESCRIPTION) {
      continue;
    }
    const gone = await request.delete(`/api/order/po/${order.pk}/`, {
      headers
    });
    if (!gone.ok()) {
      await request.post(`/api/order/po/${order.pk}/cancel/`, { headers });
    }
  }
}

test.beforeAll(async ({ request }) => {
  await removeDraftOrders(request);
});

test.afterAll(async ({ request }) => {
  await removeDraftOrders(request);
});

test('what to order: the parts, a supplier filter and how it was worked out', async ({
  page
}) => {
  await login(page, ADMIN);
  // The page is in InvenTree's navigation.
  await page.getByRole('tab', { name: 'AI Advisor' }).click();
  await page.waitForURL(/\/web\/plugin\/inventree-ai\/advisor/);
  await expect(page.getByTestId('ai-advisor')).toBeVisible();

  const section = await check(page, 'reorder_advice');
  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    /^\d+ of \d+ parts need ordering, \d+ of them now\.$/
  );
  await expect(section.getByTestId('ai-advice-summary')).toContainText(
    'cannot wait'
  );

  // A screw whose steady use was seeded: it runs out before a delivery.
  const screw = finding(section, 'M3x25 SHS-ALL');
  await expect(screw).toHaveAttribute('data-level', 'high');
  await expect(screw).toContainText('Order now');
  await expect(screw).toContainText('McMaster-Carr');
  await expect(screw.getByTestId('ai-finding-reason')).toContainText(
    /At [\d.]+ a day the free stock of 8 lasts [\d.]+ days\./
  );
  await expect(screw.getByTestId('ai-finding-figures')).toContainText('Lasts');
  await expect(screw.getByTestId('ai-finding-figures')).toContainText('Order');
  await expect(screw.getByTestId('ai-finding-note')).toContainText(
    'runs out before a new delivery'
  );

  // One suggested purchase order per supplier.
  const orders = section.getByTestId('ai-advisor-orders');
  const order = await openOrder(section, 'McMaster-Carr');
  await expect(order).toContainText('3 parts on the list are bought from');
  await expect(
    order.getByRole('button', { name: 'Approve and create draft order' })
  ).toBeVisible();
  expect(await orders.getByTestId('ai-advisor-order').count()).toBeGreaterThan(
    1
  );

  await quiet(page);
  await page.screenshot({ path: 'e2e/output/advisor-reorder.png' });

  // The list can be narrowed to one supplier.
  const all = await section.getByTestId('ai-finding').count();
  await section.getByLabel('Supplier').click();
  await page.getByRole('option', { name: /^McMaster-Carr \(\d+\)$/ }).click();
  const some = await section.getByTestId('ai-finding').count();
  expect(some).toBeGreaterThan(0);
  expect(some).toBeLessThan(all);
  for (const card of await section.getByTestId('ai-finding').all()) {
    await expect(card).toContainText('McMaster-Carr');
  }

  // How the numbers came about can be read.
  await section
    .getByRole('button', { name: 'How this was worked out' })
    .click();
  await expect(section.getByTestId('ai-advice-basis')).toContainText(
    'Only active parts that are bought are looked at.'
  );
  // For the picture, the suggested order is folded away again.
  await section
    .getByTestId('ai-advisor-order')
    .filter({ hasText: 'Purchase order for McMaster-Carr' })
    .getByRole('button', { name: /McMaster-Carr/ })
    .click();
  await expect(order).toBeHidden();
  await section.screenshot({ path: 'e2e/output/advisor-findings.png' });

  // A part leads to its page.
  await screw.getByRole('link', { name: 'M3x25 SHS-ALL' }).click();
  await page.waitForURL(/\/web\/part\/\d+/);
});

test('approving a suggested order creates a draft purchase order', async ({
  page,
  request
}) => {
  await login(page, ADMIN);
  await openAdvisor(page);
  const section = await check(page, 'reorder_advice');

  const card = await openOrder(section, 'McMaster-Carr');
  await expect(card).toContainText('It is not placed.');
  // One line is left out and one quantity is changed.
  await card.getByRole('checkbox', { name: /^Include m6x5 shs-pla/ }).uncheck();
  await card
    .getByRole('textbox', { name: /^Suggested m3x25 shs-all/ })
    .fill('60');
  await card.scrollIntoViewIfNeeded();
  await card.screenshot({ path: 'e2e/output/advisor-order.png' });
  await card
    .getByRole('button', { name: 'Approve and create draft order' })
    .click();

  const created = section.getByTestId('ai-advisor-created');
  await expect(created).toBeVisible({ timeout: 30_000 });
  await expect(created).toContainText('for McMaster-Carr');
  await expect(created).toContainText('Check again to bring it up');
  await expect(card).toHaveCount(0);

  const link = created.getByRole('link');
  const href = (await link.getAttribute('href')) ?? '';
  const pk = Number(href.match(/purchase-order\/(\d+)/)?.[1]);
  expect(pk).toBeGreaterThan(0);

  // The order is a draft of the approving person, with the edited lines.
  const order = await (
    await request.get(`/api/order/po/${pk}/`, { headers })
  ).json();
  expect(order.status).toBe(10);
  expect(order.description).toBe(ORDER_DESCRIPTION);
  expect(order.supplier_name ?? order.supplier_detail?.name).toBe(
    'McMaster-Carr'
  );
  const data = await (
    await request.get('/api/order/po-line/', {
      params: { order: pk, part_detail: true },
      headers
    })
  ).json();
  const lines: any[] = Array.isArray(data) ? data : data.results;
  const bySku = Object.fromEntries(
    lines.map((line) => [line.supplier_part_detail?.SKU ?? line.sku, line])
  );
  expect(Object.keys(bySku).sort()).toEqual([
    'MMC-M325-ALL-SHS',
    'MMC-M520-ALL-SHS'
  ]);
  expect(Number(bySku['MMC-M325-ALL-SHS'].quantity)).toBe(60);

  // What is on order now counts: a new check no longer lists these screws.
  await quiet(page);
  const again = await check(page, 'reorder_advice');
  await expect(finding(again, 'M3x25 SHS-ALL')).toHaveCount(0);
  await expect(finding(again, 'M6x5 SHS-PLA')).toBeVisible();

  await created.getByRole('link').click();
  await page.waitForURL(new RegExp(`/web/purchasing/purchase-order/${pk}`));
});

test('build orders that are held up, with the parts they wait for', async ({
  page
}) => {
  await login(page, ADMIN);
  await openAdvisor(page);
  const section = await check(page, 'build_risk_all');
  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    /^\d+ of \d+ open build orders are held up/
  );
  const first = section.getByTestId('ai-finding').first();
  await expect(first).toHaveAttribute('data-level', 'high');
  await expect(first).toContainText('Short of parts');
  await expect(first.getByTestId('ai-finding-reason')).toContainText(
    /\d+ of \d+ lines cannot be covered/
  );
  await expect(first.getByTestId('ai-finding-item').first()).toContainText(
    /short by [\d.]+: [\d.]+ missing, [\d.]+ free/
  );
  await expect(first.getByTestId('ai-finding-note')).toContainText(
    'Buy or free up the missing parts'
  );
  await quiet(page);
  // The build order and its parts are links to their pages.
  await expect(first.getByRole('link').first()).toHaveAttribute(
    'href',
    /\/web\/manufacturing\/build-order\/\d+/
  );
  await expect(
    first.getByTestId('ai-finding-item').first().getByRole('link')
  ).toHaveAttribute('href', /\/web\/part\/\d+/);
  await shootTop(page, section, 'e2e/output/advisor-builds.png', 1000);
});

test('stock that does not add up', async ({ page }) => {
  await login(page, ADMIN);
  await openAdvisor(page);
  const section = await check(page, 'stock_anomalies');
  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    /^\d+ findings? in the last 180 days of stock history/
  );

  const pattern = finding(section, 'M5x10 SHS-ALL');
  await expect(pattern).toContainText('Serious');
  await expect(pattern.getByTestId('ai-finding-reason')).toHaveText(
    'Counted short 3 times in 180 days, 33 missing in total.'
  );
  await expect(pattern.getByTestId('ai-finding-note')).toContainText(
    'repeated shortfalls'
  );

  const gap = finding(section, 'M4x15 SHS-ALL');
  await expect(gap.getByTestId('ai-finding-reason')).toContainText(
    'found 430 where 578 was on record: 148 fewer (26%)'
  );
  await expect(gap.getByTestId('ai-finding-figures')).toContainText('-148');

  const odd = finding(section, 'M6x10 SHS-ALL');
  await expect(odd).toContainText('Worth a check');
  await expect(odd.getByTestId('ai-finding-reason')).toContainText(
    '80 was removed by hand in one go. The usual removal of this part is 10.'
  );
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/advisor-anomalies.png' });
});

test('a reader gets the advice but cannot order', async ({
  page,
  browser
}) => {
  // The suggestions a purchaser got stay open for others to see.
  const purchaser = await browser.newContext();
  const theirs = await purchaser.newPage();
  await login(theirs, ADMIN);
  await openAdvisor(theirs);
  await check(theirs, 'reorder_advice');
  await purchaser.close();

  await login(page, READER);
  await openAdvisor(page);
  const section = await check(page, 'reorder_advice');
  await expect(section.getByTestId('ai-finding').first()).toBeVisible();
  const orders = section.getByTestId('ai-advisor-orders');
  const order = await openOrder(section, 'McMaster-Carr');
  await expect(order).toContainText(
    'You need permission to add purchase orders to approve this.'
  );
  await expect(orders.getByRole('button', { name: /Approve/ })).toHaveCount(0);
});

test('the BOM check on an assembly', async ({ page, request }) => {
  const assembly = await findPart(request, 'Doohickey');
  await login(page, ADMIN);
  const section = await openFeature(page, assembly, 'bom_check');
  await section.getByRole('button', { name: 'Check' }).click();
  const advice = section.getByTestId('ai-advice');
  await expect(advice).toBeVisible({ timeout: 60_000 });
  await expect(advice.getByTestId('ai-advice-headline')).toHaveText(
    /^\d+ findings? on \d+ lines/
  );
  const first = advice.getByTestId('ai-finding').first();
  await expect(first).toContainText('For information');
  await expect(first.getByTestId('ai-finding-reason')).toHaveText(
    'This component is bought, but no supplier is set for it.'
  );
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/bom-check.png' });

  // A part that is no assembly has no BOM to check.
  const screw = await findPart(request, 'M3x25 SHS-ALL');
  await page.goto(`/web/part/${screw}/inventree-ai-panel`);
  await expect(page.getByTestId('ai-feature-stock_location')).toBeVisible();
  await expect(page.getByTestId('ai-feature-bom_check')).toHaveCount(0);
});

test('the risk of one build order, on its page', async ({ page, request }) => {
  const data = await (
    await request.get('/api/build/', {
      params: { outstanding: true, limit: 50 },
      headers
    })
  ).json();
  const builds: any[] = Array.isArray(data) ? data : data.results;
  const build = builds.find((item) => item.reference === 'BO0013');
  expect(build, 'demo build order BO0013').toBeTruthy();

  await login(page, ADMIN);
  await page.goto(
    `/web/manufacturing/build-order/${build.pk}/inventree-ai-panel`
  );
  const section = page.getByTestId('ai-feature-build_risk');
  await expect(section).toBeVisible();
  await section.getByRole('button', { name: 'Check' }).click();
  const advice = section.getByTestId('ai-advice');
  await expect(advice).toBeVisible({ timeout: 60_000 });
  await expect(advice.getByTestId('ai-advice-headline')).toContainText(
    /\d+ of \d+ lines cannot be covered/
  );
  await expect(advice.getByTestId('ai-advice-summary')).toContainText(
    'Buy or free up the missing parts'
  );
  const line = advice.getByTestId('ai-finding').first();
  await expect(line).toContainText('Short of parts');
  await expect(line.getByTestId('ai-finding-reason')).toHaveText(
    /^Short by [\d.]+: [\d.]+ missing, [\d.]+ free\.$/
  );
  await quiet(page);
  await shootTop(page, section, 'e2e/output/build-risk.png', 760);
});

test('where to store a part: suggested, approved, saved', async ({
  page,
  request
}) => {
  const part = await findPart(request, 'C_100pF_0402');
  const reset = () =>
    request.patch(`/api/part/${part}/`, {
      data: { default_location: null },
      headers
    });
  await reset();
  try {
    await login(page, ADMIN);
    const section = await openFeature(page, part, 'stock_location');
    await section.getByRole('button', { name: 'Suggest' }).click();
    const card = section.getByTestId('ai-proposal');
    await expect(card).toBeVisible({ timeout: 60_000 });
    const row = card.getByTestId('ai-row-default_location');
    await expect(row).toContainText('Default location');
    await expect(row).toContainText('Now: (none)');
    const shown = await row.innerText();
    await quiet(page);
    await section.screenshot({ path: 'e2e/output/location.png' });

    await card.getByRole('button', { name: 'Approve and save' }).click();
    await expect(card).toHaveCount(0, { timeout: 30_000 });
    const saved = await getPart(request, part);
    expect(saved.default_location).toBeGreaterThan(0);
    const location = await (
      await request.get(`/api/stock/location/${saved.default_location}/`, {
        headers
      })
    ).json();
    expect(shown).toContain(location.pathstring);
  } finally {
    await reset();
  }
});
