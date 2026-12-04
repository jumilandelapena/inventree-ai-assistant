"""Feature 11: ask for a figure or a breakdown in plain words and get a chart.

Works like :mod:`inventree_ai.features.stock_question`: the model fills in a
report form, the form is checked, and the database does the counting. The
numbers on the chart never come from the model.
"""

from __future__ import annotations

from typing import Any

from .. import queries, specs
from . import VIEW_PAGE, Feature
from .stock_question import check_entity, clean_params, may_ask, refuse, understand

MAX_TITLE = 80


def run(ctx: Any) -> dict[str, Any]:
    """Turn the question into a report form, check it, run it."""
    data, on, may_see, outcome = understand(ctx, 'report_spec')
    if not outcome['answerable']:
        return outcome
    try:
        report = specs.check_report(data.model_dump(), on)
    except specs.SpecError as exc:
        return refuse(outcome, f'The question could not be turned into a report. {exc.message}')
    if blocked := check_entity(report.entity, may_see):
        return refuse(outcome, blocked)

    outcome.update(queries.run_report(report, ctx.job.user, on))
    title = ' '.join(str(data.title or '').split())[:MAX_TITLE]
    outcome['title'] = title or outcome['measure']
    outcome['ran'] = specs.describe_report(report)
    outcome['form'] = specs.report_form(report)
    if not outcome['records']:
        outcome['message'] = 'No record matches this question, so there is nothing to count.'
    return outcome


FEATURE = Feature(
    key='stock_report',
    title='Ask for a report',
    description='Ask for a figure or a breakdown in plain words and get a chart.',
    setting='FEATURE_REPORTS',
    model_type='',
    access='part',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Report',
    clean_params=clean_params,
    allowed=may_ask,
)
