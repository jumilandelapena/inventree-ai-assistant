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

Version 0.1.0 is the foundation plus the first feature.

- **Description and keywords for a part.** Open a part, go to the *AI
  Assistant* panel and press *Suggest*. The assistant reads what InvenTree
  knows about the part (name, category, parameters, supplier and manufacturer
  part numbers) and proposes a clearer description and search keywords. You
  can edit the text, then approve or reject it.

Everything else a feature needs is already in place and tested:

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
| **0.1.0** (this release) | Foundation | Part description and keywords |
| 0.2.0 | Parts | Auto-categorise, parameter suggestions, duplicate finder, alternative parts, semantic search |
| 0.3.0 | Documents | Datasheet reader, photo to part, messy BOM import |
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
   the person who approved.
2. **Every model call is a background job.** InvenTree's web client gives up
   on a request after five seconds. The API only queues a job; InvenTree's
   worker runs it; the panel polls until it is done. A job runs exactly once.
3. **Permissions first.** To ask for a suggestion or decide one, a user needs
   InvenTree's *change* role on that kind of record. Users with only the
   *view* role see the panel but cannot use it. Without the view role there
   is no panel.
4. **Mock by default.** With no API key, a built-in mock answers from simple
   rules. It is free, needs no network, gives the same answer for the same
   input, and passes the same schema checks as the real model. Every test and
   screenshot in this repository runs on it.
5. **Switches.** One master switch, one switch per feature, and a monthly
   budget in US dollars. When the budget is reached, model calls stop with a
   clear message. The mock is never blocked.
6. **Record data is treated as data.** Text read from the inventory goes to
   the model inside a marked block, with an instruction never to follow
   anything inside it. The answer must match a strict JSON schema before the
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

## Install

You need InvenTree **1.7 or newer** with plugins enabled.

1. In InvenTree, open *Admin Center > Plugin Settings* and enable **URL
   integration**, **App integration** and **Interface integration**.
2. Add this line to your `plugins.txt` and install it:

   ```
   inventree-ai-assistant @ https://github.com/jumilandelapena/inventree-ai-assistant/releases/download/v0.1.0/inventree_ai_assistant-0.1.0-py3-none-any.whl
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

5. Open any part. The **AI Assistant** panel is in the list on the left.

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
| Feature: description and keywords | on | Switch for the part description feature. |

## Cost and privacy

- Nothing is sent anywhere until a user presses a button, and nothing at all
  on the mock backend.
- On the Claude backend, a call sends the facts of the one record the user is
  looking at. For a part that is its name, description, keywords, category,
  units, parameters, notes, and supplier and manufacturer part numbers.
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
  jobs.py        background jobs
  proposals.py   approve and reject
  models.py      AIJob, AIProposal, AIUsageLog
  api/           REST endpoints under /plugin/inventree-ai/
  tests/         tests that run inside InvenTree
frontend/        React panel, dashboard item, settings page, Playwright tests
tests_pure/      tests with no Django
```

## Remove

Deactivate the plugin in the Admin Center, remove its line from `plugins.txt`
and run `pip uninstall inventree-ai-assistant`. InvenTree keeps working. The
plugin's three tables (`inventree_ai_*`) stay in the database with their
history. To drop them, run this *before* uninstalling, while the plugin is
still active:

```bash
python InvenTree/manage.py migrate inventree_ai zero
```

## License

MIT. This is an independent project. It is not affiliated with or endorsed by
the InvenTree project or by Anthropic.
