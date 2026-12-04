# Changelog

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
