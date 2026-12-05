import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import {
  type APIRequestContext,
  expect,
  type Page,
  test
} from '@playwright/test';

import { ADMIN, basicAuth, deleteParts, login, READER } from './helpers';

/**
 * The order features on the demo dataset, with the mock backend: a supplier's
 * quote, a customer's message, where an order stands, and what to do with
 * returned items.
 *
 * The sample quotes are from a made-up supplier. Run demo/seed_orders.py once
 * before these tests (see the README): it adds that supplier.
 */

const headers = basicAuth(ADMIN);

const SUPPLIER = 'Northfield Components';
const CUSTOMER = 'Customer A';
/** The descriptions the plugin gives the orders it creates. */
const FROM_QUOTE = 'From a supplier quote, read by the AI assistant';
const FROM_MESSAGE = 'From a customer message, read by the AI assistant';
/** What approving the sample quote adds: two supplier parts and one part. */
const NEW_CODES = ['NFC-PH2-254', 'NFC-LED-R0603'];
const NEW_PART = 'LED red 0603 20 mA';
/** Outcome of a returned item that nobody decided on yet. */
const PENDING = 10;

const demo = (name: string) =>
  fileURLToPath(new URL(`../../demo/${name}`, import.meta.url));

function rows(data: any): any[] {
  return Array.isArray(data) ? data : data.results;
}

/**
 * The plugin's own endpoints take a token, not a name and a password.
 * InvenTree shows a token only when it is new, so every run asks for one
 * under a new name and gives it back at the end.
 */
const TOKEN_NAME = `ai-browser-tests-${Date.now()}`;
let tokenHeaders: Record<string, string> | null = null;

async function pluginHeaders(request: APIRequestContext) {
  if (tokenHeaders === null) {
    const response = await request.get('/api/user/token/', {
      params: { name: TOKEN_NAME },
      headers
    });
    expect(response.ok(), await response.text()).toBeTruthy();
    const { token } = await response.json();
    tokenHeaders = { Authorization: `Token ${token}` };
  }
  return tokenHeaders;
}

async function revokeToken(request: APIRequestContext) {
  const response = await request.get('/api/user/tokens/', {
    params: { limit: 200 },
    headers
  });
  if (!response.ok()) {
    return;
  }
  for (const token of rows(await response.json())) {
    if (token.name === TOKEN_NAME) {
      await request.delete(`/api/user/tokens/${token.id}/`, { headers });
    }
  }
  tokenHeaders = null;
}

