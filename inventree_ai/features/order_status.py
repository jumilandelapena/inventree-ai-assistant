"""Feature 19: where an order stands, in a few sentences.

It lives on the panel of a purchase order, a sales order and a return order.
What is true about the order is worked out by
:func:`inventree_ai.orderstate.describe`. The model gets those points and
writes the paragraph and one next step for each. Its numbers are checked like
those of the advice features.
"""

from __future__ import annotations

from typing import Any

from .. import advice, orders, orderstate, queries
from ..forecast import days
from ..orderstate import PURCHASE, RETURN, SALES
from . import VIEW_ADVICE, Feature
from .advising import explain, finding, result, totals

# Points of one order that are sent to the model and shown.
MAX_POINTS = 12
# A draft is called old after this many days, and a date near within this many.
STALE_DAYS = 7
SOON_DAYS = 3

_COMMON = (
    f'A draft is called old after {days(STALE_DAYS)}. A target date is called near when '
    f'it is {days(SOON_DAYS)} away or less.'
)
BASIS = {
    PURCHASE: [
        'A line is done when the quantity received reaches the quantity ordered.',
        'A line is late when its own date, or else the target date of the order, has '
        'passed and it is not received in full. A line of a draft is never late.',
        _COMMON,
    ],
    SALES: [
        'A line is done when the quantity shipped reaches the quantity ordered.',
        'What is still to ship is compared with what is set aside for shipments that '
        'have not left, and then with the stock of the part that no order has claimed.',
        'Two lines for the same part do not count on the same free stock.',
        _COMMON,
    ],
    RETURN: [
        'A line is done when the item is back and an outcome is set for it.',
        'An item is "awaited" until a date of receipt is entered on its line.',
        _COMMON,
    ],
}


def _fact(point: orderstate.Point) -> dict[str, Any]:
    """One point as the model gets it."""
    return {
        'key': point.key,
        'title': point.title,
        'level': point.level,
        'codes': [point.code],
        'statement': point.reason,
        **point.figures,
    }


def run(ctx: Any) -> dict[str, Any]:
    """Work out where the order stands and have it put into words."""
    order = ctx.instance
    model_type = ctx.job.model_type
    kind = orders.KINDS[model_type]
    stock_known = kind != SALES or advice.can_view(ctx.job.user, 'stockitem')
    on = queries.today()
    state = orderstate.describe(
        orders.order_state(model_type, order, stock_known=stock_known),
        on,
        stale_days=STALE_DAYS,
        soon_days=SOON_DAYS,
    )
    listed = state.points[:MAX_POINTS]
    facts = {
        'today': on.isoformat(),
        'order': {
            'kind': kind,
            'reference': order.reference,
            'headline': state.headline,
            'lines': state.lines,
            'lines_done': state.lines_done,
        },
        'totals': totals(state.points, listed),
        'findings': [_fact(point) for point in listed],
    }
    summary, notes, dropped = explain(ctx, 'order_status_notes', facts)
    return result(
        headline=state.headline,
        summary=summary,
        findings=[
            finding(
                key=point.key,
                level=point.level,
                title=point.title,
                reason=point.reason,
                note=notes.get(point.key, ''),
                link=('part', point.part_id) if point.part_id else None,
            )
            for point in listed
        ],
        found=len(state.points),
        checked=state.lines,
        basis=BASIS[kind] if state.open else [],
        left_out=(
            []
            if stock_known
            else [
                'Stock levels, because you may not view stock: a line that stock cannot '
                'cover is not marked as short.'
            ]
        ),
        dropped=dropped,
        level=state.level,
        figures=[[label, value] for label, value in state.figures],
    )


def _feature(model_type: str, what: str) -> Feature:
    return Feature(
        key=f'order_status_{model_type}',
        title='Where it stands',
        description=(
            f'Says in a few sentences where this {what} stands, what holds it up and '
            'what to do next.'
        ),
        setting='FEATURE_ORDER_STATUS',
        model_type=model_type,
        permission='view',
        run=run,
        view=VIEW_ADVICE,
        action='Explain',
    )


FEATURES = (
    _feature('purchaseorder', 'purchase order'),
    _feature('salesorder', 'sales order'),
    _feature('returnorder', 'return order'),
)
