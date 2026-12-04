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
