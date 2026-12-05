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
  list,
  login,
  quiet,
  READER,
  type User
} from './helpers';

/**
 * The "AI Chat" page on the demo dataset, with the mock backend: questions
 * that are answered with tools, and changes that are prepared as a card and
 * decided in the conversation.
 */

const headers = basicAuth(ADMIN);
const CHAT = '/plugin/inventree-ai/chat/';

/** The description the plugin gives a purchase order approved in the chat. */
const ORDER_DESCRIPTION = 'Asked for in the chat with the AI assistant';

const STOCK = 'How many M3x25 SHS-ALL do we have?';
const STATUS = 'Where does PO0020 stand?';
const ORDER = 'Order 200 of M3x25 SHS-ALL';
const DESCRIBE =
  'Change the description of Red Chair to: A red chair with four legs.';
/** What a conversation of these tests is called: its first message. */
const TITLES = [STOCK, STATUS, ORDER, DESCRIBE];

/**
 * The plugin's own endpoints take a token, not a name and a password.
 * InvenTree shows a token only when it is new, so every run asks for one
 * under a new name, for each person, and gives it back at the end.
 */
const TOKEN_NAME = `ai-chat-tests-${Date.now()}`;
const tokens = new Map<string, Record<string, string>>();

async function pluginHeaders(request: APIRequestContext, user: User) {
  let found = tokens.get(user.username);
  if (!found) {
    const response = await request.get('/api/user/token/', {
      params: { name: TOKEN_NAME },
      headers: basicAuth(user)
    });
    expect(response.ok(), await response.text()).toBeTruthy();
    const { token } = await response.json();
    found = { Authorization: `Token ${token}` };
    tokens.set(user.username, found);
  }
  return found;
}

async function revokeTokens(request: APIRequestContext) {
  for (const user of [ADMIN, READER]) {
    const auth = basicAuth(user);
    const response = await request.get('/api/user/tokens/', { headers: auth });
    if (!response.ok()) {
      continue;
    }
    const data = await response.json();
    const found: any[] = Array.isArray(data) ? data : data.results;
    for (const token of found) {
      if (token.name === TOKEN_NAME) {
        await request.delete(`/api/user/tokens/${token.id}/`, {
          headers: auth
        });
      }
    }
  }
  tokens.clear();
}

/** Delete the conversations an earlier run of these tests left behind. */
async function removeChats(request: APIRequestContext, user: User) {
  const auth = await pluginHeaders(request, user);
  const response = await request.get(CHAT, { headers: auth });
  expect(response.ok(), await response.text()).toBeTruthy();
  for (const session of await response.json()) {
    if (TITLES.includes(session.title)) {
      await request.delete(`${CHAT}${session.pk}/`, { headers: auth });
    }
  }
}

