"""Feature 14: counts and removals that do not fit the history of their part.

The rules are in :func:`inventree_ai.forecast.find_anomalies`. They find the
odd ones out. The model says what each may mean and what is worth checking.
Nothing is proposed: a count that was off needs a person at the shelf.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from .. import advice, forecast, queries
from ..forecast import days, n
from . import VIEW_PAGE, Feature
from .advising import MAX_LISTED, explain, finding, result, totals, urgent

# How each figure of a finding is labelled, and in which order they are shown.
_LABELS = (
    ('on_record', 'On record'),
    ('counted', 'Counted'),
    ('difference', 'Difference'),
    ('counts_short', 'Counts short'),
    ('units_missing', 'Missing'),
    ('removed', 'Removed'),
    ('usual_removal', 'Usual removal'),
    ('use_per_day_now', 'Use a day now'),
    ('use_per_day_before', 'Use a day before'),
    ('last_use', 'Last use'),
    ('last_count', 'Last count'),
    ('day', 'Date'),
)


def may_view_stock(user: Any) -> bool:
    """The check reads the history of stock items."""
    return advice.can_view(user, 'stockitem') and advice.can_view(user, 'part')


def _basis(rules: forecast.Rules) -> list[str]:
    return [
        f'The stock history of the last {days(rules.window_days)} is looked at.',
        f'A count is listed when it differed from the quantity on record by '
        f'{round(rules.gap_share * 100)}% or more. {rules.repeat} counts of one part that '
        'came up short are listed as a pattern, however small each was.',
        f'A removal by hand is listed when it is {n(rules.odd_factor)} times the usual '
        f'removal of its part, once there are {rules.odd_history} earlier ones to compare.',
        f'Use is listed when the last {days(rules.recent_days)} show {n(rules.shift_factor)} '
        'times the use before, or none at all.',
        'Each rule gives at most one finding per part.',
    ]


def _fact(item: forecast.Anomaly) -> dict[str, Any]:
    """One finding as the model gets it."""
    return {
        'key': item.key,
        'title': item.name,
        'level': item.level,
        'codes': [item.kind],
        'kind': item.kind,
        'statement': item.reason,
        **item.figures,
    }


def _shown(item: forecast.Anomaly, note: str) -> dict[str, Any]:
    figures = []
    for key, label in _LABELS:
        if key in item.figures:
            value = item.figures[key]
            figures.append((label, value if isinstance(value, str) else n(value)))
    return finding(
        key=item.key,
        level=item.level,
        title=item.name,
        reason=item.reason,
        note=note,
        link=('part', item.part_id),
        figures=figures,
    )


def run(ctx: Any) -> dict[str, Any]:
    """Find what does not fit and have it explained."""
    on = queries.today()
    rules = forecast.Rules()
    past = advice.history(on - timedelta(days=rules.window_days))
    if not past.known:
        return result(
            headline='This InvenTree keeps no stock history the plugin can read.',
            summary='',
            findings=[],
            found=0,
            checked=0,
        )
    found = forecast.find_anomalies(past.counts, past.moves, on, rules)
    listed = found[:MAX_LISTED]
    events = len(past.counts) + len(past.moves)
    facts = {
        'today': on.isoformat(),
        'settings': {'history_days': rules.window_days, 'recent_days': rules.recent_days},
        'totals': totals(found, listed, events_checked=events),
        'findings': [_fact(item) for item in listed],
    }
    summary, notes, dropped = explain(ctx, 'anomaly_notes', facts)
    if not found:
        headline = f'Nothing unusual in the last {days(rules.window_days)} of stock history.'
    else:
        serious = urgent(found)
        word = 'finding' if len(found) == 1 else 'findings'
        headline = f'{len(found)} {word} in the last {days(rules.window_days)} of stock history'
        headline += f', {serious} of them serious.' if serious else '.'
    return result(
        headline=headline,
        summary=summary,
        findings=[_shown(item, notes.get(item.key, '')) for item in listed],
        found=len(found),
        checked=events,
        basis=_basis(rules),
        dropped=dropped,
    )


FEATURE = Feature(
    key='stock_anomalies',
    title='Stock that does not add up',
    description='Counts and removals that do not fit the history of their part.',
    setting='FEATURE_ANOMALIES',
    model_type='',
    access='stockitem',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Check',
    allowed=may_view_stock,
)
