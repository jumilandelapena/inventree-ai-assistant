import { expect, type Page, test } from '@playwright/test';

import { ADMIN, login, quiet } from './helpers';

/**
 * The usage screen on the plugin's page in the Admin Center.
 *
 * The demo stack runs on the mock, which costs nothing. So the tests that
 * are about money answer the usage request themselves, with example figures
 * (the prices are those of claude-opus-5-5). The first test reads the real
 * figures of the stack.
 */

const USAGE_URL = /\/plugin\/inventree-ai\/usage\//;
const STATUS_URL = /\/plugin\/inventree-ai\/status\//;
const MODEL = 'claude-opus-5-5';
/** Dollars per million tokens: input, output, cache write, cache read. */
const PRICE = { input: 4, output: 20, write: 5, read: 0.2 };

type Row = {
  feature: string;
  title: string;
  calls: number;
  failed: number;
  input_tokens: number;
  cache_write_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
};

const ROWS: Row[] = [
  {
    feature: 'chat',
    title: 'Chat with the assistant',
    calls: 212,
    failed: 2,
    input_tokens: 310_000,
    cache_write_tokens: 96_000,
    cache_read_tokens: 1_480_000,
    output_tokens: 148_000
  },
  {
    feature: 'supplier_quote',
    title: 'Quote to purchase order (company)',
    calls: 64,
    failed: 0,
    input_tokens: 420_000,
    cache_write_tokens: 30_000,
    cache_read_tokens: 250_000,
    output_tokens: 96_000
  },
  {
    feature: 'part_datasheet',
    title: 'Data sheet (part)',
    calls: 38,
    failed: 1,
    input_tokens: 610_000,
    cache_write_tokens: 12_000,
    cache_read_tokens: 90_000,
    output_tokens: 41_000
  },
  {
    feature: 'stock_question',
    title: 'Ask a question',
    calls: 180,
    failed: 0,
    input_tokens: 150_000,
    cache_write_tokens: 20_000,
    cache_read_tokens: 820_000,
    output_tokens: 52_000
  },
  {
    feature: 'reorder_advice',
    title: 'What to order',
    calls: 31,
    failed: 0,
    input_tokens: 95_000,
    cache_write_tokens: 8_000,
    cache_read_tokens: 60_000,
    output_tokens: 44_000
  },
  {
    feature: 'part_description',
    title: 'Description and keywords (part)',
    calls: 140,
    failed: 0,
    input_tokens: 61_000,
    cache_write_tokens: 9_000,
    cache_read_tokens: 300_000,
    output_tokens: 21_000
  }
];

function cost(row: Row): number {
  return (
    (row.input_tokens * PRICE.input +
      row.output_tokens * PRICE.output +
      row.cache_write_tokens * PRICE.write +
      row.cache_read_tokens * PRICE.read) /
    1_000_000
  );
}

function sum(pick: (row: Row) => number, scale = 1): number {
  return ROWS.reduce((total, row) => total + pick(row) * scale, 0);
}

/** How busy each day of the week is, Monday first. */
const WEEK = [1, 1.2, 1.1, 1.3, 0.9, 0.15, 0.1];

/** A month of example figures. ``scale`` makes an earlier, quieter month. */
function example(
  key: string,
  days: number,
  options: { current: boolean; cap: number; spent?: number; scale?: number }
) {
  const scale = options.scale ?? 1;
  const calls = Math.round(sum((row) => row.calls, scale));
  const spent = sum(cost, scale);
  const [year, month] = key.split('-').map(Number);
  const weights = Array.from({ length: days }, (_, index) => {
    const weekday =
      (new Date(Date.UTC(year, month - 1, index + 1)).getUTCDay() + 6) % 7;
    return WEEK[weekday];
  });
  const whole = weights.reduce((total, weight) => total + weight, 0);
  const input = sum(
    (row) => row.input_tokens + row.cache_write_tokens + row.cache_read_tokens,
    scale
  );
  const read = sum((row) => row.cache_read_tokens, scale);
  const budgetSpent = options.spent ?? spent;
  return {
    month: `${key}-01`,
    month_key: key,
    is_current: options.current,
    months: ['2026-12', '2026-11', '2026-10'],
    totals: {
      calls,
      failed: 3,
      unpriced: 0,
      input_tokens: Math.round(sum((row) => row.input_tokens, scale)),
      output_tokens: Math.round(sum((row) => row.output_tokens, scale)),
      cache_write_tokens: Math.round(
        sum((row) => row.cache_write_tokens, scale)
      ),
      cache_read_tokens: Math.round(read),
      cached_share: Number((read / input).toFixed(4)),
      cost_usd: spent.toFixed(6)
    },
    by_feature: ROWS.map((row) => ({
      ...row,
      backend: 'anthropic',
      llm_model: MODEL,
      calls: Math.round(row.calls * scale),
      cost_usd: (cost(row) * scale).toFixed(6)
    })).sort((a, b) => Number(b.cost_usd) - Number(a.cost_usd)),
    by_day: weights.map((weight, index) => ({
      day: `${key}-${String(index + 1).padStart(2, '0')}`,
      calls: Math.round((calls * weight) / whole),
      cost_usd: ((spent * weight) / whole).toFixed(6)
    })),
    outcomes: [
      { outcome: 'ok', label: 'Answered', calls: calls - 3 },
      { outcome: 'truncated', label: 'Cut off before the end', calls: 2 },
      { outcome: 'refused', label: 'Declined by the model', calls: 1 }
    ],
    budget: {
      cap_usd: options.cap.toFixed(2),
      spent_usd: budgetSpent.toFixed(6),
      reached: options.cap > 0 && budgetSpent >= options.cap
    }
  };
}