/** Remove the draft purchase orders an earlier run of these tests created. */
async function removeDraftOrders(request: APIRequestContext) {
  const orders = await list(request, '/api/order/po/', { outstanding: true });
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

async function tidy(request: APIRequestContext) {
  await removeChats(request, ADMIN);
  await removeChats(request, READER);
  await removeDraftOrders(request);
}

test.beforeAll(async ({ request }) => {
  await tidy(request);
});

test.afterAll(async ({ request }) => {
  await tidy(request);
  await revokeTokens(request);
});

async function openChat(page: Page) {
  await page.goto('/web/plugin/inventree-ai/chat');
  const chat = page.getByTestId('ai-chat');
  await expect(chat).toBeVisible();
  await expect(chat.getByTestId('ai-backend')).toHaveText(/Mock backend/);
  return chat;
}

/** Send a message and return the answer to it. */
async function say(page: Page, message: string) {
  const chat = page.getByTestId('ai-chat');
  const answers = chat.locator(
    '[data-testid="ai-chat-message"][data-role="assistant"]'
  );
  const before = await answers.count();
  await chat.getByLabel('Your message').fill(message);
  await chat.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(answers).toHaveCount(before + 1, { timeout: 60_000 });
  await expect(chat.getByTestId('ai-chat-thinking')).toHaveCount(0);
  return answers.nth(before);
}

test('a question is answered with what was looked up, and the conversation is kept', async ({
  page,
  request
}) => {
  await login(page, ADMIN);
  // The page is in InvenTree's navigation.
  await page.getByRole('tab', { name: 'AI Chat' }).click();
  await page.waitForURL(/\/web\/plugin\/inventree-ai\/chat/);
  const chat = page.getByTestId('ai-chat');
  await expect(chat).toBeVisible();
  await expect(chat.getByTestId('ai-chat-empty')).toBeVisible();

  const part = await getPart(request, await findPart(request, 'M3x25 SHS-ALL'));
  const stock = await say(page, STOCK);
  // The number is the one InvenTree has, not one the assistant made up.
  await expect(stock).toContainText(
    `M3x25 SHS-ALL has ${Number(part.in_stock)} in stock`
  );
  await expect(stock.getByTestId('ai-proposal')).toHaveCount(0);

  // What was looked up is folded away, and can be opened.
  const steps = stock.getByTestId('ai-chat-steps');
  await expect(steps.getByTestId('ai-chat-step').first()).toBeHidden();
  await steps
    .getByRole('button', { name: 'Show what I looked at (2)' })
    .click();
  await expect(steps.getByTestId('ai-chat-step')).toHaveCount(2);
  await expect(steps.getByTestId('ai-chat-step').first()).toContainText(
    'Looked for parts like "M3x25 SHS-ALL"'
  );
  await expect(steps.getByTestId('ai-chat-step').nth(1)).toContainText(
    `Read part ${part.pk}`
  );

  // The conversation goes on, and is listed under its first message.
  const order = await say(page, STATUS);
  await expect(order).toContainText('PO0020: Placed');
  await expect(order).toContainText('lines are received in full');
  const sessions = chat.getByTestId('ai-chat-session');
  await expect(sessions.filter({ hasText: STOCK })).toHaveCount(1);
  await expect(sessions.filter({ hasText: STOCK })).toHaveAttribute(
    'data-active',
    'true'
  );
  await page.mouse.move(5, 5);
  await chat.screenshot({ path: 'e2e/output/chat.png' });

  // It is still there after the page is loaded again.
  await openChat(page);
  await expect(chat.getByTestId('ai-chat-empty')).toBeVisible();
  await chat
    .getByTestId('ai-chat-session')
    .filter({ hasText: STOCK })
    .getByRole('button', { name: STOCK, exact: true })
    .click();
  const messages = chat.getByTestId('ai-chat-message');
  await expect(messages).toHaveCount(4);
  await expect(messages.nth(0)).toHaveText(STOCK);
  await expect(messages.nth(3)).toContainText('PO0020: Placed');

  // "New conversation" starts an empty one and keeps the old one in the list.
  await chat.getByTestId('ai-chat-new').click();
  await expect(messages).toHaveCount(0);
  await expect(chat.getByTestId('ai-chat-empty')).toBeVisible();

  // Deleting asks first.
  const listed = chat.getByTestId('ai-chat-list');
  await listed
    .getByRole('button', { name: `Delete the conversation "${STOCK}"` })
    .click();
  await listed.getByRole('button', { name: 'Keep' }).click();
  await expect(sessions.filter({ hasText: STOCK })).toHaveCount(1);
  await listed
    .getByRole('button', { name: `Delete the conversation "${STOCK}"` })
    .click();
  await listed.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(sessions.filter({ hasText: STOCK })).toHaveCount(0);
});

test('an order asked for in the chat is a card, and approving it creates a draft', async ({
  page,
  request
}) => {
  await login(page, ADMIN);
  const chat = await openChat(page);

  const answer = await say(page, ORDER);
  await expect(answer).toContainText('I prepared a draft purchase order for');
  await expect(answer).toContainText('Nothing is ordered until you approve it');
  const card = answer.getByTestId('ai-proposal');
  await expect(card).toHaveCount(1);
  await expect(card).toContainText('Purchase order for');
  await expect(card).toContainText('M3x25 SHS-ALL');
  await expect(card.getByLabel(/^Suggested /)).toHaveValue('200');
  // Nothing exists until it is approved.
  expect(
    (await list(request, '/api/order/po/', { outstanding: true })).filter(
      (order) => order.description === ORDER_DESCRIPTION
    )
  ).toHaveLength(0);
  await page.mouse.move(5, 5);
  await chat.screenshot({ path: 'e2e/output/chat-order.png' });

  await card
    .getByRole('button', { name: 'Approve and create draft order' })
    .click();
  const decided = answer.getByTestId('ai-chat-decided');
  await expect(decided).toHaveAttribute('data-status', 'approved', {
    timeout: 30_000
  });
  await expect(decided).toContainText(
    'was created by admin. It is not placed.'
  );
  await expect(answer.getByTestId('ai-proposal')).toHaveCount(0);

  const made = (
    await list(request, '/api/order/po/', { outstanding: true })
  ).filter((order) => order.description === ORDER_DESCRIPTION);
  expect(made).toHaveLength(1);
  // A draft: it is not placed with the supplier.
  expect(made[0].status_text ?? made[0].status).toMatch(/Pending|10/);
  await expect(decided.getByRole('link')).toHaveText(made[0].reference);
  const lines = await list(request, '/api/order/po-line/', {
    order: made[0].pk
  });
  expect(lines).toHaveLength(1);
  expect(Number(lines[0].quantity)).toBe(200);

  // The card stays decided when the conversation is opened again.
  await quiet(page);
  await openChat(page);
  await chat
    .getByTestId('ai-chat-session')
    .filter({ hasText: ORDER })
    .getByRole('button', { name: ORDER, exact: true })
    .click();
  await expect(chat.getByTestId('ai-chat-decided')).toHaveAttribute(
    'data-status',
    'approved'
  );
  await expect(chat.getByTestId('ai-proposal')).toHaveCount(0);
});

test('a change to a part is a card, and rejecting it leaves the part alone', async ({
  page,
  request
}) => {
  const partId = await findPart(request, 'Red Chair');
  const before = (await getPart(request, partId)).description;

  await login(page, ADMIN);
  await openChat(page);
  const answer = await say(page, DESCRIBE);
  await expect(answer).toContainText(
    'I prepared a new description for Red Chair'
  );
  const card = answer.getByTestId('ai-proposal');
  await expect(card).toContainText('Change Red Chair');
  await expect(card).toContainText(`Now: ${before}`);
  await expect(card.getByLabel('Suggested description')).toHaveValue(
    'A red chair with four legs.'
  );
  // Preparing the card changed nothing.
  expect((await getPart(request, partId)).description).toBe(before);

  await card.getByRole('button', { name: 'Reject' }).click();
  const decided = answer.getByTestId('ai-chat-decided');
  await expect(decided).toHaveAttribute('data-status', 'rejected');
  await expect(decided).toContainText('Nothing was changed.');
  expect((await getPart(request, partId)).description).toBe(before);
});

test('a reader gets answers but no cards, and nobody reads the conversation of another', async ({
  page,
  request
}) => {
  await login(page, READER);
  const chat = await openChat(page);

  const stock = await say(page, STOCK);
  await expect(stock).toContainText('M3x25 SHS-ALL has');

  // A reader may not add purchase orders: the assistant has no tool for it.
  const order = await say(page, ORDER);
  await expect(order).toContainText(
    'I cannot prepare a purchase order for you'
  );
  await expect(chat.getByTestId('ai-proposal')).toHaveCount(0);
  await expect(order.getByTestId('ai-chat-steps')).toHaveCount(0);

  // The conversation is the reader's own: the administrator does not get it.
  const reader = await pluginHeaders(request, READER);
  const admin = await pluginHeaders(request, ADMIN);
  const own = await request.get(CHAT, { headers: reader });
  expect(own.ok(), await own.text()).toBeTruthy();
  const session = (await own.json()).find(
    (row: { title: string }) => row.title === STOCK
  );
  expect(session).toBeTruthy();
  const foreign = await request.get(`${CHAT}${session.pk}/`, {
    headers: admin
  });
  expect(foreign.status()).toBe(404);
  const listed = await request.get(CHAT, { headers: admin });
  expect(listed.ok()).toBeTruthy();
  expect(
    (await listed.json()).some((row: { pk: number }) => row.pk === session.pk)
  ).toBeFalsy();
  // And cannot write into it.
  const intruder = await request.post('/plugin/inventree-ai/jobs/', {
    headers: admin,
    data: { feature: 'chat', params: { message: 'hello', session: session.pk } }
  });
  expect(intruder.status()).toBe(400);
});
