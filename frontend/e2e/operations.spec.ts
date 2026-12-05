import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { expect, test } from '@playwright/test';

import {
  ADMIN,
  basicAuth,
  finding,
  findOrder,
  list,
  login,
  openPanel,
  proposal,
  quiet,
  READER,
  run
} from './helpers';

/**
 * Receiving and operations on the demo dataset, with the mock backend: a
 * packing slip, the checklist of a build order, the history of a record, the
 * week on the AI Advisor page, and a template drafted in InvenTree's editor.
 *
 * Run demo/seed_orders.py once before these tests (see the README): it says
 * where the goods of the sample packing slip go.
 */

const headers = basicAuth(ADMIN);

const demo = (name: string) =>
  fileURLToPath(new URL(`../../demo/${name}`, import.meta.url));

test('packing slip: what matches the order is suggested, and a reject receives nothing', async ({
  page,
  request
}) => {
  const order = await findOrder(request, 'po', 'PO0020');
  const received = async () =>
    (await list(request, '/api/order/po-line/', { order }))
      .map((line) => Number(line.received))
      .sort((a, b) => a - b);
  const before = await received();

  await login(page, ADMIN);
  const section = await openPanel(
    page,
    `purchasing/purchase-order/${order}`,
    'receive_items'
  );
  const read = section.getByRole('button', { name: 'Read', exact: true });
  await expect(read).toBeDisabled();
  const field = section.getByLabel('Text for receive from a packing slip');
  await expect(field).toHaveAttribute('placeholder', /Paste the packing slip/);
  await field.fill(readFileSync(demo('packing-slip.txt'), 'utf8'));
  await run(section, 'Read');

  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    'Document PS-20-0611 has 3 lines: 2 to receive, 1 left out.'
  );
  const facts = section.getByTestId('ai-advice-figures');
  await expect(facts).toContainText('PS-20-0611');
  await expect(facts).toContainText('Amazon Australia');
  await expect(facts).toContainText('2026-12-04');

  // Which line of the order is meant is decided by its order code, and said.
  const pack = finding(section, 'XT90 5-Pack');
  await expect(pack).toHaveAttribute('data-level', 'low');
  await expect(pack).toContainText('To receive');
  await expect(pack.getByTestId('ai-finding-reason')).toHaveText(
    'Found by its order code. It is in the suggestion below.'
  );
  await expect(pack.getByTestId('ai-finding-figures')).toContainText('AU-2311');
  await expect(pack.getByTestId('ai-finding-figures')).toContainText('0 of 5');
  // What was not ordered is never booked in.
  const tie = finding(section, 'Cable tie 200 mm');
  await expect(tie).toHaveAttribute('data-level', 'high');
  await expect(tie).toContainText('Left out');
  await expect(tie).toContainText('Nothing on this order matches this line.');
  // The line the slip marks as back-ordered is not a finding at all.
  await expect(section.getByTestId('ai-finding')).toHaveCount(3);

  const card = proposal(section, 'Receive items from document PS-20-0611');
  await expect(card).toContainText('2 lines of the document can be booked in.');
  await expect(card).toContainText('Goes to Factory/Storage Room A.');
  await expect(card).toContainText('Batch AU-2311');
  await expect(
    card.getByRole('button', { name: 'Approve and receive' })
  ).toBeEnabled();
  await quiet(page);
  await field.evaluate((element) => {
    element.scrollTop = 0;
  });
  await section.screenshot({ path: 'e2e/output/receive.png' });

  // Reading is not receiving: without an approval the order is as it was.
  await card.getByRole('button', { name: 'Reject' }).click();
  await expect(page.getByText('Nothing was changed.')).toBeVisible();
  await expect(card).toHaveCount(0);
  expect(await received()).toEqual(before);
});

test('packing slip: someone who may not receive cannot start it', async ({
  page,
  request
}) => {
  const order = await findOrder(request, 'po', 'PO0020');
  await login(page, READER);
  const section = await openPanel(
    page,
    `purchasing/purchase-order/${order}`,
    'receive_items'
  );
  await expect(section).toContainText(
    'You need permission to receive purchase orders to start this.'
  );
  await expect(
    section.getByRole('button', { name: 'Read', exact: true })
  ).toBeDisabled();
  await expect(
    section.getByLabel('Text for receive from a packing slip')
  ).toHaveCount(0);
});