/**
 * Answer the usage request with example figures, and note the months asked
 * for. The status says Claude is the backend, as it would with such figures.
 */
async function withExample(page: Page, cap: number, spent?: number) {
  const asked: (string | null)[] = [];
  await page.route(STATUS_URL, async (route) => {
    const response = await route.fetch();
    const status = await response.json();
    await route.fulfill({
      response,
      json: { ...status, backend: 'anthropic', model: MODEL }
    });
  });
  await page.route(USAGE_URL, async (route) => {
    const month = new URL(route.request().url()).searchParams.get('month');
    asked.push(month);
    const body =
      month === '2026-11'
        ? example('2026-11', 30, { current: false, cap, spent, scale: 0.7 })
        : example('2026-12', 18, { current: true, cap, spent });
    await route.fulfill({ json: body });
  });
  return asked;
}

/** Open the plugin's page in the Admin Center and its own block on it. */
async function openUsage(page: Page) {
  await login(page, ADMIN);
  await page.goto('/web/settings/admin/plugin/inventree-ai/');
  const block = page.getByRole('button', { name: 'Plugin Configuration' });
  await expect(block).toBeVisible({ timeout: 30_000 });
  if ((await block.getAttribute('aria-expanded')) !== 'true') {
    await block.click();
  }
  const usage = page.getByTestId('ai-usage');
  await expect(usage).toBeVisible({ timeout: 30_000 });
  return usage;
}

test('the usage of the month, as the stack has it', async ({ page }) => {
  const usage = await openUsage(page);

  await expect(usage.getByTestId('ai-usage-title')).toContainText('Usage in ');
  await expect(usage.getByTestId('ai-usage-calls')).toBeVisible();
  await expect(usage.getByTestId('ai-usage-cost')).toContainText('$');

  // Features are named as on their pages and panels, never by their key.
  const table = usage.getByTestId('ai-usage-table');
  await expect(table).toBeVisible();
  await expect(table).not.toContainText('part_description');
  await expect(table).not.toContainText('stock_question');
});

test.describe('with example figures', () => {
  // Tall enough for the whole block, so that one picture holds all of it.
  test.use({ viewport: { width: 1440, height: 1500 } });

  test('cost, the cache, the budget and an earlier month', async ({ page }) => {
    const asked = await withExample(page, 20);
    const usage = await openUsage(page);
    const now = example('2026-12', 18, { current: true, cap: 20 });
    const spent = Number(now.totals.cost_usd);

    await expect(usage.getByTestId('ai-usage-title')).toHaveText(
      'Usage in December 2026'
    );
    await expect(usage.getByTestId('ai-usage-calls')).toContainText('665');
    await expect(usage.getByTestId('ai-usage-calls')).toContainText(
      '3 did not end in an answer'
    );
    await expect(usage.getByTestId('ai-usage-cost')).toContainText(
      `$${spent.toFixed(2)}`
    );
    await expect(usage.getByTestId('ai-usage-input')).toContainText(
      'read from the prompt cache'
    );

    // Four fifths of the budget are gone: the meter says so in words too.
    const budget = usage.getByTestId('ai-budget');
    await expect(budget).toContainText(`$${spent.toFixed(2)} of $20.00`);
    await expect(budget.getByRole('progressbar')).toBeVisible();
    await expect(usage.getByTestId('ai-budget-nearly')).toBeVisible();
    await expect(usage.getByTestId('ai-budget-reached')).toHaveCount(0);

    // What costs most is on top, and calls without an answer have a column.
    const table = usage.getByTestId('ai-usage-table');
    await expect(table.getByRole('row').nth(1)).toContainText(
      'Chat with the assistant'
    );
    await expect(
      table.getByRole('columnheader', { name: 'No answer' })
    ).toBeVisible();
    await expect(usage.getByTestId('ai-usage-outcomes')).toContainText(
      'Declined by the model 1'
    );

    // The chart shows calls, or what they cost.
    const days = usage.getByTestId('ai-usage-days');
    await expect(days).toContainText('Calls per day');
    await days.getByText('Cost', { exact: true }).click();
    await expect(days).toContainText('Cost per day');
    await expect(days.getByTestId('ai-chart-line')).toBeVisible();

    await quiet(page);
    await page.getByTestId('ai-settings').scrollIntoViewIfNeeded();
    await page
      .getByTestId('ai-settings')
      .screenshot({ path: 'e2e/output/usage.png' });

    // An earlier month. The budget stays that of the current month.
    await usage.getByTestId('ai-usage-month').selectOption('2026-11');
    await expect(usage.getByTestId('ai-usage-title')).toHaveText(
      'Usage in November 2026'
    );
    expect(asked).toContain('2026-11');
    await expect(usage.getByTestId('ai-budget')).toContainText('of $20.00');
  });

  test('the budget is used up', async ({ page }) => {
    await withExample(page, 15);
    const usage = await openUsage(page);

    await expect(usage.getByTestId('ai-budget-reached')).toContainText(
      'Monthly budget reached'
    );
    await expect(usage.getByTestId('ai-budget')).toContainText('of $15.00');
    await expect(usage.getByTestId('ai-budget-nearly')).toHaveCount(0);
  });

  test('no budget is set', async ({ page }) => {
    await withExample(page, 0);
    const usage = await openUsage(page);

    await expect(usage.getByTestId('ai-budget-none')).toBeVisible();
    await expect(usage.getByTestId('ai-budget')).toHaveCount(0);
  });
});
