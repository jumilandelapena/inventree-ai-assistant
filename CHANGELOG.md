# Changelog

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