async function list(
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

async function findCompany(
  request: APIRequestContext,
  name: string
): Promise<number> {
  const found = await list(request, '/api/company/', { search: name });
  const company = found.find((item) => item.name === name);
  expect(
    company,
    `company ${name} (run demo/seed_orders.py first)`
  ).toBeTruthy();
  return company.pk;
}

async function findOrder(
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

/** Remove the draft orders an earlier run of these tests created. */
async function removeDrafts(
  request: APIRequestContext,
  kind: 'po' | 'so',
  filter: Record<string, number>,
  description: string
) {
  for (const order of await list(request, `/api/order/${kind}/`, filter)) {
    if (!String(order.description ?? '').startsWith(description)) {
      continue;
    }
    const gone = await request.delete(`/api/order/${kind}/${order.pk}/`, {
      headers
    });
    if (!gone.ok()) {
      await request.post(`/api/order/${kind}/${order.pk}/cancel/`, { headers });
    }
  }
}

/** Turn down what is still waiting for a decision on a record. */
async function rejectPending(
  request: APIRequestContext,
  modelType: string,
  modelId: number
) {
  const auth = await pluginHeaders(request);
  const pending = await list(
    request,
    '/plugin/inventree-ai/proposals/',
    { model_type: modelType, model_id: modelId, status: 'pending' },
    auth
  );
  for (const proposal of pending) {
    await request.post(
      `/plugin/inventree-ai/proposals/${proposal.pk}/reject/`,
      { headers: auth, data: {} }
    );
  }
}

async function returnLines(request: APIRequestContext, order: number) {
  return list(request, '/api/order/ro-line/', { order });
}

/** Bring the demo data back to how these tests expect it. */
async function tidy(request: APIRequestContext) {
  const supplier = await findCompany(request, SUPPLIER);
  const customer = await findCompany(request, CUSTOMER);
  const returned = await findOrder(request, 'ro', 'RMA-0002');
  await removeDrafts(request, 'po', { supplier }, FROM_QUOTE);
  await removeDrafts(request, 'so', { customer }, FROM_MESSAGE);
  for (const source of await list(request, '/api/company/part/', {
    supplier
  })) {
    if (NEW_CODES.includes(source.SKU)) {
      await request.delete(`/api/company/part/${source.pk}/`, { headers });
    }
  }
  await deleteParts(request, NEW_PART);
  for (const line of await returnLines(request, returned)) {
    if (line.outcome !== PENDING) {
      await request.patch(`/api/order/ro-line/${line.pk}/`, {
        data: { outcome: PENDING },
        headers
      });
    }
  }
  await rejectPending(request, 'company', supplier);
  await rejectPending(request, 'company', customer);
  await rejectPending(request, 'returnorder', returned);
}

/** Wait until no toast covers the page (they stay open under the mouse). */
async function quiet(page: Page) {
  await page.mouse.move(5, 5);
  await expect(page.locator('.mantine-Notification-root')).toHaveCount(0, {
    timeout: 15_000
  });
}

/** Open the AI Assistant panel of a record and return one feature's section. */
async function openPanel(page: Page, path: string, feature: string) {
  await page.goto(`/web/${path}/inventree-ai-panel`);
  const section = page.getByTestId(`ai-feature-${feature}`);
  await expect(section).toBeVisible();
  return section;
}

type Section = Awaited<ReturnType<typeof openPanel>>;

/** For a picture: show a text field from its first line. */
async function scrollToTop(field: ReturnType<Page['getByLabel']>) {
  await field.evaluate((element) => {
    element.scrollTop = 0;
  });
}

/** Start a feature and wait for its findings. */
async function run(section: Section, button: string) {
  await section.getByRole('button', { name: button, exact: true }).click();
  await expect(section.getByTestId('ai-advice')).toBeVisible({
    timeout: 60_000
  });
  await expect(
    section.getByRole('button', { name: button, exact: true })
  ).toBeEnabled({ timeout: 60_000 });
}

function finding(section: Section, title: string) {
  return section.getByTestId('ai-finding').filter({ hasText: title }).first();
}

function proposal(section: Section, title: string) {
  return section.getByTestId('ai-proposal').filter({ hasText: title });
}

/** The id of the order a "draft created" note links to. */
async function createdOrder(section: Section, path: string): Promise<number> {
  const created = section.getByTestId('ai-created');
  await expect(created).toBeVisible({ timeout: 30_000 });
  const href = (await created.getByRole('link').getAttribute('href')) ?? '';
  const pk = Number(href.match(new RegExp(`${path}/(\\d+)`))?.[1]);
  expect(pk, href).toBeGreaterThan(0);
  return pk;
}

test.beforeAll(async ({ request }) => {
  await tidy(request);
});

test.afterAll(async ({ request }) => {
  await tidy(request);
  await revokeToken(request);
});

test('quote: new supplier parts first, then a draft order with the quoted prices', async ({
  page,
  request
}) => {
  const supplier = await findCompany(request, SUPPLIER);
  await login(page, ADMIN);
  const section = await openPanel(
    page,
    `purchasing/supplier/${supplier}`,
    'supplier_quote'
  );
  // A supplier sends quotes, not orders.
  await expect(page.getByTestId('ai-feature-customer_order')).toHaveCount(0);
  await expect(page.getByTestId('ai-backend')).toHaveText(/Mock backend/);

  const read = section.getByRole('button', { name: 'Read', exact: true });
  await expect(read).toBeDisabled();
  const field = section.getByLabel('Text for quote to purchase order');
  await expect(field).toHaveAttribute('placeholder', /Paste the quote here/);
  await field.fill(readFileSync(demo('quote-northfield.txt'), 'utf8'));
  await run(section, 'Read');

  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    'Quote NQ-48377 has 4 lines: 2 on the suggested order, 2 that this supplier does not sell you yet.'
  );
  const facts = section.getByTestId('ai-advice-figures');
  await expect(facts).toContainText('NQ-48377');
  await expect(facts).toContainText('2026-12-28');

  // Which record a line means is decided by exact rules, and said.
  const resistor = finding(section, 'R_100R_0402_1%');
  await expect(resistor).toHaveAttribute('data-level', 'low');
  await expect(resistor).toContainText('On the order');
  await expect(resistor.getByTestId('ai-finding-reason')).toHaveText(
    'Found by its order code. It is on the suggested order.'
  );
  await expect(resistor.getByTestId('ai-finding-figures')).toContainText(
    '0.0031 USD'
  );
  const header = finding(section, 'PinHeader_1x02x2.54mm');
  await expect(header).toHaveAttribute('data-level', 'high');
  await expect(header).toContainText('Needs action');
  await expect(header).toContainText('is not set as a supplier of it yet');
  await expect(finding(section, NEW_PART)).toContainText(
    'Nothing in the catalogue matches this line.'
  );

  const order = proposal(section, 'Purchase order from quote NQ-48377');
  const parts = proposal(section, 'New supplier parts from quote NQ-48377');
  await expect(order).toContainText('2 lines of the quote can be ordered');
  await expect(order).toContainText('Unit price 0.0031 USD');
  await expect(parts).toContainText('Supplier part of PinHeader_1x02x2.54mm');
  await expect(parts).toContainText('Approving creates the part too.');
  await quiet(page);
  await scrollToTop(field);
  await section.screenshot({ path: 'e2e/output/quote.png' });

  // The supplier parts come first. The name of the new part can be changed.
  await parts.scrollIntoViewIfNeeded();
  await parts.screenshot({ path: 'e2e/output/quote-parts.png' });
  await parts
    .getByRole('button', { name: 'Approve and add supplier parts' })
    .click();
  await expect(section.getByTestId('ai-note')).toContainText(
    'Read the quote again'
  );
  await expect(parts).toHaveCount(0);
  const sold = await list(request, '/api/company/part/', { supplier });
  expect(sold.filter((source) => NEW_CODES.includes(source.SKU)).length).toBe(
    2
  );

  // The text is still there: read it again, and every line can be ordered.
  await expect(field).toHaveValue(/NQ-48377/);
  await quiet(page);
  await run(section, 'Read');
  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    'Quote NQ-48377 has 4 lines: 4 on the suggested order.'
  );
  await expect(section.getByTestId('ai-proposal')).toHaveCount(1);

  await order
    .getByRole('textbox', { name: /^Suggested r_100r_0402_1%/ })
    .fill('5000');
  await order.scrollIntoViewIfNeeded();
  await quiet(page);
  await order.screenshot({ path: 'e2e/output/quote-order.png' });
  await order
    .getByRole('button', { name: 'Approve and create draft order' })
    .click();

  const pk = await createdOrder(section, 'purchase-order');
  await expect(section.getByTestId('ai-created')).toContainText(
    'Nothing is sent until you place it.'
  );
  // A draft of the approving person, with the quote's number and prices.
  const made = await (
    await request.get(`/api/order/po/${pk}/`, { headers })
  ).json();
  expect(made.status).toBe(10);
  expect(made.supplier).toBe(supplier);
  expect(made.supplier_reference).toBe('NQ-48377');
  expect(made.description).toBe(`${FROM_QUOTE} (NQ-48377)`);
  const lines = await list(request, '/api/order/po-line/', { order: pk });
  expect(lines.length).toBe(4);
  const first = lines.find((line) => Number(line.quantity) === 5000);
  expect(first, 'the edited line').toBeTruthy();
  expect(Number(first.purchase_price)).toBeCloseTo(0.0031, 6);
  expect(first.purchase_price_currency).toBe('USD');
});

