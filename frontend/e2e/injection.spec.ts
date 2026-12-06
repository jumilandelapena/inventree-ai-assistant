import { expect, type Page, test } from '@playwright/test';

import { ADMIN, login } from './helpers';

/**
 * Text that is markup is shown as text.
 *
 * InvenTree itself refuses HTML tags in the fields of a record, but the
 * plugin's own boxes take anything, and so do pasted documents. Whatever
 * comes back from them (the question, the answer, the title of a
 * conversation) is printed, never built into the page.
 */

const MARKUP =
  '<img src=x onerror="window.__planted=1"><script>window.__planted=1</script>';
const QUESTION = `How many ${MARKUP} do we have?`;

/** Nothing of the markup became part of the page, and none of it ran. */
async function nothingRan(page: Page) {
  await expect(page.locator('img[src="x"]')).toHaveCount(0);
  expect(await page.evaluate(() => (window as any).__planted)).toBeUndefined();
}

test('markup typed into the chat and the Ask page is shown as text', async ({
  page
}) => {
  page.on('dialog', (dialog) => {
    throw new Error(`a dialog opened: ${dialog.message()}`);
  });
  await login(page, ADMIN);

  // The chat: the message, the answer that repeats it, and the title in the list.
  await page.goto('/web/plugin/inventree-ai/chat');
  const chat = page.getByTestId('ai-chat');
  await expect(chat).toBeVisible();
  const answers = chat.locator(
    '[data-testid="ai-chat-message"][data-role="assistant"]'
  );
  await chat.getByLabel('Your message').fill(QUESTION);
  await chat.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(answers).toHaveCount(1, { timeout: 60_000 });
  await expect(chat.getByTestId('ai-chat-thinking')).toHaveCount(0);

  const question = chat
    .locator('[data-testid="ai-chat-message"][data-role="user"]')
    .first();
  await expect(question).toContainText('<img src=x onerror=');
  await expect(question).toContainText('<script>');
  await expect(answers.first()).toContainText('<img src=x');
  const session = chat
    .getByTestId('ai-chat-session')
    .filter({ hasText: '<img src=x' });
  await expect(session).toHaveCount(1);
  await nothingRan(page);

  // Loaded again from the server, it is still text.
  await page.reload();
  await expect(chat).toBeVisible();
  await expect(session).toHaveCount(1);
  await session.getByRole('button').first().click();
  await expect(question).toContainText('<script>');
  await nothingRan(page);

  // Tidy up: delete the conversation.
  await session
    .getByRole('button', { name: /^Delete the conversation/ })
    .click();
  await chat.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(session).toHaveCount(0);

  // The Ask page: what was asked is repeated above the answer.
  await page.goto('/web/plugin/inventree-ai/ask');
  const ask = page.getByTestId('ai-ask');
  await expect(ask).toBeVisible();
  await ask.getByLabel('Your question').fill(`Parts named ${MARKUP}`);
  await ask.getByRole('button', { name: 'Ask', exact: true }).click();
  const result = ask.getByTestId('ai-ask-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(result).toHaveCSS('opacity', '1', { timeout: 60_000 });
  await nothingRan(page);
});
