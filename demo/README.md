# Sample files

Six of the assistant's features read a file or a pasted text. These samples
let you try them on the mock backend, with no API key. Everything in them is
made up: the makers, the suppliers, the part numbers and the prices.

| File | Feature | What to do | What you get |
| --- | --- | --- | --- |
| `datasheet-capacitor.pdf` | Data sheet | Attach it to a capacitor part (for example a new part named `C_10uF_0805` in a capacitor category), open the part's **AI Assistant** panel and press **Read** | Capacitance, tolerance, voltage, package and more, each with its page |
| `label-capacitor.jpg` | Find a part by photo | Open **AI Search**, choose the photo, press **Read photo** | The label's part number and, on the InvenTree demo data, `C_100nF_0603` and similar capacitors |
| `label-switch.jpg` | Find a part by photo | Same | No match, and a new-part form filled in from the label |
| `bom-messy.csv` | BOM import | Open an assembly's **AI Assistant** panel, choose the file, press **Read file**, approve | InvenTree's import screen with the part, quantity, reference and note columns matched |

Attach the data sheet to a part that is not a capacitor to see the assistant
refuse it: the document is about another kind of part.

## A quote and a customer's order

The sample quotes are from a made-up supplier, Northfield Components.
`seed_orders.py` adds it to the InvenTree demo dataset, with three supplier
parts for parts that are already there. **Only for a demo database.** With
the Docker setup of InvenTree:

```bash
docker compose exec -T inventree-server sh -c "cd src/backend/InvenTree && python manage.py shell" < demo/seed_orders.py
```

Running it again changes nothing.

| File | Feature | What to do | What you get |
| --- | --- | --- | --- |
| `quote-northfield.txt` | Quote to purchase order | Open the supplier **Northfield Components**, its **AI Assistant** panel, paste the text and press **Read** | Four lines: two on a suggested purchase order with their prices, one for a part of the catalogue the supplier does not sell you yet, and one for a part that is new |
| `quote-northfield.pdf` | Quote to purchase order | Attach it to the same supplier, pick it under the text field, press **Read** | Five lines: three on the order, one found by its manufacturer part number, one new |
| `order-email.txt` | Message to sales order | Open the customer **Customer A**, its **AI Assistant** panel, paste the text and press **Read** | Three lines on a suggested sales order with the stock you have, and one that matches nothing and is left out |

Approve the suggested supplier parts, press **Read** again, and every line
of the quote is on the order. Approving an order creates a draft, which you
can delete again.

The other two order features need no file. Open a purchase order that is
placed, a sales order in progress or a return order (for example `RMA-0002`)
and use the panel there.

## A packing slip

The sample slip is for purchase order `PO0020` of the demo dataset, which
is placed and has two open lines. The order has no destination there, so
`seed_orders.py` (above) also sets it to `Factory/Storage Room A`.

| File | Feature | What to do | What you get |
| --- | --- | --- | --- |
| `packing-slip.txt` | Receive from a packing slip | Open purchase order `PO0020`, its **AI Assistant** panel, paste the text under **Receive from a packing slip** and press **Read** | Two lines to receive (5 with batch `AU-2311`, and 20 of the 30 still open), and cable ties that were never ordered and are left out. The line the slip marks as back-ordered is not counted as delivered |

Press **Reject** to leave the order as it is. **Approve and receive** books
the 25 items into stock, which you can only undo by hand.

The other operations features need no file:

| Feature | Where | What the demo dataset gives you |
| --- | --- | --- |
| Checklist | A build order in production, such as `BO0026` | One step done, stock that is missing for two lines, and four steps to do |
| History in words | Any part, stock item or order, such as `PO0020` | Who placed it, the quantities and the price that were changed, and a pause of several weeks |
| This week | The **AI Advisor** page | The late orders of every kind (the demo dataset is years old), a returned item without a decision and a part below its minimum |
| Draft a template | *Admin Center > Label Templates* or *Report Templates*, open a template, tab **Draft with AI** | Ask for "QR code on the left, the part name in bold, the IPN and the category below it" and look at the preview. Nothing is saved until you press save |

