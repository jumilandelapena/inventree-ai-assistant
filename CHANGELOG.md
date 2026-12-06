# Changelog

## 1.0.0

Showcase: no new feature. What is there is easier to try, to watch and to
trust.

- Usage and cost, in the plugin's settings: the figures of one month, and
  the last twelve months to choose from. Calls, cost, input and output
  tokens, the share that was read from the prompt cache, and how many
  calls did not end in an answer.
- The budget of the month as a bar, with a warning from 80 percent and a
  clear line when it is used up.
- Calls or cost per day as a chart, and one line per feature and model,
  most expensive first. A feature that works on several kinds of record
  says which ("Where it stands (sales order)").
- How the calls ended: answered, declined by the model, cut off, or an
  answer that did not fit the form.
- `GET /plugin/inventree-ai/usage/` takes `?month=YYYY-MM`. A month in
  the future, or one that is not a month, is refused.
- A prompt-injection test suite. One list of twelve attacks is planted
  in names, descriptions, notes, pasted documents and what the chat's
  tools return. For every feature the tests check that the text reaches
  the model only as data, that an answer which is not the form is thrown
  away, and that no record changes. Further tests assume the attack
  worked: a model that does everything the planted text says ends with a
  suggestion that waits for a person, and with nothing at all for
  somebody who may only look.
- Found by that suite and fixed: the tag that marks data could be written
  in ways the filter did not catch (a space or a line break inside it,
  cut off before its end). Every spelling is now taken out.
- The chat no longer uses the SDK's message threads, which keep the steps
  of an answer on the side of the API for up to an hour. Every call
  carries its instructions, its tools and the whole exchange.
- `docs/security.md`: who can plant text, the five things in the way,
  what is still left, and the test for each claim.
- `try/`: a Docker stack with InvenTree, its demo dataset and this
  release. One command sets it up, one starts it. See "Try it in five
  commands" in the README.
- No new table and no new setting. After the update run `invoke static`,
  for the new settings screen.

## 0.8.0

Agent: a chat with the assistant, on a page of its own. It is the last of
the 26 planned features.

- AI Chat, a new page in the top bar: ask about parts, stock and orders
  in a conversation. The assistant looks the answer up with tools, and
  under each answer you can open what it looked at.
- Nine tools look things up: find a part, read a part (stock by
  location, what is set aside and on order, suppliers), find a supplier,
  customer, category or location by name, list records, count records,
  where an order stands, the history of a record, what to order, and the
  week. They reuse what the other features are built on. The model writes
  no query and does no sums.
- Two tools prepare a change and write nothing: a change to a part
  (description, keywords, category, default location) and a draft
  purchase order with one supplier. The suggestion appears as a card
  under the answer and is approved or rejected there, like every other
  suggestion. A quantity is turned into whole packs of the supplier.
- Every tool checks the rights of the person who asks. A tool that person
  may not use is not offered to the model, and is refused when it is
  named anyway. Someone who may view parts but not stock gets the part
  and no stock level.
- Conversations are kept so that they can be read again and continued.
  They belong to the person who started them: nobody else can list, open,
  continue or delete them. They are deleted 30 days after the last
  message, and their owner can delete them at once.
- What was said is stored with the conversation and nowhere else. The
  job that answers a message keeps ids, not text, so deleting a
  conversation deletes its text.
- With a new message, the last twelve messages go along as text. What was
  looked up for them does not: the assistant looks again, so an old stock
  level is never repeated as if it were current.
- Limits: eight calls of the model and three suggestions for one answer,
  8,000 characters for the result of a tool, 2,000 characters for a
  message, 30 questions in one conversation. The monthly budget is
  checked before every further call of the model.
- An answer that ran out of steps, was cut off, was declined or hit the
  budget says so and still shows what was looked at. An error of the API
  becomes the answer to that message, and the question is kept.
- On the Claude backend the loop is the tool runner of the `anthropic`
  SDK, inside InvenTree's worker. What a tool returns goes to the model
  marked as data, like every other text from the inventory.
- With no API key the chat works too: a message is read by rules and
  answered by a script that calls the same tools, so the steps, the cards
  and the permission checks are the real ones.
- Three new settings: *Feature: chat*, *Chat: prepare suggestions* (off:
  the assistant only answers) and *Chat: days to keep a conversation*.
- Two new tables, `AIChatSession` and `AIChatMessage` (migration 0004).
  Run `invoke migrate` after the update.

## 0.7.0

Operations: five features for the daily work on orders, builds and
templates.

- Receive from a packing slip, on a purchase order that is placed: paste
  the packing slip or the invoice of a delivery, or pick an attached
  PDF. Every item is shown with the line of the order it belongs to.
  What fits goes into one suggestion to receive, with quantities you can
  change and the batch codes of the slip.
