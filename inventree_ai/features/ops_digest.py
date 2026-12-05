"""Feature 22: the week in operations.

It is the first check on the AI Advisor page, and once a week a notification
points the people of one group to it (see :mod:`inventree_ai.notify`). What
is late, what is due and what waits for a decision is counted by
:mod:`inventree_ai.operations` and put in order by
:func:`inventree_ai.digest.digest`. The model gets those points and says what
to deal with first. Its numbers are checked like those of the advice features.
"""

from __future__ import annotations

from typing import Any

from .. import digest, operations, queries
from ..forecast import days
from . import VIEW_PAGE, Feature
from .advising import explain, finding, result, totals

PERIOD = 7

BASIS = [
    'An order is late when it is open and its target date has passed. An order without '
    'a target date is never late.',
    f'"Due soon" means a target date within the next {days(PERIOD)}. "Created" and '
    f'"completed" look at the last {days(PERIOD)}.',
    'A returned item waits for a decision when it is back and has no outcome yet.',
    'Only suggestions of the assistant that you may decide are counted.',
    'A part is below minimum when its stock in all locations is less than the minimum '
    'stock set on the part.',
    'Only what you may view is counted, so two people can see different numbers.',
]


def may_view(user: Any) -> bool:
    """The digest has something to say to whoever may view one kind of order."""
    return bool(operations.viewable(user))


def _fact(point: digest.Point) -> dict[str, Any]:
    """One point as the model gets it."""
    return {
        'key': point.key,
        'title': point.title,
        'level': point.level,
        'codes': [point.code],
        'area': point.area,
        'statement': point.reason,
        'named': [f'{item.label}: {item.text}' for item in point.items],
        **point.figures,
    }


def build(user: Any) -> tuple[digest.Digest, list[str]]:
    """The digest as this person may see it, and what was left out."""
    week, left_out = operations.week(user, queries.today(), PERIOD)
    return digest.digest(week), left_out


def run(ctx: Any) -> dict[str, Any]:
    """Count the week and have it put into words."""
    told, left_out = build(ctx.job.user)
    facts = {
        'today': queries.today().isoformat(),
        'week': {'headline': told.headline, 'days': PERIOD},
        'totals': totals(told.points, told.points, need_attention=told.attention),
        'findings': [_fact(point) for point in told.points],
    }
    summary, notes, dropped = explain(ctx, 'digest_notes', facts)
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
                    {
                        'label': item.label,
                        'link': {'model': item.model, 'pk': item.record_id},
                        'level': point.level,
                        'text': item.text,
                    }
                    for item in point.items
                ],
            )
            for point in told.points
        ],
        found=len(told.points),
        checked=len(told.points),
        basis=BASIS,
        left_out=left_out,
        dropped=dropped,
        figures=[[label, value] for label, value in told.figures],
    )


FEATURE = Feature(
    key='ops_digest',
    title='This week',
    description=(
        'What is late, what is due soon and what waits for a decision, across '
        'purchasing, sales, builds and returns.'
    ),
    setting='FEATURE_DIGEST',
    model_type='',
    access='purchaseorder',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Check',
    allowed=may_view,
)