test('quote: an attached PDF is read instead of pasted text', async ({
  page,
  request
}) => {
  const supplier = await findCompany(request, SUPPLIER);
  const attached = await list(request, '/api/attachment/', {
    model_type: 'company',
    model_id: supplier
  });
  if (
    !attached.some((file) =>
      String(file.filename ?? file.attachment ?? '').includes(
        'quote-northfield'
      )
    )
  ) {
    const sent = await request.post('/api/attachment/', {
      headers,
      multipart: {
        model_type: 'company',
        model_id: String(supplier),
        attachment: {
          name: 'quote-northfield.pdf',
          mimeType: 'application/pdf',
          buffer: readFileSync(demo('quote-northfield.pdf'))
        }
      }
    });
    expect(sent.ok(), await sent.text()).toBeTruthy();
  }

  await login(page, ADMIN);
  const section = await openPanel(
    page,
    `purchasing/supplier/${supplier}`,
    'supplier_quote'
  );
  const field = section.getByLabel('Text for quote to purchase order');
  await section.getByLabel('Attached PDF to read instead').click();
  await page
    .getByRole('option', { name: /quote-northfield.*\.pdf/ })
    .first()
    .click();
  // One or the other: with a PDF picked, no text is taken.
  await expect(field).toBeDisabled();
  await run(section, 'Read');

  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    'Quote NQ-48213 has 5 lines: 3 on the suggested order, 2 that this supplier does not sell you yet.'
  );
  // Found by the maker's number of a part in the catalogue.
  await expect(finding(section, 'MCP2561')).toContainText(
    'is not set as a supplier of it yet'
  );
  await section
    .getByRole('button', { name: 'How this was worked out' })
    .click();
  await expect(section.getByTestId('ai-advice-basis')).toContainText(
    'A PDF cannot be searched this way'
  );
});