- The model only lists what the document says. The line of the order is
  found by the plugin: order code, manufacturer part number, internal
  part number, exact name. An item that is not on the order, or that
  fits two open lines, is left out and named.
- Approving receives the items through InvenTree's own "receive" action,
  as the person who approved, into the destination of the line, of the
  order or of the part. The order is not completed. It needs the same
  right as receiving by hand.
- The result warns when the document names another order or another
  supplier, and when more came than is still open.
- Checklist, on a build order: the steps InvenTree checks before the
  order can be completed, each one done, to do or blocked, with what is
  in the way.
- History in words, on parts, stock items, orders and build orders: what
  the audit log shows, grouped into status, dates, lines, other fields,
  people and pauses. It is read by the rules of InvenTree's own audit
  API, so nobody is told about a change they may not see.
- This week, the first check on the AI Advisor page: late orders across
  purchasing, sales, builds and returns, what is due in seven days, what
  waits for a decision, and parts below their minimum stock.
- A weekly notification with the headline of the week and a link to the
  page, for the people of one user group. No model is called for it. It
  needs InvenTree's schedule integration, and is off until a group is
  named.
- Draft a template, as a new tab in InvenTree's editor for label and
  report templates: say what it should show and get a draft in the
  editor. Nothing is saved for you. For staff only.
- A drafted template is checked before it is shown: only InvenTree's
  base templates, a fixed list of tags and filters, no method calls, no
  secret-looking names, nothing fetched from the network. A draft that
  fails is refused with the reasons.
- For the checklist, the history and the week, every point is worked out
  by the plugin. The model puts them into words, under the same number
  check as the advice.
- Six new settings: a switch per feature, and the group to notify.
- New sample in `demo/`: a packing slip for purchase order `PO0020` of
  the demo dataset. `demo/seed_orders.py` gives that order a
  destination.
- No database change. Run `invoke static` after upgrading.

## 0.6.0

Orders: four features that read what suppliers and customers send, and
say where an order stands.

- Quote to purchase order, on the page of a supplier: paste the text of
  a quote or pick an attached PDF. Every line is shown with the record
  it was matched to and how. Lines the supplier already sells you go on
  a suggested purchase order with the quoted prices, the quote's number
  as the supplier reference, and the currency.
- A line for something the supplier does not sell you yet is suggested
  as a new supplier part first, for a part that is in the catalogue or
  with a new part. Approve those, read the quote again, and its lines
  are on the order.
- Message to sales order, on the page of a customer: paste the email or
  the order. Lines that name a part you sell go on a suggested sales
  order, with the customer's reference, the date they want it by, and
  the stock you have. What cannot be matched is left out and named.
- The model only reads the document. Which record a line means is
  decided by the plugin with exact rules: order code, manufacturer part
  number, internal part number, exact name. A name that is only close
  never goes on an order.
- For pasted text, every quantity, price and code is looked up in the
  text. A line with one that is not there is marked "Check".
- The result warns when a quote names another company, has run out, or
  is in a currency this InvenTree is not set up for.
- Where it stands, on purchase orders, sales orders and return orders:
  what is done, what is late and what is short. The points are worked
  out by the plugin; the model writes the paragraph, under the same
  number check as the advice.
- Sort the returns, on an open return order: suggests an outcome for
  each returned item from the notes of its line. A line that says
  nothing gets no suggestion, and a line that was decided in the
  meantime is not overwritten.
- Approving creates draft orders, as the person who approved. Nothing is
  placed or issued. Each kind of suggestion needs the right to add that
  kind of record, and is only shown to people who may view it.
- The panel has a new way to give input: pasted text, or instead a PDF
  that is attached to the record.
- Four new settings: a switch per feature.
- New samples in `demo/`: a quote as PDF and as text, and a customer's
  email. `demo/seed_orders.py` adds the made-up supplier they are from.
- No database change. Run `invoke static` after upgrading.

## 0.5.0

Advice: five features that tell you what needs attention.

- What to order, on a new page, AI Advisor: the parts that will run short
  before a delivery can arrive, with stock, use per day, how long it
  lasts, the delivery time and how much to order.
- One suggested purchase order per supplier. Quantities can be changed and
  lines left out. Approving creates a draft order in InvenTree, as the
  person who approved. It is not placed.
- Build orders at risk, on the same page and on the panel of every build
  order: which open build orders cannot get their parts, and the lines
  that hold each one up.
- Stock that does not add up: counts far off the books, counts that keep
  coming up short, one removal many times the usual size, use that jumped
  or stopped. Read from InvenTree's stock history.