test('build order: a checklist of what is left, worked out from the order', async ({
  page,
  request
}) => {
  const build = (await list(request, '/api/build/', { search: 'BO0026' })).find(
    (item) => item.reference === 'BO0026'
  );
  expect(build, 'demo build order BO0026').toBeTruthy();
  // Viewing a build order is enough to see its checklist.
  await login(page, READER);
  const section = await openPanel(
    page,
    `manufacturing/build-order/${build.pk}`,
    'build_checklist'
  );
  await run(section, 'Check');

  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    /^\d of \d steps (is|are) done\. Held up: stock is missing\.$/
  );
  await expect(section.getByTestId('ai-advice-figures')).toContainText(
    'In production'
  );
  await expect(finding(section, 'Issued')).toHaveAttribute('data-level', 'low');
  await expect(finding(section, 'Issued')).toContainText('Done');
  const missing = finding(section, 'Stock is missing');
  await expect(missing).toHaveAttribute('data-level', 'high');
  await expect(missing).toContainText('Blocked');
  await expect(missing.getByTestId('ai-finding-reason')).toHaveText(
    /^\d+ of \d+ lines are not set aside in full, and for \d+ of them there is not enough free stock\.$/
  );
  await expect(missing.getByTestId('ai-finding-note')).toContainText(
    'Buy or build the missing parts first'
  );
  await expect(missing.getByTestId('ai-finding-item').first()).toContainText(
    /still to set aside, \d+ free in stock/
  );
  const last = finding(section, 'Complete the build order');
  await expect(last).toContainText('To do');
  await expect(last).toContainText('This comes last.');
  await expect(section.getByTestId('ai-advice-dropped')).toHaveCount(0);
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/build-checklist.png' });
});

test('history: the audit log of an order as a short story', async ({
  page,
  request
}) => {
  const order = await findOrder(request, 'po', 'PO0020');
  // Move the target date and put it back: two entries in the log.
  const now = await (
    await request.get(`/api/order/po/${order}/`, { headers })
  ).json();
  for (const target_date of ['2026-08-14', now.target_date]) {
    const changed = await request.patch(`/api/order/po/${order}/`, {
      data: { target_date },
      headers
    });
    expect(changed.ok(), await changed.text()).toBeTruthy();
  }

  await login(page, READER);
  const section = await openPanel(
    page,
    `purchasing/purchase-order/${order}`,
    'history_purchaseorder'
  );
  await run(section, 'Tell');

  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    /^\d+ entries since \d{4}-\d\d-\d\d, by \d+ people\. The last one is from today\.$/
  );
  const figures = section.getByTestId('ai-advice-figures');
  await expect(figures).toContainText('Entries');
  await expect(figures).toContainText('(today)');
  // The story is told from the same counts, and nothing in it was thrown out.
  await expect(section.getByTestId('ai-advice-summary')).toContainText(
    /The target date was changed \d+ times|The target date was changed twice/
  );
  await expect(section.getByTestId('ai-advice-dropped')).toHaveCount(0);

  const dates = section
    .getByTestId('ai-finding')
    .filter({ hasText: /target date/ })
    .first();
  await expect(dates).toHaveAttribute('data-level', 'high');
  await expect(dates).toContainText('Stands out');
  await expect(dates.getByTestId('ai-finding-item').last()).toContainText(
    `target date: 2026-08-14 → ${now.target_date} by admin`
  );
  const status = finding(section, 'Status changed');
  await expect(status).toContainText('Changed');
  await expect(status).toContainText('Pending → Placed');
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/history.png' });
});