test('customer message: a draft sales order from the lines that match exactly', async ({
  page,
  request
}) => {
  const customer = await findCompany(request, CUSTOMER);
  await login(page, ADMIN);
  const section = await openPanel(
    page,
    `sales/customer/${customer}`,
    'customer_order'
  );
  await expect(page.getByTestId('ai-feature-supplier_quote')).toHaveCount(0);

  const field = section.getByLabel('Text for message to sales order');
  await field.fill(readFileSync(demo('order-email.txt'), 'utf8'));
  await run(section, 'Read');
  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    'The message asks for 4 items: 3 on the suggested order, 1 left out.'
  );
  await expect(section.getByTestId('ai-advice-figures')).toContainText(
    '4500018823'
  );
  const board = finding(section, 'Test Board 2');
  await expect(board.getByTestId('ai-finding-reason')).toHaveText(
    'Found by its internal part number. It is on the suggested order.'
  );
  await expect(board.getByTestId('ai-finding-figures')).toContainText(
    'In stock'
  );
  // A name that is close is not enough to sell something.
  const frame = finding(section, 'standing desk frame');
  await expect(frame).toHaveAttribute('data-level', 'high');
  await expect(frame).toContainText('It was left out.');

  const card = proposal(section, 'Sales order for Customer A');
  await expect(card).toContainText('their reference 4500018823');
  await expect(card).toContainText('It is not issued.');
  await card
    .getByRole('checkbox', { name: /^Include blue round table/ })
    .uncheck();
  await card.getByRole('textbox', { name: /^Suggested red chair/ }).fill('10');
  await quiet(page);
  await scrollToTop(field);
  await section.screenshot({ path: 'e2e/output/customer-order.png' });
  await card
    .getByRole('button', { name: 'Approve and create draft order' })
    .click();

  const pk = await createdOrder(section, 'sales-order');
  await expect(section.getByTestId('ai-created')).toContainText(
    'Nothing is sent until you issue it.'
  );
  const made = await (
    await request.get(`/api/order/so/${pk}/`, { headers })
  ).json();
  expect(made.status).toBe(10);
  expect(made.customer).toBe(customer);
  expect(made.customer_reference).toBe('4500018823');
  expect(made.target_date).toBe('2027-01-15');
  expect(made.description).toBe(FROM_MESSAGE);
  const lines = await list(request, '/api/order/so-line/', { order: pk });
  expect(
    lines.map((line) => Number(line.quantity)).sort((a, b) => a - b)
  ).toEqual([10, 20]);
});

