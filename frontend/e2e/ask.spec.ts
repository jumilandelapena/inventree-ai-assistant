import { expect, type Page, test } from '@playwright/test';

import { ADMIN, login, READER } from './helpers';

/**
 * The "AI Ask" page on the demo dataset, with the mock backend: questions
 * that give a list, and questions that give a chart. Nothing is changed.
 */

/** Wait until no toast covers the page (they stay open under the mouse). */
async function quiet(page: Page) {
  await page.mouse.move(5, 5);
  await expect(page.locator('.mantine-Notification-root')).toHaveCount(0, {
    timeout: 15_000
  });
}

async function openAsk(page: Page) {
  await page.goto('/web/plugin/inventree-ai/ask');
  const ask = page.getByTestId('ai-ask');
  await expect(ask).toBeVisible();
  await expect(ask.getByTestId('ai-backend')).toHaveText(/Mock backend/);
  return ask;
}

async function askFor(page: Page, question: string) {
  const ask = page.getByTestId('ai-ask');
  await ask.getByLabel('Your question').fill(question);
  await ask.getByRole('button', { name: 'Ask', exact: true }).click();
  const result = ask.getByTestId('ai-ask-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(result).toHaveCSS('opacity', '1', { timeout: 60_000 });
  return result;
}

test('a question gives a list, with what ran', async ({ page }) => {
  await login(page, ADMIN);
  // The page is in InvenTree's navigation.
  await page.getByRole('tab', { name: 'AI Ask' }).click();
  await page.waitForURL(/\/web\/plugin\/inventree-ai\/ask/);
  const ask = page.getByTestId('ai-ask');
  await expect(ask).toBeVisible();

  const result = await askFor(page, 'Capacitors with less than 5000 in stock');
  await expect(result.getByTestId('ai-ask-understood')).toContainText(
    'Category is in or under "Electronics/Passives/Capacitors"'
  );
  const rows = result.getByTestId('ai-ask-row');
  await expect(rows.first()).toBeVisible();
  // Lowest stock first, and every line is a capacitor under the limit.
  const stock = await rows.evaluateAll((lines) =>
    lines.map((line) =>
      Number((line.lastElementChild?.textContent ?? '').replace(/,/g, ''))
    )
  );
  expect(stock.length).toBeGreaterThan(1);
  expect(stock.every((value) => value < 5000)).toBeTruthy();
  expect([...stock].sort((a, b) => a - b)).toEqual(stock);
  await expect(rows.first()).toContainText('Electronics/Passives/Capacitors');
  await expect(result.getByTestId('ai-ask-count')).toHaveText(
    `${stock.length} matches.`
  );

  await expect(result.getByTestId('ai-ask-ran')).toContainText(
    'In stock is less than 5000, sorted by In stock (lowest first). At most 50 lines.'
  );
  await quiet(page);
  await ask.screenshot({ path: 'e2e/output/ask-list.png' });

  // The exact form that ran can be looked at.
  await result.getByRole('button', { name: 'Show the form' }).click();
  const form = result.getByTestId('ai-ask-form');
  await expect(form).toContainText('"entity": "part"');
  await expect(form).toContainText('"op": "lt"');

  // A line leads to the record.
  const name = await rows.first().getByRole('link').innerText();
  await rows.first().getByRole('link').click();
  await page.waitForURL(/\/web\/part\/\d+/);
  await expect(page.getByText(name).first()).toBeVisible();
});

test('orders and stock can be asked about', async ({ page }) => {
  await login(page, ADMIN);
  await openAsk(page);

  const orders = await askFor(page, 'Overdue purchase orders');
  await expect(orders.getByTestId('ai-ask-understood')).toContainText(
    'Purchase orders where Overdue'
  );
  const first = orders.getByTestId('ai-ask-row').first();
  await expect(first).toContainText(/PO\d+/);
  await expect(first).toContainText('Yes');
  await first.getByRole('link').click();
  await page.waitForURL(/\/web\/purchasing\/purchase-order\/\d+/);

  await openAsk(page);
  const stock = await askFor(page, 'Damaged stock');
  await expect(stock.getByTestId('ai-ask-row').first()).toContainText(
    'Damaged'
  );
  await stock.getByTestId('ai-ask-row').first().getByRole('link').click();
  await page.waitForURL(/\/web\/stock\/item\/\d+/);
});

test('a question the mock does not understand is not answered', async ({
  page
}) => {
  await login(page, ADMIN);
  await openAsk(page);
  const result = await askFor(page, 'Tell me a joke about resistors please');
  // "resistors" is a category, so this one is answered: a list of resistors.
  await expect(result).toHaveAttribute('data-answerable', 'true');

  const none = await askFor(page, 'What is the weather tomorrow?');
  await expect(none).toHaveAttribute('data-answerable', 'false');
  await expect(none.getByTestId('ai-note')).toContainText(
    'The mock backend understands simple questions'
  );
  await expect(none.getByTestId('ai-ask-table')).toHaveCount(0);
  await expect(none.getByTestId('ai-ask-ran')).toHaveCount(0);
});

test('a report: bars to compare groups', async ({ page }) => {
  await login(page, ADMIN);
  const ask = await openAsk(page);
  await ask.getByTestId('ai-ask-mode').getByText('Report').click();
  await ask
    .getByRole('button', { name: 'How many parts per category' })
    .click();

  const result = ask.getByTestId('ai-ask-result');
  const report = result.getByTestId('ai-report');
  await expect(report).toBeVisible({ timeout: 60_000 });
  await expect(report).toHaveAttribute('data-form', 'bars');
  await expect(report.getByRole('heading')).toHaveText(
    'Number of parts by category'
  );
  const bars = report.getByTestId('ai-chart-bar');
  await expect(bars.first()).toContainText('Mechanical/Fasteners');
  // The table under the chart holds every number, with the total.
  await report
    .getByRole('button', { name: 'Show the numbers as a table' })
    .click();
  const table = report.getByTestId('ai-report-table');
  await expect(table).toBeVisible();
  await expect(table.getByTestId('ai-report-row')).toHaveCount(
    await bars.count()
  );
  await expect(table).toContainText('Total');
  await expect(result.getByTestId('ai-ask-ran')).toContainText(
    'Number of parts, by category.'
  );

  // A bar tells its number and share on hover and on keyboard focus.
  await bars.first().hover();
  await expect(page.getByRole('tooltip')).toContainText(/% of/);
  await report.getByRole('button', { name: 'Hide the table' }).click();
  await expect(table).toBeHidden();
  await quiet(page);
  await ask.screenshot({ path: 'e2e/output/ask-report-bars.png' });
});

test('a report: a line over time, a split of a whole, one number', async ({
  page
}) => {
  await login(page, ADMIN);
  const ask = await openAsk(page);
  await ask.getByTestId('ai-ask-mode').getByText('Report').click();

  let result = await askFor(page, 'Purchase orders per month');
  let report = result.getByTestId('ai-report');
  await expect(report).toHaveAttribute('data-form', 'line');
  const line = report.getByTestId('ai-chart-line');
  await expect(line.locator('svg')).toBeVisible();
  // The arrow keys read a step off the chart.
  await line.locator('svg').focus();
  await expect(report.getByTestId('ai-chart-tip')).toBeVisible();
  await page.keyboard.press('ArrowLeft');
  await expect(report.getByTestId('ai-chart-tip')).toContainText(/\d{4}-\d{2}/);
  await line.locator('svg').blur();
  await expect(report.getByTestId('ai-chart-tip')).toHaveCount(0);
  // Every step is shown, so nothing says that older ones were cut.
  await expect(report.getByTestId('ai-report-cut')).toHaveCount(0);
  await quiet(page);
  await ask.screenshot({ path: 'e2e/output/ask-report-line.png' });

  result = await askFor(page, 'Share of sales orders by status');
  report = result.getByTestId('ai-report');
  await expect(report).toHaveAttribute('data-form', 'share');
  const parts = report.getByTestId('ai-chart-part');
  expect(await parts.count()).toBeGreaterThan(2);
  expect(await parts.count()).toBeLessThanOrEqual(6);
  await expect(report.getByTestId('ai-chart-legend')).toContainText('Complete');
  await parts.first().hover();
  await expect(page.getByRole('tooltip')).toContainText('%');
  await quiet(page);
  await ask.screenshot({ path: 'e2e/output/ask-report-share.png' });

  result = await askFor(page, 'How many parts are out of stock');
  report = result.getByTestId('ai-report');
  await expect(report).toHaveAttribute('data-form', 'stat');
  await expect(report.getByTestId('ai-report-stat')).toHaveText(/^\d+$/);

  result = await askFor(page, 'Stock value by location');
  report = result.getByTestId('ai-report');
  await expect(report.getByTestId('ai-report-caution')).toContainText(
    'currencies'
  );
});

test('a reader can ask too, and the dark theme has its own colours', async ({
  page
}) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await login(page, READER);
  const ask = await openAsk(page);
  await ask.getByTestId('ai-ask-mode').getByText('Report').click();
  const result = await askFor(page, 'Stock per part top 10');
  const report = result.getByTestId('ai-report');
  await expect(report.getByTestId('ai-chart-bar')).toHaveCount(10);
  await quiet(page);
  await ask.screenshot({ path: 'e2e/output/ask-report-dark.png' });
});