- BOM check on assemblies: inactive components, zero quantities,
  reference designators that do not match the quantity, templates without
  variants, bought components with no supplier, lines listed twice.
- Storage location: suggests the default location of a part from where
  it and its category are kept today.
- The plugin works every number out, and the page shows how. The model
  only writes a sentence per finding and a summary. A sentence that
  states a number which is not in the data is thrown away, and the page
  says so.
- What a person may not view is not counted, and the result names what
  was left out. A suggested purchase order needs the right to view
  purchase orders to be seen and the right to add them to be approved.
- A check sends its findings to the model, at most 40, never the
  inventory. With nothing to report, no call is made.
- Nine new settings: a switch per feature, and the days the reorder
  advice works with (use, default delivery time, reserve, cover).
- `demo/seed_history.py` gives the InvenTree demo dataset some recent
  stock history, so the page has something to say.
- No database change. Run `invoke static` after upgrading.

## 0.4.0

Questions and reports in plain words, on a new page: AI Ask.

- Questions: ask about parts, stock items, purchase orders, sales orders
  and build orders, and get a list whose lines link to the records.
- Reports: ask how many, how much or for a breakdown, and get a chart with
  its numbers. Bars compare groups, a line shows a number over time, one
  bar split into parts shows the shares of a whole, and a single figure
  is shown as a figure.
- The model never writes a query. It fills in a form, the plugin checks the
  form against a fixed list of fields and builds the query with Django's
  ORM. A form that does not check out is refused, never run in part.
- Every answer shows what ran, in a sentence and as the exact form.
- Each kind of record needs InvenTree's view permission. Asking changes
  nothing.
- Only the question, the date and names of categories, locations,
  suppliers and customers are sent to the model. The answer is not.
- Charts are drawn by the plugin, with colours checked for colour-blind
  readers on the light and the dark theme, keyboard reading and a table
  of the numbers.
- The mock backend understands common questions, so the page can be tried
  with no API key.
- Two new settings: "Feature: questions" and "Feature: reports". No
  database change. Run `invoke static` after upgrading.

## 0.3.0

Documents and images: three features that read a file.

- Data sheet: reads a PDF attached to a part and proposes its parameters.
  Each value shows the page it was found on and the words that state it. A
  data sheet about another part is recognised and not used.
- Find a part by photo: on the AI Search page. Reads the label in a photo and
  looks the part up by the numbers on it (name, internal part number,
  manufacturer part number, supplier order number) and by what it describes.
  For a part you do not have yet, InvenTree's new-part form opens filled in.
- BOM import: on assemblies. Finds the title line and the columns of a CSV,
  TSV or Excel parts list. Approving opens InvenTree's own import screen with
  the columns matched. The plugin writes no BOM line itself.
- Files are checked before they are stored or sent: type by content, size,
  page count, no password-protected PDFs. Too large means refused, never cut.
- Photos are scaled down, stripped of metadata and deleted once read. Other
  uploads are deleted when the suggestion is approved or rejected, or after
  seven days.
- The mock backend knows the sample files in `demo/`, so the three features
  can be tried with no API key.
- The gateway can send PDFs and images to Claude.
- Database: one new table for uploads (migration 0003). Run `invoke migrate`
  and `invoke static` after upgrading.

## 0.2.0

Parts and catalogue: five new features and the text index behind them.

- Category: suggests the category a part belongs in, with the reason.
- Parameters: fills in empty parameters from the name and description, and
  questions values copied from the category default. Each value shows where
  it came from. Rows can be left out before approving.
- Duplicates: finds parts that are the same item entered twice and proposes
  to link them as related parts.
- Alternatives: grades parts of the same category as drop-in, close or
  needs-a-check replacements, with stock on hand.
- AI Search: a page in the top bar to search parts in plain words. Open to
  everyone who may view parts.
- A local text index (pure Python, no extra service) picks the candidates
  that the model then judges. It updates itself when parts change.
- Proposals are now shown row by row. A parameter changed by someone else
  after the suggestion is never overwritten.
- New switch per feature in the plugin settings.
- Database: one new table and one new column (migration 0002). Run
  `invoke migrate` and `invoke static` after upgrading.

## 0.1.0

First release: the foundation and the first feature.

- Part description and keywords: suggest, edit, approve or reject on the part page.
- Background jobs with polling, so model calls never block the page.
- Proposals: nothing is written until a person approves; the change is saved
  as that person and shows up in InvenTree's audit log.
- Claude gateway with structured output, server-side refusal fallback, token
  usage and cost logging.
- Mock backend used when no API key is set, in tests and in CI.
- Master switch, per-feature switch and monthly budget.
- Dashboard item, and status and usage on the plugin's admin page.
- Tests: unit tests without Django, API tests inside InvenTree, browser tests.
