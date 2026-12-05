"""Feature 23: the history of a record, told from its audit log.

It lives on the panel of a part, a stock item, an order and a build order.
The entries are read by :mod:`inventree_ai.auditlog`, by the same rules as
InvenTree's own audit API: nobody is told about a change they may not see.
What the log shows is worked out by :func:`inventree_ai.history.story`. The
model gets those points and tells them as a short story. Its numbers and dates
are checked like those of the advice features.
"""

from __future__ import annotations

from typing import Any

from .. import auditlog, history, queries
from ..forecast import LOW
from . import VIEW_ADVICE, Feature
from .advising import explain, finding, result, totals

# Points of one record that are sent to the model and shown.
MAX_POINTS = 12
# The story may be longer than the summary of an advice feature.
STORY_LIMIT = 700

WHAT = {
    'part': 'part',
    'stockitem': 'stock item',
    'purchaseorder': 'purchase order',
    'salesorder': 'sales order',
    'returnorder': 'return order',
    'build': 'build order',
}

BASIS = [
    "Everything here is counted from InvenTree's audit log: one entry per change, with "
    'the old and the new value of each field.',
    'Entries of things that hang on the record are counted too: the lines of an order, '
    'the stock items of a part.',
    'A link to another record is counted as changed, and its values are not shown.',
    'Bookkeeping fields of InvenTree itself are skipped.',
    f'A pause is named from {history.QUIET_DAYS} days on.',
]


def _fact(point: history.Point) -> dict[str, Any]:
    """One point as the model gets it."""
    return {
        'key': point.key,
        'title': point.title,
        'level': point.level,
        'codes': [point.code],
        'statement': point.reason,
        'details': [f'{label}: {words}' for label, words in point.items],
        **point.figures,
    }


def run(ctx: Any) -> dict[str, Any]:
    """Read the log of the record and have its history told."""
    record = ctx.instance
    what = WHAT[ctx.job.model_type]
    entries, total, hidden = auditlog.read(record, ctx.job.user)
    on = queries.today()
    told = history.story(entries, on, what)
    listed = told.points[:MAX_POINTS]
    facts = {
        'today': on.isoformat(),
        'record': {'kind': what, 'name': str(record)[:120], 'headline': told.headline},
        'totals': totals(told.points, listed, entries=told.entries),
        'findings': [_fact(point) for point in listed],
    }
    summary, notes, dropped = explain(ctx, 'history_notes', facts, summary_limit=STORY_LIMIT)
    basis = list(BASIS) if entries else []
    if total > len(entries):
        basis.append(
            f'The log of this {what} has {total} entries. Only the latest {len(entries)} were read.'
        )
    return result(
        headline=told.headline,
        summary=summary,
        findings=[
            finding(
                key=point.key,
                level=point.level,
                title=point.title,
                reason=point.reason,
                note=notes.get(point.key, ''),
                items=[
                    {'label': label, 'link': None, 'level': LOW, 'text': words}
                    for label, words in point.items
                ],
            )
            for point in listed
        ],
        found=len(told.points),
        checked=told.entries,
        basis=basis,
        left_out=(
            [
                f'{hidden} entries about kinds of record you may not view, such as its '
                'lines or its stock.'
            ]
            if hidden
            else []
        ),
        dropped=dropped,
        figures=[[label, value] for label, value in told.figures],
    )


def _feature(model_type: str) -> Feature:
    what = WHAT[model_type]
    return Feature(
        key=f'history_{model_type}',
        title='History in words',
        description=(
            f'Tells what happened to this {what} from its audit log: who changed what, and when.'
        ),
        setting='FEATURE_HISTORY',
        model_type=model_type,
        permission='view',
        run=run,
        view=VIEW_ADVICE,
        action='Tell',
    )


FEATURES = tuple(_feature(model_type) for model_type in WHAT)