test('order status: what is late and what is short, in the numbers of the order', async ({
  page,
  request
}) => {
  const purchase = await findOrder(request, 'po', 'PO0020');
  const sale = await findOrder(request, 'so', 'SO0008');
  // Viewing an order is enough to have it explained.
  await login(page, READER);

  let section = await openPanel(
    page,
    `purchasing/purchase-order/${purchase}`,
    'order_status_purchaseorder'
  );
  await run(section, 'Explain');
  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    /^Placed \d+ days ago\. \d of 2 lines are received in full\.$/
  );
  await expect(section.getByTestId('ai-advice-figures')).toContainText(
    'Placed'
  );
  const late = finding(section, 'The order');
  await expect(late).toHaveAttribute('data-level', 'high');
  await expect(late.getByTestId('ai-finding-reason')).toHaveText(
    /^The target date \d{4}-\d\d-\d\d passed \d+ days ago\.$/
  );
  await expect(late.getByTestId('ai-finding-note')).toContainText(
    'Ask the supplier for a new delivery date.'
  );
  // The paragraph is built from the same numbers.
  await expect(section.getByTestId('ai-advice-summary')).toContainText(
    /The target date \d{4}-\d\d-\d\d passed \d+ days ago\./
  );
  await expect(section.getByTestId('ai-advice-dropped')).toHaveCount(0);
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/order-status.png' });

  section = await openPanel(
    page,
    `sales/sales-order/${sale}`,
    'order_status_salesorder'
  );
  await run(section, 'Explain');
  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    /lines are shipped in full\.$/
  );
  await expect(
    section.getByTestId('ai-finding').filter({ hasText: 'short by' }).first()
  ).toHaveAttribute('data-level', 'high');
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/order-status-sales.png' });
});

test('returns: outcomes are suggested from the notes and set on approval', async ({
  page,
  request
}) => {
  const returned = await findOrder(request, 'ro', 'RMA-0002');
  await login(page, ADMIN);
  const section = await openPanel(
    page,
    `sales/return-order/${returned}`,
    'return_triage'
  );
  // The same panel also says where the order stands.
  await expect(
    page.getByTestId('ai-feature-order_status_returnorder')
  ).toBeVisible();

  await section.getByRole('button', { name: 'Sort', exact: true }).click();
  const card = proposal(section, 'Outcomes for RMA-0002');
  await expect(card).toBeVisible({ timeout: 60_000 });
  await expect(card).toContainText('Now: Not decided');
  await expect(card).toContainText('Repair');
  await expect(card).toContainText('The notes on the line say "smoke".');
  await expect(card).toContainText('Replace');
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/return-triage.png' });

  // One line is left for a person to decide.
  await card.getByRole('checkbox', { name: /serial 33\)$/ }).uncheck();
  await card.getByRole('button', { name: 'Approve and set outcomes' }).click();
  await expect(
    page.getByText('The suggestion was applied to this record.')
  ).toBeVisible();

  const outcomes = (await returnLines(request, returned))
    .map((line) => line.outcome)
    .sort((a, b) => a - b);
  // 30 is "repair"; the line that was left out stays undecided.
  expect(outcomes).toEqual([PENDING, 30]);
});

test('returns: a reader sees the suggestion but cannot start or approve it', async ({
  page,
  request
}) => {
  const returned = await findOrder(request, 'ro', 'RMA-0002');
  const auth = await pluginHeaders(request);
  const started = await request.post('/plugin/inventree-ai/jobs/', {
    data: { feature: 'return_triage', model_id: returned },
    headers: auth
  });
  expect(started.ok(), await started.text()).toBeTruthy();
  const job = (await started.json()).pk;
  // The suggestion is there once the worker has done the job.
  await expect
    .poll(
      async () =>
        (
          await (
            await request.get(`/plugin/inventree-ai/jobs/${job}/`, {
              headers: auth
            })
          ).json()
        ).status,
      { timeout: 60_000 }
    )
    .toBe('done');

  await login(page, READER);
  const section = await openPanel(
    page,
    `sales/return-order/${returned}`,
    'return_triage'
  );
  await expect(
    section.getByRole('button', { name: 'Sort', exact: true })
  ).toBeDisabled();
  const card = proposal(section, 'Outcomes for RMA-0002');
  await expect(card).toBeVisible({ timeout: 60_000 });
  await expect(card).toContainText(
    'You need permission to edit this record to approve the suggestion.'
  );
  await expect(card.getByRole('button', { name: /Approve/ })).toHaveCount(0);
});
