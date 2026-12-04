# InvenTree AI Assistant

[![CI](https://github.com/jumilandelapena/inventree-ai-assistant/actions/workflows/ci.yaml/badge.svg)](https://github.com/jumilandelapena/inventree-ai-assistant/actions/workflows/ci.yaml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An AI assistant for [InvenTree](https://inventree.org), the open-source
inventory management system. It is a normal InvenTree plugin: install it with
pip, switch it on, and an **AI Assistant** panel appears in the InvenTree
interface. It is built on the [Claude API](https://platform.claude.com/docs).

The assistant **suggests, a person approves**. It never changes a record on
its own.

![The AI Assistant panel on a part page](docs/img/part-panel.png)

## What it does today

Version 0.3.0 has nine features, all about parts. Three of them read a
file: a PDF, a photo or a spreadsheet.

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

Everything a feature needs is in place and tested:

- background jobs, so a slow model call never blocks the page
- proposals with approve and reject, written as the person who approved
- InvenTree's own role permissions on every endpoint
- a mock backend, so it all works with no API key
- a master switch, a switch per feature and a monthly budget
- a usage log with tokens and cost per call

## Roadmap

26 features are planned. Each milestone is one release that installs and works
on its own.

| Version | Area | Features |
| --- | --- | --- |
| 0.1.0 | Foundation | Part description and keywords |
| 0.2.0 | Parts | Category, parameters, duplicates, alternatives, search in plain words |
| **0.3.0** (this release) | Documents | Data sheet reader, photo to part, messy BOM import |
| 0.4.0 | Questions | Plain-English stock questions and reports |
| 0.5.0 | Advice | Reorder advisor, build risk, stock anomalies, BOM check, storage location |
| 0.6.0 | Orders | Quote to purchase order, email to sales order, order status, return triage |
| 0.7.0 | Operations | Packing slip receiving, weekly digest, history summary, template drafts, build checklist |
| 0.8.0 | Agent | Chat assistant with read tools and propose-only write tools |
| 1.0.0 | Showcase | Docs, demo video, prompt-injection test suite |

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
   found on a photo ends in InvenTree's new-part form.
2. **Every model call is a background job.** InvenTree's web client gives up
   on a request after five seconds. The API only queues a job; InvenTree's
   worker runs it; the panel polls until it is done. A job runs exactly once.
3. **Permissions first.** To ask for a suggestion or decide one, a user needs
   InvenTree's *change* role on that kind of record. Users with only the
   *view* role see the panel but cannot use it. Without the view role there
   is no panel. Searching, by words or by photo, changes nothing, so the
   *view* role is enough for it. An uploaded file can only be used by the
   person who uploaded it.
4. **Mock by default.** With no API key, a built-in mock answers from simple
   rules. It is free, needs no network, gives the same answer for the same
   input, and passes the same schema checks as the real model. Every test and
   screenshot in this repository runs on it. A PDF or a photo cannot be read
   by rules, so there the mock knows the sample files in `demo/` and says
   plainly that it does not know any other file.
5. **Switches.** One master switch, one switch per feature, and a monthly
   budget in US dollars. When the budget is reached, model calls stop with a
   clear message. The mock is never blocked.
6. **Record data is treated as data.** Text read from the inventory goes to
   the model inside a marked block, with an instruction never to follow
   anything inside it. The same holds for what a PDF, a photo or a
   spreadsheet says. The answer must match a strict JSON schema before the
   plugin shows it. And because of rule 1, the worst a manipulated answer can
   do is produce an odd suggestion that a person then rejects.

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

### Reading files

A file is checked before it is stored or sent, and a file that is too large
is refused with a clear message. Nothing is ever cut short silently.

| File | Limit | What happens to it |
| --- | --- | --- |
| PDF data sheet | 20 MB, 100 pages, no password | Read from the part's attachments. It stays where it is. |
| Photo | 15 MB; JPEG, PNG or WebP | Scaled to at most 2000 pixels and saved again without its metadata (such as the place it was taken). Deleted as soon as it has been read. |
| Parts list | 5 MB, 5000 lines; CSV, TSV or .xlsx | Kept until you approve or reject the suggestion. |

- The type of a file is decided from its first bytes, not from its name.
- An attachment that is a link to a web page is never fetched.
- An upload nobody came back for is deleted after seven days.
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
   inventree-ai-assistant @ https://github.com/jumilandelapena/inventree-ai-assistant/releases/download/v0.3.0/inventree_ai_assistant-0.3.0-py3-none-any.whl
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
   **AI Search** is in the top bar.

It now runs on the mock backend. For real answers, add a Claude API key in the
plugin's settings, or set the `ANTHROPIC_API_KEY` environment variable for the
InvenTree server and worker.

If the panel shows "Failed to load module", the interface files were not
copied yet: run `invoke static` again and reload the page.

## Settings

All settings are under *Admin Center > Plugins > InvenTree AI Assistant*. The
same page shows which backend is in use and this month's calls, tokens and
cost.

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
- Each call is logged with its input, output and cached tokens, the request
  id, and the cost worked out from the price table.
- Requests use structured output, so the answer is always valid JSON of a
  known shape. A refused or cut-off answer is reported as an error, never
  shown as a suggestion.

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
  files.py       checks on PDFs, photos and spreadsheets (size, type, pages)
  tables.py      reads CSV, TSV and Excel into rows
  documents.py   uploads: who owns them, when they are deleted
  jobs.py        background jobs
  proposals.py   approve and reject, one "kind" per sort of change
  models.py      AIJob, AIProposal, AIUsageLog, AIEmbedding, AIDocument
  api/           REST endpoints under /plugin/inventree-ai/
  tests/         tests that run inside InvenTree
frontend/        React panel, search page, dashboard item, settings page,
                 Playwright tests
tests_pure/      tests with no Django
demo/            sample files for the features that read a file
```

## Remove

Deactivate the plugin in the Admin Center, remove its line from `plugins.txt`
and run `pip uninstall inventree-ai-assistant`. InvenTree keeps working. The
plugin's five tables (`inventree_ai_*`) stay in the database with their
history. To drop them, run this *before* uninstalling, while the plugin is
still active:

```bash
python InvenTree/manage.py migrate inventree_ai zero
```

## License

MIT. This is an independent project. It is not affiliated with or endorsed by
the InvenTree project or by Anthropic.
