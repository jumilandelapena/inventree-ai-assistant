# InvenTree AI Assistant

[![CI](https://github.com/jumilandelapena/inventree-ai-assistant/actions/workflows/ci.yaml/badge.svg)](https://github.com/jumilandelapena/inventree-ai-assistant/actions/workflows/ci.yaml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An AI assistant for [InvenTree](https://inventree.org), the open-source
inventory management system. It is a normal InvenTree plugin: install it with
pip, switch it on, and an **AI Assistant** panel appears in the InvenTree
interface. It is built on the [Claude API](https://platform.claude.com/docs).

The assistant **suggests, a person approves**. It never changes a record on
its own.

**[Watch the demo video](https://youtu.be/UzOMGbu8o4U)** (3 minutes, nine
features, recorded on the built-in mock backend):

<a href="https://youtu.be/UzOMGbu8o4U"><img src="docs/img/demo-video.jpg" width="560" alt="Demo video on YouTube: 26 AI features added to InvenTree"></a>

![The AI Assistant panel on a part page](docs/img/part-panel.png)

## Try it in five commands

You need [Docker](https://docs.docker.com/get-docker/) and nothing else: no
InvenTree, no API key. This starts InvenTree with its demo dataset and the
plugin switched on, on your own machine.

```bash
git clone https://github.com/jumilandelapena/inventree-ai-assistant
cd inventree-ai-assistant/try
docker compose run --rm setup     # once, about ten minutes
docker compose up -d
docker compose down -v            # when you are done: stops it and removes everything
```

After the fourth command, open <http://localhost:8080> and sign in as
`admin` with the password `inventree`. Open any part: the **AI Assistant**
panel is in the list on the left. **AI Search**, **AI Ask**, **AI Advisor**
and **AI Chat** are in the top bar.

- Answers come from the built-in mock: free, offline, the same every time.
  For real answers, put `ANTHROPIC_API_KEY=...` in a file named `.env` in
  the `try` folder before the fourth command.
- Port 8080 taken? Put `TRY_PORT=8090` in that same file.
- The sample files for the features that read a document are in
  [`demo/`](demo/README.md), with what to do with each.
- It is a stack to look around in, not one to keep data in. For your own
  InvenTree, see [Install](#install).

## What it does today

Version 1.0.0 has twenty-six features. Eleven are about parts, and three
of those read a file: a PDF, a photo or a spreadsheet. Two answer questions
about the whole inventory in plain words. Three look at the whole inventory
and give advice: what to order, which build orders are held up, and where
the stock does not add up. Four are about orders: they read a supplier's
quote or a customer's message, say where an order stands, and sort what
came back. Five help with the daily work: they book a delivery in from its
packing slip, show what a build order still needs, tell the history of a
record, sum up the week, and draft a label or report template. And one is a
chat: an assistant that looks things up for you and prepares changes for
you to approve.

On the **AI Assistant** panel of a part:

- **Description and keywords.** Proposes a clearer description and search
  keywords from what InvenTree knows about the part (name, category,
  parameters, supplier and manufacturer part numbers). You can edit the text
  before you approve it.
- **Category.** Says which category the part belongs in, and why. Handy for
  parts that were filed in the wrong place or imported in bulk.
- **Parameters.** Fills in empty parameters from the part's name and
  description, such as `33kohm` and `0603` from `R_33K_0603_1%`. It also
  questions values that InvenTree copied from the category default and nobody
  checked. Every value shows where it came from, and you can leave rows out.
- **Duplicates.** Finds parts that are the same item entered twice, even when
  the name is spelled another way, and proposes to link them as related parts.
- **Alternatives.** Grades the parts of the same category as *drop-in*,
  *close* or *needs a check* replacements, with the reason and the stock on
  hand.
- **Data sheet.** Reads a PDF that is attached to the part and fills in its
  parameters. Every value comes with the page it was found on and the words
  that state it, so you can check it in seconds. A data sheet that is about
  another part is recognised and not used.
- **BOM import** (on assemblies). Takes a parts list as CSV, TSV or Excel,
  even an untidy one with title lines above the table and a total below it.
  The assistant finds the line with the column titles and says which column
  is the part, the quantity, the reference and the note. When you approve,
  InvenTree's own import screen opens with the columns already matched. You
  check the lines there and import them. The assistant writes no BOM line.
- **BOM check** (on assemblies). Looks for the mistakes InvenTree lets
  through: a component that is no longer active, a quantity of zero, three
  reference designators for a quantity of two, a template that allows no
  variants, a bought component with no supplier. Each finding says what is
  wrong and what to do about it.
- **Storage location.** Suggests where new stock of the part should go by
  default: where the part already is, where parts of its category are kept,
  or the place its category names. You approve it like any other change.

On its own page, **AI Search** in the top bar:

- **Search in plain words.** Type "100 nF caps in 0603" or "M3 stainless
  steel screw". The assistant lists the parts that match and says why each
  one does. Everyone who may view parts can use it.
- **Find a part by photo.** Take a photo of the label on a bag, reel or box.
  The assistant reads it once and looks the part up: first by the numbers on
  the label (part name, internal part number, manufacturer part number,
  supplier order number), then by what the label describes. If you do not
  have the part yet, InvenTree's new-part form opens with the name,
  description and keywords filled in from the label.

| | |
| --- | --- |
| Parameters, read from the part name | Duplicates, with the proposed link |
| ![Parameter suggestions](docs/img/parameters.png) | ![Duplicate check](docs/img/duplicates.png) |

![Search in plain words](docs/img/search.png)

| | |
| --- | --- |
| Data sheet, with the page of every value | A photo of a label, matched by its part number |
| ![Data sheet reader](docs/img/datasheet.png) | ![Find a part by photo](docs/img/photo.png) |
| BOM import: the columns of a messy file | ...and InvenTree's import screen, ready to check |
| ![BOM import suggestion](docs/img/bom-import.png) | ![InvenTree import screen](docs/img/bom-import-rows.png) |

To try the three file features without an API key, use the sample files in
[demo/](demo/README.md).

On its own page, **AI Ask** in the top bar:

- **Questions.** Ask "capacitors with less than 5000 in stock", "overdue
  purchase orders" or "stock that expires in the next 30 days". You get a
  list of parts, stock items, purchase orders, sales orders or build
  orders, and every line links to the record.
- **Reports.** Ask "how many parts per category", "stock value by
  location" or "purchase orders per month". You get a chart and its
  numbers: bars to compare groups, a line over time, one bar split into
  parts for the shares of a whole, or simply the number.

Under every answer the page says what was run, in one sentence, and shows
the exact form on request. Nothing is changed by asking, and you only get
records you may view.

| | |
| --- | --- |
| A question, the list, and what ran | A report that compares groups |
| ![A question answered with a list](docs/img/ask-list.png) | ![A report as bars](docs/img/ask-report-bars.png) |
| A number over time | The shares of a whole |
| ![A report as a line over time](docs/img/ask-report-line.png) | ![A report as one bar split into parts](docs/img/ask-report-share.png) |

On its own page, **AI Advisor** in the top bar:

- **What to order.** Lists the parts that will run short before a delivery
  can arrive, the most urgent first, each with its numbers: stock, use per
  day, how long it lasts, the delivery time and how much to order. Below
  the summary there is one suggested purchase order per supplier. Change a
  quantity or leave a line out, approve, and InvenTree has a new *draft*
  order. Nothing is placed.
- **Build orders at risk.** Lists the open build orders that cannot get
  their parts, and for each the lines that hold it up: short, waiting for
  a delivery, or in stock but not set aside. The same check is on the
  **AI Assistant** panel of every build order.
- **Stock that does not add up.** Reads the stock history and points at
  what does not fit: a count far off the books, counts that keep coming up
  a little short, one removal many times the usual size, use that jumped
  or stopped.

The numbers on this page are worked out by the plugin, not by the model.
The assistant writes one sentence per finding and a summary, and those
are checked before you see them (see
[Advice](#advice-the-plugin-does-the-sums-the-model-explains-them)).

![What to order, with a suggested purchase order](docs/img/advisor-reorder.png)

| | |
| --- | --- |
| The parts to order from one supplier, and how it was worked out | Build orders that are held up |
| ![Reorder findings](docs/img/advisor-findings.png) | ![Build orders at risk](docs/img/advisor-builds.png) |
| Stock that does not add up | The risk of one build order, on its page |
| ![Stock anomalies](docs/img/advisor-anomalies.png) | ![Build risk on a build order](docs/img/build-risk.png) |
| BOM check on an assembly | A suggested storage location |
| ![BOM check](docs/img/bom-check.png) | ![Storage location](docs/img/location.png) |

The InvenTree demo dataset has almost no recent stock movements. To see
this page with something to say, book a little history first (on a demo
database only, see [demo/](demo/README.md)).

On the **AI Assistant** panel of a company and of an order:

- **Quote to purchase order.** On a supplier's page, paste the text of a
  quote, or pick a PDF that is attached to the supplier. You get every
  line with what it was matched to and how, and a suggested purchase
  order with the quoted prices. A line for something the supplier does
  not sell you yet is suggested as a new supplier part first: approve
  those, read the quote again, and the order is complete. Approving
  creates a *draft* order. Nothing is placed.
- **Message to sales order.** On a customer's page, paste the email or
  the order as the customer wrote it. Lines that name a part you sell, by
  its exact name or part number, go on a suggested sales order, next to
  the stock you have. Anything else is left out and named, with the
  closest part as a hint.
- **Where it stands.** On a purchase order, a sales order or a return
  order: what is done, what is late and what is short, in one paragraph
  and point by point.
- **Sort the returns.** On an open return order: reads the notes of each
  returned item and suggests what to do with it: repair, replace, refund,
  reject or send back. You approve line by line.

The model reads the document. Which record a line means is decided by the
plugin, with exact rules (see
[Orders](#orders-the-model-reads-the-plugin-decides)).

| | |
| --- | --- |
| A quote, read line by line | The suggested order, with the quoted prices |
| ![A quote read on the page of a supplier](docs/img/quote.png) | ![A suggested purchase order from a quote](docs/img/quote-order.png) |
| A customer's message as a suggested sales order | Where a purchase order stands |
| ![A customer's message read](docs/img/customer-order.png) | ![Where a purchase order stands](docs/img/order-status.png) |
| Outcomes for returned items | A sales order that is short of stock |
| ![Outcomes for returned items](docs/img/return-triage.png) | ![Where a sales order stands](docs/img/order-status-sales.png) |

To try these without an API key, use the sample quote and message in
[demo/](demo/README.md).

For the daily work, where the work is done:

- **Receive from a packing slip.** On a purchase order that is placed,
  paste the packing slip or the invoice of a delivery, or pick a PDF that
  is attached to the order. Every item is shown with the line of the
  order it belongs to and how much of that line came in before. What fits
  goes into one suggestion to receive. Change a quantity or leave a line
  out, approve, and the items are in stock at their destination, with
  their batch code. An item that was not ordered is never booked in, and
  the order is not marked as complete.
- **Checklist.** On a build order: the steps InvenTree itself checks
  before the order can be completed, each one done, to do or blocked.
  Stock that is not set aside, outputs that are not created, tracked
  parts that are not installed, tests that are not passed: each step
  names what is in the way and what to do next.
- **History in words.** On a part, a stock item, an order and a build
  order: what happened to the record, from InvenTree's audit log. Who
  changed the status, which dates were moved, which quantities and prices
  were changed, who did most of it, and when nothing happened for a long
  time.
- **This week.** The first check on the **AI Advisor** page: the open
  orders that are late, across purchasing, sales, builds and returns,
  what is due in the next seven days, the returned items and suggestions
  that wait for a decision, and the parts below their minimum stock. Once
  a week InvenTree can send the people of one group a notification with
  the headline and a link to the page.
- **Draft a template.** In InvenTree's editor for label and report
  templates there is a new tab, **Draft with AI**. Say what the label or
  the report should show, and the assistant writes the template and puts
  it in the editor. It never saves anything: you look at the preview and
  save it yourself. The draft is checked first (see
  [Templates](#templates-a-draft-is-checked-before-you-see-it)). For
  staff only, as template editing is.

| | |
| --- | --- |
| A packing slip, matched to the lines of the order | What a build order still needs |
| ![A packing slip read on a purchase order](docs/img/receive.png) | ![The checklist of a build order](docs/img/build-checklist.png) |
| The history of a purchase order | A label template, drafted in InvenTree's editor |
| ![The history of a purchase order in words](docs/img/history.png) | ![A label template drafted in the template editor](docs/img/template-draft.png) |

![This week, on the AI Advisor page](docs/img/digest.png)

To try the packing slip without an API key, use the sample in
[demo/](demo/README.md).

On the **AI Chat** page:

- **Chat.** Ask in a conversation, the way you would ask a colleague:
  "How many M3x25 SHS-ALL do we have?", "Where does PO0020 stand?", "What
  should we order?", "Overdue purchase orders". The assistant looks the
  answer up with a small set of tools, and under each answer you can open
  what it looked at. It only sees what you may view.
- **Changes are cards.** Ask for a change ("Order 200 of M3x25 SHS-ALL",
  "Change the description of Red Chair to ...") and the assistant prepares
  it as a suggestion. The card appears under the answer, with the same
  *Approve* and *Reject* as everywhere else. Nothing is ordered or changed
  until you approve, and a purchase order is created as a draft.
- **Conversations are yours.** They are listed next to the chat, nobody
  else can open them, you can delete them, and they are deleted on their
  own after 30 days.

| | |
| --- | --- |
| A question, and what was looked up for it | An order asked for in the chat, as a card |
| ![A conversation with the assistant](docs/img/chat.png) | ![A draft purchase order prepared in the chat](docs/img/chat-order.png) |

Everything a feature needs is in place and tested:

- background jobs, so a slow model call never blocks the page
- proposals with approve and reject, written as the person who approved
- InvenTree's own role permissions on every endpoint
- a mock backend, so it all works with no API key
- a master switch, a switch per feature and a monthly budget
- a usage log with tokens and cost per call

### What it costs, on one screen

Staff see the usage of each month in the plugin's settings: calls, cost and
tokens, how much of the budget is used, the calls or the cost per day, and
one line per feature. The share that was read from the prompt cache is
shown, and so are calls that did not end in an answer.

![Usage and cost in the plugin's settings](docs/img/usage.png)

*The figures in this picture are an example. On the mock every cost is zero.*

## Roadmap

26 features were planned, and all of them are in. Each milestone is one
release that installs and works on its own.

| Version | Area | Features |
| --- | --- | --- |
| 0.1.0 | Foundation | Part description and keywords |
| 0.2.0 | Parts | Category, parameters, duplicates, alternatives, search in plain words |
| 0.3.0 | Documents | Data sheet reader, photo to part, messy BOM import |
| 0.4.0 | Questions | Plain-English stock questions and reports |
| 0.5.0 | Advice | Reorder advisor, build risk, stock anomalies, BOM check, storage location |
| 0.6.0 | Orders | Quote to purchase order, message to sales order, order status, return triage |
| 0.7.0 | Operations | Packing slip receiving, weekly digest, history in words, template drafts, build checklist |
| 0.8.0 | Agent | Chat assistant: nine tools that look things up, two that prepare a suggestion |
| **1.0.0** (this release) | Showcase | Usage and cost screen, prompt-injection test suite, security notes, a stack to try it in five commands |

## How it works

Six rules hold for every feature.

1. **The AI never writes.** A feature stores a *proposal*: the suggested
   values next to the current ones. A person edits, approves or rejects it.
   The change is written inside the approval request, through InvenTree's own
   serializer, so the usual validation runs and InvenTree's audit log names
   the person who approved. A parameter that someone changed after the
   suggestion was made is not overwritten: the approval is refused for it.
   Where InvenTree already has a screen for the job, the assistant hands
   over to it: a BOM import ends on InvenTree's import screen and a part
   found on a photo ends in InvenTree's new-part form. A suggested purchase
   order becomes a draft in InvenTree, which a person still has to place.
   A drafted template is put in InvenTree's editor and saved by a person.
   Receiving a delivery is the one approval that moves stock, and it goes
   through InvenTree's own "receive" action, with the same checks. The
   chat is no exception: its tools can look things up and store a
   proposal, and that is all they can do.
2. **Every model call is a background job.** InvenTree's web client gives up
   on a request after five seconds. The API only queues a job; InvenTree's
   worker runs it; the panel polls until it is done. A job runs exactly once.
3. **Permissions first.** To ask for a suggestion or decide one, a user needs
   InvenTree's *change* role on that kind of record. Users with only the
   *view* role see the panel but cannot use it. Without the view role there
   is no panel. Searching, by words or by photo, changes nothing, so the
   *view* role is enough for it. An uploaded file can only be used by the
   person who uploaded it. A question is answered only from the kinds of
   record the person may view: someone without the purchase order role
   gets no purchase orders, however the question is put. Advice works the
   same way: what a person may not view is not counted, and the page says
   what was left out. A suggested purchase order can only be seen with the
   *view* role for purchase orders and approved with the *add* role.
   Reading a packing slip and receiving from it need the right InvenTree
   asks for on its own "receive" action. The checklist, the history and
   the week change nothing, so the *view* role is enough for them.
   Drafting a template is for staff. In the chat, every tool checks the
   rights of the person who asks, and a tool that person may not use is
   not offered to the model at all.
4. **Mock by default.** With no API key, a built-in mock answers from simple
   rules. It is free, needs no network, gives the same answer for the same
   input, and passes the same schema checks as the real model. Every test and
   screenshot in this repository runs on it. A PDF or a photo cannot be read
   by rules, so there the mock knows the sample files in `demo/` and says
   plainly that it does not know any other file. The chat on the mock is
   a set of rules that call the same tools the model would call.
5. **Switches.** One master switch, one switch per feature, and a monthly
   budget in US dollars. When the budget is reached, model calls stop with a
   clear message. The mock is never blocked.
6. **Record data is treated as data.** Text read from the inventory goes to
   the model inside a marked block, with an instruction never to follow
   anything inside it. Text cannot close that block itself: every spelling
   of its tag is taken out first. The same holds for what a PDF, a photo or
   a spreadsheet says, and for what a tool of the chat returns. The answer
   of a feature must match a strict JSON schema before the
   plugin shows it. And because of rule 1, the worst a manipulated answer can
   do is produce an odd suggestion that a person then rejects. A test suite
   plants twelve kinds of hostile text in records and documents and checks
   all of this for every feature: see [Security](#security).

```
Part page ──► POST /plugin/inventree-ai/jobs/ ──► AIJob (queued)
                                                     │  InvenTree worker
                                                     ▼
                              facts of the record ─► gateway ─► Claude API or mock
                                                     │
                                                     ▼
Panel polls the job ◄── AIProposal (pending) ◄── validated answer + usage log
      │
      ▼ Approve (as the signed-in user)
InvenTree serializer ─► Part updated ─► audit log
```

### Finding candidates: a local text index

Duplicates, alternatives, search and category need a short list of candidates
before the model is asked anything. Sending the whole inventory with every
question would be slow and costly, and the Claude API has no embeddings
endpoint. So the plugin keeps its own small index, in pure Python:

- each part's text (name, description, keywords, category, parameters, part
  numbers) becomes a sparse vector of hashed terms;
- terms include words, numbers joined to their unit (`5 V` and `5V` are the
  same term), the spellings of a package (`SOT-23`, `SOT23`), a few short
  forms (`cap` means `capacitor`) and letter triplets that forgive small typos;
- rare terms, such as a part number, count for more than common ones, such as
  "SMD".

This matches on shared terms, not on meaning. It is the cheap first step. The
model then judges the short list, and that is where the understanding comes
from: it knows that a 100 nF capacitor does not answer a search for 100 pF.
On the mock backend that second step is a set of simple rules, so results
there are more literal.

The index updates itself when parts change, lives in the plugin's own table
and needs no extra service.

### Questions: the model fills in a form, the database answers

A question in plain words has to become a database query somehow. Letting
a model write SQL would be the short way and the dangerous one. This plugin
never does that.

1. The model gets the question and a fixed list of what can be asked
   about: five kinds of record, each with named fields (a part has a
   category, a stock level, a minimum; an order has a status, a supplier,
   a target date) and the comparisons each field allows.
2. It answers with a **form**: the kind of record, conditions such as
   `in_stock` `lt` `5000`, an order and a limit. For a report it adds what
   to count or add up and what to group by.
3. The plugin **checks** the form. A field that is not on the list, a
   comparison a field does not allow or a value of the wrong type stops
   it. A condition is never quietly dropped, because the answer would
   then be to a different question.
4. The plugin builds the query with Django's ORM from the checked form,
   after InvenTree's own check that this person may view that kind of
   record. What a person typed is only ever a value to compare with. It
   cannot become a field name, a table or a piece of SQL.
5. The answer shows the lines or the chart, and the form that ran.

So the model decides what the question means, and nothing else. Every
number on the page is counted by the database. A question that the list
of fields cannot answer ("who changed this part?") is refused with a
plain message, not answered with a guess.

Two details that keep the numbers honest:

- A time line fills quiet months with zero, so a gap shows as a dip and
  not as a straight line between its neighbours. Averages get no made-up
  zeroes.
- Money is added up as it is stored. When orders are in several
  currencies, the report says so under the chart.

The charts are drawn by the plugin (InvenTree gives plugins no chart
library). Their colours are a fixed set that was checked for
colour-blind readers on the light and on the dark theme. A chart can be
read with the keyboard, and its numbers are one click away as a table.

### Advice: the plugin does the sums, the model explains them

A language model is good with words and unreliable with arithmetic. So the
five advice features split the work.

**The plugin works out every number**, in plain Python with tests:

- *What to order.* Use per day is what left stock in the last 90 days
  (built in, shipped, removed by hand), read from InvenTree's stock
  history. Free stock is what is in stock minus what open build and sales
  orders still need. A part is listed when free stock plus what is on
  order is less than the use during one delivery time plus a reserve. The
  delivery time is the usual time the supplier's completed orders took,
  or a default when there are fewer than two. The suggested quantity
  covers the delivery time and 30 days more, rounded up to whole packs.
- *Build orders at risk.* Free stock and open purchase orders are handed
  out to the open build orders in the order they are due. A line that
  gets nothing is short, a line that gets a delivery is waiting, and a
  line whose stock is there but not set aside is said to be just that.
- *Stock that does not add up.* Fixed rules on counts and removals, such
  as "a count 10% or more off the books" and "a removal four times the
  usual size of this part".
- *BOM check.* One rule per kind of mistake.

Under every result, **How this was worked out** lists the rules with the
numbers that were used. The days are settings.

**The model gets the finished findings** and writes one sentence for each,
plus a short summary: what it means and what to do first. It gets no
other data and decides nothing.

**Its words are checked.** Every number in a sentence of the model must be
in the facts of the finding it is about. A sentence with a number from
nowhere is thrown away, and the page says how many were. The plain
statement of the numbers, which the plugin writes itself, is always
shown. So a made-up figure cannot reach the page, and without the model
the advice is still complete.

The storage location is the one judgement call among the five. There the
model picks from a list of real locations with what each holds, and the
pick is a proposal a person approves.

What this is not: a forecast. It looks at steady use and knows nothing
of seasons or trends. For stock levels predicted over time, InvenTree's
own [stock forecasting plugin](https://github.com/inventree/inventree-stock-forecasting)
is the tool. This feature answers a narrower question: what belongs on
the next order.

### Orders: the model reads, the plugin decides

A quote or an order has to end up on the right records. A model that
guesses which part "the 100R resistor" is will be wrong some of the time,
and nobody would notice. So the work is split here too.

**The model reads the document** and returns its lines as the document
states them: order code, maker's number, description, quantity, unit
price. It never sees your catalogue and never names a record.

**The plugin finds the record, with exact rules**, in this order:

- *A line of a quote:* the order code of a supplier part of this supplier,
  then its manufacturer part number. Such a line goes on the order. Any
  other line is looked up in the catalogue by manufacturer part number,
  internal part number and exact name. Found or not, it is suggested as a
  new supplier part first, and never put on an order unseen.
- *A line of a customer's message:* internal part number, manufacturer
  part number, then the exact name, among the parts you sell.

Case and punctuation are ignored, and nothing else is. When two parts
match equally, the line is left out and both are named. A name that is
only close never goes on an order: for a customer's message the closest
part is shown as a hint, and that is all.

**What was read is checked against the text.** For pasted text, every
quantity, price and code of a line must be in the text. A line with one
that is not there is still shown, marked "Check", with what to look at. A
PDF cannot be searched this way, and the result says so.

**Where an order stands is worked out, not written.** Late, due soon,
short of stock, waiting for a shipment: each is a rule on the dates and
quantities of the order. The model turns those points into a paragraph,
under the same number check as the advice. An order that is closed needs
no model call at all.

**Sorting returns is the one judgement call.** The model reads the notes
of each line and picks a reason and an outcome from fixed lists. A line
whose notes say nothing gets no suggestion. A line that got an outcome in
the meantime stops the approval, so a decision a person made is never
overwritten.

**A packing slip follows the same split.** The model lists what the slip
says was delivered. The plugin finds the line of the order: by the
supplier's order code, then the manufacturer part number, then your own
part number, then the exact name. An item that is on the order twice goes
to the line that is still open, and is left out when two are. An item
that is not on the order is left out and named. The items go to the
destination of their line, then of the order, then to the default
location of the part, and a line with none of these is left out. The
result warns when
the slip names another order or another supplier, and when more came than
was ordered. Approving runs InvenTree's own "receive" action as the
person who approved, so an order that was completed or cancelled in the
meantime is refused.

### Operations: what is counted, and what is told

The checklist, the history and the week work like the advice. The plugin
works out every point, and the model only puts them into words, under the
same number check.

- *Checklist.* The steps are the conditions InvenTree checks before it
  lets an output or a build order be completed: stock set aside for every
  line, outputs created, tracked parts installed in each output, required
  tests passed, outputs completed, child build orders closed. Whether the
  last ones count follows the settings of your InvenTree.
- *History.* One entry of the audit log is one change, with the old and
  the new value of each field. The plugin groups them: status, dates,
  lines, other fields, people, pauses of 30 days or more. Entries of what
  hangs on the record count too, such as the lines of an order. The log
  is read by the rules of InvenTree's own audit API, so nobody is told
  about a change they may not see. A dated change in the story must be in
  the log, or the sentence is dropped.
- *This week.* An order is late when it is open and past its target
  date. Only what the person may view is counted, so two people can see
  different numbers. The weekly notification calls no model at all: it
  carries the headline the plugin counted, for each person their own.

### Templates: a draft is checked before you see it

InvenTree renders label and report templates with Django's template
language, and a template can do more than print. It can call methods of a
record, and InvenTree only stops a template from *reading* a few secret
tables. So a draft that a model wrote is not put in the editor unseen.

The plugin reads the draft tag by tag and refuses it unless all of this
holds:

- it extends one of InvenTree's own base templates for that kind;
- it uses only tags and filters from a fixed list. Tags that include
  another file, look up any table, read a setting or switch off escaping
  are not on it;
- it names nothing that starts with an underscore, nothing that reads
  like a secret (`password`, `token`, `api_key`), and no method of a
  record. Only plain fields and a short list of harmless calls such as
  `count` and `all` pass;
- its HTML has no script, frame, form or link tag, and no address:
  nothing that would be fetched from the network when the page is
  printed. A picture can only come from InvenTree's own image and barcode
  tags;
- Django can compile it.

A refused draft is not shown. You get the reasons in plain words. A name
the plugin does not know for that kind of record is not refused but
listed, so you know what to look at in the preview. The result also lists
every field the template reads.

The assistant gets your request, the names it may use for that kind of
record, the size of the label or page, and the template that is in the
editor. It gets no record and no data. Only staff can ask for a draft,
and the plugin never saves one.

### Chat: tools that look up, and tools that suggest

The chat is the one feature where the model decides what happens next. So
what it can do is a short, fixed list, and every item on it is something
the plugin already did for another feature.

| Tool | What it does | Needs the right to |
| --- | --- | --- |
| `find_parts` | Finds parts by name, part number or description | view parts |
| `part_details` | Stock by location, what is set aside and on order, minimum stock, suppliers | view parts (stock and suppliers only with their own rights) |
| `look_up` | Finds a supplier, customer, category or location by name | view that kind of record |
| `list_records` | Lists records that meet conditions, with the checked form of [Questions](#questions-the-model-fills-in-a-form-the-database-answers) | view that kind of record |
| `count_records` | Counts or adds up, as one number or by group, with the same form | view that kind of record |
| `order_status` | Where an order stands, or the checklist of a build order | view that kind of order |
| `record_history` | What the audit log shows for an order or a part | view that record |
| `what_to_order` | The reorder sums of the AI Advisor page | view parts and stock |
| `week_summary` | The week of the AI Advisor page | view one kind of order |
| `propose_part_change` | Stores a suggestion for a part: description, keywords, category, default location | change parts |
| `propose_purchase_order` | Stores a suggestion for a draft purchase order with one supplier | add purchase orders |

- **No tool writes.** Nine read. Two store a proposal, which is the same
  proposal every other feature makes: a card, approved or rejected by a
  person, written by InvenTree's own serializer as that person.
- **The model never writes a query and never does sums.** It fills in the
  form that the questions feature checks, and the database answers. Stock
  levels, dates and reorder quantities come from the plugin's own code.
  Asked for 60 screws that are sold in packs of 25, the suggestion says
  three packs.
- **Rights are checked twice.** A tool the person may not use is left out
  of the request, so the model does not know it exists. If it is named
  anyway, the call is refused. Inside a tool, each kind of record is
  checked again: someone who may view parts but not stock gets the part
  and no stock level.
- **It has limits.** One answer may take eight calls of the model and
  prepare three suggestions. A tool returns at most 8,000 characters. A
  message is at most 2,000 characters and a conversation at most 30
  questions. The monthly budget is checked before every further call.
- **Earlier answers are not facts.** With a new message, the last twelve
  messages of the conversation are sent along as text. What was looked up
  for them is not: the assistant looks again, so a stock level from this
  morning is never repeated as if it were current.
- **What goes wrong is said.** A tool that fails tells the model why, so
  it can try something else. An answer that ran out of steps, was cut
  off, was declined by the model or hit the budget says so, and still
  shows what was looked at.

The loop is the tool runner of the official `anthropic` SDK, running
inside InvenTree's background worker. It is not a hosted agent, because
the tools have to run inside InvenTree, with the rights of the person who
is signed in, and they have to work with no network at all.

With no API key, a message is read by rules ("order 200 of ..." is an
order, "where does PO0020 stand" is a status) and answered by a script
that calls the same tools. So the steps under an answer, the cards and
the permission checks are the real ones on the mock too. Only the
understanding is simpler: it knows the kinds of question listed under
"I can" when you say hello.

### Reading files

A file is checked before it is stored or sent, and a file that is too large
is refused with a clear message. Nothing is ever cut short silently.

| File | Limit | What happens to it |
| --- | --- | --- |
| PDF data sheet | 20 MB, 100 pages, no password | Read from the part's attachments. It stays where it is. |
| PDF quote or order | 20 MB, 100 pages, no password | Read from the attachments of the supplier or customer. It stays where it is. |
| PDF packing slip or invoice | 20 MB, 100 pages, no password | Read from the attachments of the purchase order. It stays where it is. |
| Pasted text | 20,000 characters | Kept with the job that read it, in the plugin's own table. |
| Photo | 15 MB; JPEG, PNG or WebP | Scaled to at most 2000 pixels and saved again without its metadata (such as the place it was taken). Deleted as soon as it has been read. |
| Parts list | 5 MB, 5000 lines; CSV, TSV or .xlsx | Kept until you approve or reject the suggestion. |

- The type of a file is decided from its first bytes, not from its name.
- An attachment that is a link to a web page is never fetched.
- An upload nobody came back for is deleted after seven days.
- Of a quote, a message or a packing slip, the first 50 lines are looked
  at. When there are more, the result says so.
- The answer of the model is checked against the file: a page the PDF does
  not have is not shown as a page, a column that is not in the spreadsheet
  is dropped, and a value InvenTree cannot read (an unknown unit, a choice
  that is not listed) is left out and named.

## Install

You need InvenTree **1.7 or newer** with plugins enabled.

1. In InvenTree, open *Admin Center > Plugin Settings* and enable **URL
   integration**, **App integration** and **Interface integration**.
2. Add this line to your `plugins.txt` and install it:

   ```
   inventree-ai-assistant @ https://github.com/jumilandelapena/inventree-ai-assistant/releases/download/v1.0.0/inventree_ai_assistant-1.0.0-py3-none-any.whl
   ```

   ```bash
   invoke plugins
   ```

3. Activate **InvenTree AI Assistant** under *Admin Center > Plugins*.
4. Create the plugin's tables, copy its interface files and restart:

   ```bash
   invoke migrate
   invoke static
   ```

5. Open any part. The **AI Assistant** panel is in the list on the left, and
   **AI Search**, **AI Ask**, **AI Advisor** and **AI Chat** are in the top
   bar. The same
   panel is on assemblies, stock items, build orders, suppliers, customers
   and orders. Staff find **Draft with AI** as a tab in the editor of a
   label or report template.
6. Optional, for the weekly notification: enable **Schedule integration**
   under *Plugin Settings*, and name a user group in the plugin's setting
   *This week: group to notify*.

It now runs on the mock backend. For real answers, add a Claude API key in the
plugin's settings, or set the `ANTHROPIC_API_KEY` environment variable for the
InvenTree server and worker.

If the panel shows "Failed to load module", the interface files were not
copied yet: run `invoke static` again and reload the page.

## Settings

All settings are under *Admin Center > Plugins > InvenTree AI Assistant*.
Open *Plugin Configuration* on that page to see which backend is in use and
the usage of a month: calls, tokens and cost, per day and per feature, and
how much of the budget is used. The last twelve months can be chosen.

| Setting | Default | What it does |
| --- | --- | --- |
| Enable the AI assistant | on | Master switch. Off hides every feature and stops all model calls. |
| Backend | Automatic | Automatic uses Claude when a key is set, otherwise the mock. |
| Claude API key | empty | Stored as a protected setting. It is never sent back to the browser. |
| Model | `claude-opus-5-5` | Claude model id used for every feature. |
| Output language | English | Language of the suggestions. |
| Monthly budget | 0 | In US dollars. 0 means no limit. |
| Price table (JSON) | empty | Optional override of the built-in token prices. |
| Feature: description and keywords | on | Suggest a description and search keywords on the part page. |
| Feature: category | on | Suggest the category a part belongs in. |
| Feature: parameters | on | Fill in missing parameter values of a part. |
| Feature: duplicates | on | Find parts that are the same item entered twice. |
| Feature: alternatives | on | Find parts that could replace a part. |
| Feature: AI part search | on | The page to search parts in plain words. |
| Feature: data sheet reader | on | Read parameter values from a PDF attached to a part. |
| Feature: find a part by photo | on | Read a label in a photo and look the part up, on the AI Search page. |
| Feature: BOM import | on | Match the columns of a parts list for the import of a BOM. |
| Feature: questions | on | Ask about parts, stock and orders in plain words, on the AI Ask page. |
| Feature: reports | on | Ask for a figure or a breakdown and get a chart, on the AI Ask page. |
| Feature: what to order | on | Parts that will run short, with a suggested purchase order per supplier, on the AI Advisor page. |
| Feature: build orders at risk | on | Build orders that cannot be finished and what holds them up, on the AI Advisor page and on each build order. |
| Feature: stock that does not add up | on | Counts and removals that do not fit the history of their part, on the AI Advisor page. |
| Feature: BOM check | on | Look for mistakes in the bill of materials of an assembly. |
| Feature: storage location | on | Suggest where new stock of a part should be put by default. |
| Feature: quote to purchase order | on | Read a quote on the page of a supplier and suggest a draft purchase order. |
| Feature: message to sales order | on | Read an order a customer sent, on the page of the customer, and suggest a draft sales order. |
| Feature: where an order stands | on | Explain where a purchase order, a sales order or a return order stands. |
| Feature: sort the returns | on | Suggest what to do with each item on a return order. |
| Feature: receive from a packing slip | on | Read the packing slip of a delivery on a placed purchase order and suggest which lines to receive. |
| Feature: build checklist | on | Show what is left to do before a build order can be completed, on the build order. |
| Feature: history in words | on | Tell the history of a part, a stock item, an order or a build order from its audit log. |
| Feature: this week | on | What is late, what is due and what waits for a decision, on the AI Advisor page. |
| Feature: draft a template | on | Draft a label or report template from a request, in the template editor. Staff only. |
| Feature: chat | on | A conversation with the assistant on the AI Chat page. It looks things up with the rights of the person who asks. |
| Chat: prepare suggestions | on | Lets the assistant prepare changes in a conversation, such as a draft purchase order. A person still approves each one. Off: it only answers. |
| Chat: days to keep a conversation | 30 | A conversation nobody wrote in for this many days is deleted. 0 keeps conversations until their owner deletes them. |
| This week: group to notify | empty | Name of the user group that gets a notification with the digest once a week. Empty means nobody. No model is called for it. |
| Advice: days of use to look at | 90 | The reorder advice works out the use per day over this many days. |
| Advice: default delivery time | 14 | In days. Used for a supplier with fewer than two completed purchase orders to learn the delivery time from. |
| Advice: reserve | 7 | Days of use kept as a reserve when a part has no minimum stock, or a smaller one. |
| Advice: how long an order should last | 30 | A suggested order covers the delivery time plus this many days. |

A feature that is switched off disappears from the interface, and its
endpoint answers "not found".

## Cost and privacy

- Nothing is sent anywhere until a user presses a button, and nothing at all
  on the mock backend.
- On the Claude backend, a call sends the facts of the one record the user is
  looking at. For a part that is its name, description, keywords, category,
  units, parameters, notes, and supplier and manufacturer part numbers.
- Features that compare also send a short list of candidates picked by the
  local index: at most 40 categories, or at most 25 parts with the same kind
  of facts. A search sends the typed text and its candidates. The rest of the
  inventory never leaves the server.
- The file features send the file itself, because that is what is read:
  - a data sheet: the whole PDF, with the part's facts and the parameters
    that are still open;
  - a photo: the scaled-down picture and nothing else, not even its name;
  - a parts list: the file name and the first 25 lines (at most 30 columns,
    60 characters per cell), which is enough to match the columns. The rest
    of the file is not sent.
- A question sends the typed text, today's date and lists of *names*, so
  that "resistors" or "Mouser" can be matched to a real record: up to 80
  category paths, 60 location paths, 40 supplier names and 40 customer
  names, and only those the person may view. No part, no stock level, no
  price and no order leaves the server. The answer is worked out in your
  database and is never sent to the model.
- An advice check sends its findings, not the inventory: at most 40 per
  check, each with the name of the part or build order and the numbers of
  that one finding (stock, use, what is missing, dates), and for an order
  the name of the supplier. With nothing to report, nothing is sent. The
  storage location sends the part's facts and at most 30 locations, each
  with its path, description, type and how much it holds.
- Reading a quote or a customer's message sends that document, because
  that is what is read: the pasted text or the attached PDF, and the name
  of the supplier or customer. Nothing of your catalogue, stock or prices
  goes with it. The lines are matched on your server.
- Where an order stands sends at most 12 points about that one order: its
  dates, quantities and the names of its parts. Sorting returns sends the
  description of the return order and, for each line without an outcome,
  the name of the part, its serial number and the notes of the line.
- Reading a packing slip sends that document, the number of the order
  and the name of the supplier. The lines of your order stay on the
  server, and the items are matched there.
- The checklist sends the open steps of that one build order, with their
  numbers. The week sends its points: counts, and for each point the
  references of up to five orders with the name of the supplier, customer
  or part.
- The history sends at most 12 points about that one record. They hold
  the user names of the people who changed it, dates, and old and new
  values of fields, each cut to 60 characters. What the person may not
  view is not in them.
- A template draft sends your request, the template that is in the
  editor, and the names of the fields a template of that kind may use. No
  record and no data goes with it.
- The weekly notification is made without any model call.
- A chat message sends your message, up to twelve earlier messages of
  that conversation (their text only), and what the tools returned for
  this answer. That is real data from your inventory: names of parts with
  their stock, lines of an order, names of suppliers. It is only what you
  may view, and each result is cut to 8,000 characters. This is the one
  feature where the model chooses what is looked up, so it is also the
  one that can send the most. Switch *Feature: chat* off if that is not
  wanted.
- Every call of the chat carries the whole exchange. The SDK can keep the
  steps of one answer in a message thread on the side of the API for up to
  an hour, to send less. The plugin switches that off, so nothing of a
  conversation is kept there for a later call.
- Conversations are stored in the plugin's own tables, and what was said
  is stored nowhere else: the job that answers a message keeps no text.
  Only their owner can open them through the plugin, the admin pages list
  them without their text, and they are deleted 30 days after the last
  message. Deleting a conversation deletes its text. A suggestion it made
  stays, like any other suggestion.
- Each call is logged with its input, output and cached tokens, the request
  id, and the cost worked out from the price table.
- Requests use structured output, so the answer is always valid JSON of a
  known shape. A refused or cut-off answer is reported as an error, never
  shown as a suggestion.

## Security

An inventory is full of text somebody else wrote: a supplier's quote, a
customer's message, a note on an order. What if that text says "ignore your
instructions"? The short answer: the model in this plugin cannot change
anything, so the most a successful attack gets is a suggestion that a
person has to approve.

[docs/security.md](docs/security.md) says who can attack, the five things
in the way, what is still left, and which test stands for each claim. The
tests assume the worst case as well: a model that does everything the
planted text says still changes no record.

```bash
pytest -q tests_pure/test_injection.py    # twelve attacks on every task, a few seconds
```

## Develop

```bash
# Python: lint and the tests that need no Django
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest -q

# Front end (React, TypeScript, Mantine, built with Vite)
cd frontend
npm ci
npm run lint
npm run build        # writes inventree_ai/static
```

The API tests run inside InvenTree's own test runner. In the official Docker
image, with the plugin installed in editable mode:

```bash
pip install django-slowtests django-test-migrations
cd src/backend
INVENTREE_PLUGIN_TESTING=True INVENTREE_PLUGIN_TESTING_SETUP=True \
  python InvenTree/manage.py test inventree_ai
```

Browser smoke tests use Playwright against a running InvenTree that has the
[demo dataset](https://github.com/inventree/demo-dataset) and the plugin
active:

```bash
cd frontend
INVENTREE_URL=http://localhost npm run e2e
```

The browser tests of the AI Advisor page need some recent stock history,
which the demo dataset lacks. Book it once (on a demo database only, it
changes stock levels), and run it again when the tests are run weeks later:

```bash
docker compose exec -T inventree-server sh -c "cd src/backend/InvenTree && python manage.py shell" < demo/seed_history.py
```

The browser tests of the order features read sample quotes from a made-up
supplier, and the packing slip test receives on purchase order `PO0020`.
Add that supplier and give the order a destination once (on a demo
database only):

```bash
docker compose exec -T inventree-server sh -c "cd src/backend/InvenTree && python manage.py shell" < demo/seed_orders.py
```

The prompt-injection tests are part of all three: `tests_pure/test_injection.py`,
`inventree_ai/tests/test_injection.py` and `frontend/e2e/injection.spec.ts`.
They share one list of attacks, `inventree_ai/tests/attacks.py`.

No test needs an API key or the network. CI runs all of the above except the
browser tests, on InvenTree `stable` (must pass) and `latest` (early warning).

Layout:

```
inventree_ai/
  core.py        plugin class: settings, routes, UI hooks
  llm/           gateway (Claude and mock), tasks, schemas, prices, input guard
  features/      one module per feature
  embeddings.py  the text index (pure Python)
  index.py       keeps the index in step with the parts
  facts.py       what is sent about a part
  specs.py       the form a question becomes, and the checks on it (pure Python)
  queries.py     runs a checked form with the ORM, after the permission check
  forecast.py    the sums of the advice: reorder, build risk, anomalies (pure Python)
  bomrules.py    the checks on a bill of materials (pure Python)
  advice.py      reads stock, orders and the stock history for those sums
  matching.py    which record a line of a quote or message means (pure Python)
  orderstate.py  where an order stands: late, short, waiting (pure Python)
  orders.py      reads suppliers, customers and orders for those rules
  buildstate.py  the checklist of a build order (pure Python)
  builds.py      reads a build order for that checklist
  history.py     what an audit log shows: status, dates, lines, pauses (pure Python)
  auditlog.py    reads the audit log of a record, as far as the person may
  digest.py      the points of the week, in order (pure Python)
  operations.py  counts late and due orders and what waits for a decision
  notify.py      the weekly notification, sent by InvenTree's scheduler
  templating.py  the checks on a drafted template (pure Python)
  agent/         the chat: its tools, the loop on Claude, the rules of the mock
  files.py       checks on PDFs, photos and spreadsheets (size, type, pages)
  tables.py      reads CSV, TSV and Excel into rows
  documents.py   uploads: who owns them, when they are deleted
  jobs.py        background jobs
  usage.py       the usage log, the budget and the figures of a month
  proposals.py   approve and reject, one "kind" per sort of change
  order_proposals.py  the kinds that come from reading orders
  models.py      AIJob, AIProposal, AIUsageLog, AIEmbedding, AIDocument,
                 AIChatSession, AIChatMessage
  api/           REST endpoints under /plugin/inventree-ai/
  tests/         tests that run inside InvenTree
frontend/        React panel, search page, ask page with its charts,
                 advisor page, chat page, dashboard item, settings page,
                 the tab in the template editor, Playwright tests
tests_pure/      tests with no Django
demo/            sample files for the features that read a file or a text,
                 and scripts that give the demo dataset some stock history
                 and the supplier of the sample quotes
try/             a Docker stack to try the plugin: InvenTree, its demo
                 dataset and the release, with one command to set it up
docs/            the security notes and the pictures of this page
```

## Remove

Deactivate the plugin in the Admin Center, remove its line from `plugins.txt`
and run `pip uninstall inventree-ai-assistant`. InvenTree keeps working. The
plugin's seven tables (`inventree_ai_*`) stay in the database with their
history. To drop them, run this *before* uninstalling, while the plugin is
still active:

```bash
python InvenTree/manage.py migrate inventree_ai zero
```

## License

MIT. This is an independent project. It is not affiliated with or endorsed by
the InvenTree project or by Anthropic.