## Things to ask the chat

The **AI Chat** page needs no file. On the demo dataset, with no API key,
these messages show what it can do:

| Type this | What you get |
| --- | --- |
| `How many M3x25 SHS-ALL do we have?` | The stock of the part and where it is |
| `Where does PO0020 stand?` | What is received, what is late |
| `What happened to PO0020?` | The history of the order from the audit log |
| `Is BO0026 ready to complete?` | The checklist of the build order |
| `What should we order?` | The parts that run short, with a quantity and a supplier |
| `What is late this week?` | The week of the AI Advisor page |
| `Overdue purchase orders` | A list, from the checked form of AI Ask |
| `How many parts per category?` | A count by group |
| `Order 200 of M3x25 SHS-ALL` | A card with a draft purchase order to approve or reject |
| `Change the description of Red Chair to: A red chair with four legs.` | A card with the new description |
| `Move Red Chair to the category Furniture/Tables` | A card with the move |

Without a key the chat reads a message by rules, so keep to these kinds
of sentence. Say `hello` and it lists what it understands. With a key the
model reads the message, and you can ask as you like.

## Stock history for the AI Advisor page

The InvenTree demo dataset has almost no stock movements in the last
months, so the **AI Advisor** page finds little in it. `seed_history.py`
books a few removals and stock counts on seven screws of the demo dataset
and dates them over the last 170 days. It uses InvenTree's own stock
functions, so the history looks like history made by hand.

**Only for a demo database: it changes stock levels.** With the Docker
setup of InvenTree:

```bash
docker compose exec -T inventree-server sh -c "cd src/backend/InvenTree && python manage.py shell" < demo/seed_history.py
```

Then open **AI Advisor**:

| Check | What the history gives you |
| --- | --- |
| What to order | `M3x25 SHS-ALL` runs out before a delivery, `M6x5 SHS-PLA` is used up, `M5x20 SHS-ALL` is below its reorder point, and a suggested purchase order for McMaster-Carr |
| Stock that does not add up | `M5x10 SHS-ALL` counted short three times, `M4x15 SHS-ALL` with a count far off the books, `M6x10 SHS-ALL` with one removal eight times the usual, `M4x20 SHS-ALL` whose use jumped |

Running the script again books nothing new. It only moves that history up
to today, so that it stays inside the months the advice looks at.

## How the mock handles files

A set of rules cannot read a PDF or a photo. So the mock knows these exact
files by their SHA-256 hash and answers with what is printed in them (the
table is in `inventree_ai/llm/fixtures.py`). For any other PDF or photo it
says that it does not know the file. With a Claude API key, any file is read.

A spreadsheet is plain text, so there the mock uses rules that work on any
file: it looks for the first line with two or more known column titles.

Pasted text is read by rules too: table rows, lines such as "12 x Red
Chair", and lines with "Qty:" in them. So the mock reads your own text as
well, as long as it is that simple. It finds a reason for a returned item
by keywords in the notes, such as "damaged" or "wrong".

A template is drafted by rules as well: the mock looks for the fields
your request names ("name", "IPN", "supplier", "total", "lines") and for
"QR code" or "barcode", and builds a plain layout from them. It always
writes a new template and does not change the one in the editor. With a
Claude API key the request can be anything.

## Rebuilding

`src/build.py` makes the PDFs and the two labels again. It needs WeasyPrint and
Pillow, which the InvenTree image has:

```bash
python demo/src/build.py
```

Name a file to make only that one, such as
`python demo/src/build.py quote-northfield.pdf`.

A rebuilt file has a new hash. Update it in `inventree_ai/llm/fixtures.py`;
the test `tests_pure/test_documents.py` fails until the two agree.
