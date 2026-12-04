# Sample files

Three of the assistant's features read a file. These samples let you try them
on the mock backend, with no API key. Everything in them is made up: the
makers, the part numbers and the prices.

| File | Feature | What to do | What you get |
| --- | --- | --- | --- |
| `datasheet-capacitor.pdf` | Data sheet | Attach it to a capacitor part (for example a new part named `C_10uF_0805` in a capacitor category), open the part's **AI Assistant** panel and press **Read** | Capacitance, tolerance, voltage, package and more, each with its page |
| `label-capacitor.jpg` | Find a part by photo | Open **AI Search**, choose the photo, press **Read photo** | The label's part number and, on the InvenTree demo data, `C_100nF_0603` and similar capacitors |
| `label-switch.jpg` | Find a part by photo | Same | No match, and a new-part form filled in from the label |
| `bom-messy.csv` | BOM import | Open an assembly's **AI Assistant** panel, choose the file, press **Read file**, approve | InvenTree's import screen with the part, quantity, reference and note columns matched |

Attach the data sheet to a part that is not a capacitor to see the assistant
refuse it: the document is about another kind of part.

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

## Rebuilding

`src/build.py` makes the PDF and the two labels again. It needs WeasyPrint and
Pillow, which the InvenTree image has:

```bash
python demo/src/build.py
```

A rebuilt file has a new hash. Update it in `inventree_ai/llm/fixtures.py`;
the test `tests_pure/test_documents.py` fails until the two agree.