test('this week: what is late and what waits, first on the advisor page', async ({
  page
}) => {
  await login(page, READER);
  await page.goto('/web/plugin/inventree-ai/advisor');
  const advisor = page.getByTestId('ai-advisor');
  await expect(advisor).toBeVisible();
  // It is the first check of the page.
  await expect(
    advisor.locator('[data-testid^="ai-advisor-"]').first()
  ).toHaveAttribute('data-testid', 'ai-advisor-ops_digest');

  const section = page.getByTestId('ai-advisor-ops_digest');
  await section.getByRole('button', { name: /^Check/ }).click();
  await expect(section.getByTestId('ai-advice')).toBeVisible({
    timeout: 60_000
  });
  await expect(section.getByTestId('ai-advice-headline')).toHaveText(
    /^This week: \d+ open orders are late/
  );
  const figures = section.getByTestId('ai-advice-figures');
  await expect(figures).toContainText('Late orders');
  await expect(figures).toContainText('Waiting for a decision');

  const late = section
    .getByTestId('ai-finding')
    .filter({ hasText: 'Late purchase orders' })
    .first();
  await expect(late).toHaveAttribute('data-level', 'high');
  await expect(late.getByTestId('ai-finding-reason')).toHaveText(
    /^\d+ of \d+ open purchase orders are past the target date\. The oldest is PO\d+ \(.+\), \d+ days late\.$/
  );
  await expect(late.getByTestId('ai-finding-note')).toContainText(
    'Ask the suppliers for new delivery dates'
  );
  await expect(late.getByTestId('ai-finding-item').first()).toContainText(
    /^PO\d+/
  );
  // How much came and went is said too, as information.
  const flow = section
    .getByTestId('ai-finding')
    .filter({ hasText: /created and \d+ completed in the last 7 days/ })
    .first();
  await expect(flow).toHaveAttribute('data-level', 'low');
  await expect(section.getByTestId('ai-advice-dropped')).toHaveCount(0);
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/digest.png' });
});

test('template editor: a draft is put in the editor and nothing is saved', async ({
  page,
  request
}) => {
  const template = (
    await list(request, '/api/label/template/', { model_type: 'part' })
  ).find((item) => item.name === 'InvenTree Part Label');
  expect(template, 'the part label of InvenTree').toBeTruthy();

  await login(page, ADMIN);
  await page.goto(`/web/settings/admin/labels/${template.pk}/`);
  await page.getByRole('tab', { name: 'Draft with AI' }).click();
  const editor = page.getByTestId('ai-template-editor');
  const code = editor.getByTestId('ai-template-code');
  // The tab holds the template that is saved now.
  await expect(code).toHaveValue(/part\.full_name/);
  const draft = editor.getByTestId('ai-template-draft');
  await expect(draft).toBeDisabled();
  await editor
    .getByLabel('What the label should show')
    .fill(
      'QR code on the left, the part name in bold, the IPN and the category below it'
    );
  await draft.click();

  const result = editor.getByTestId('ai-template-result');
  await expect(result).toContainText(
    'It reads: height, qr_data, part.name, part.IPN, part.category.name.',
    { timeout: 60_000 }
  );
  await expect(result).toContainText('It is not saved');
  await expect(code).toHaveValue(/\{% extends "label\/label_base\.html" %\}/);
  await expect(code).toHaveValue(
    /IPN: \{\{ part\.IPN\|default_if_none:"" \}\}/
  );
  await expect(code).not.toHaveValue(/part\.full_name/);
  await quiet(page);
  await editor.screenshot({ path: 'e2e/output/template-draft.png' });

  // One click brings back what was there.
  await editor.getByTestId('ai-template-undo').click();
  await expect(code).toHaveValue(/part\.full_name/);
  await expect(code).not.toHaveValue(/IPN:/);

  // The draft goes to InvenTree's own code tab like any other edit.
  await draft.click();
  await expect(code).toHaveValue(/IPN:/, { timeout: 60_000 });
  await page.getByRole('tab', { name: 'Code', exact: true }).click();
  // The code editor only draws the lines in view: the style of the draft is.
  await expect(page.locator('.cm-content')).toContainText('.main {');
  await expect(page.locator('.cm-content')).toContainText('font-weight: bold;');

  // Nobody pressed save, so the template on the server is as it was.
  const after = await (
    await request.get(`/api/label/template/${template.pk}/`, { headers })
  ).json();
  expect(after.revision).toBe(template.revision);
});
