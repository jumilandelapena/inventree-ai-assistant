"""Read the week in operations for the digest (feature 22).

The rules are in :mod:`inventree_ai.digest`, which knows nothing about
Django. This module counts InvenTree's records into the plain numbers the
rules work on, and only counts what the person may view.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from . import advice, compat, digest, proposals, records
from .models import AIProposal
from .orders import PENDING_OUTCOME

# (area, record type, name of its statuses, field of the completion date,
# where the name shown beside an order comes from).
AREAS = (
    (digest.PURCHASE, 'purchaseorder', 'purchase_order', 'complete_date', 'supplier__name'),
    (digest.SALES, 'salesorder', 'sales_order', 'shipment_date', 'customer__name'),
    (digest.BUILD, 'build', 'build_order', 'completion_date', 'part__name'),
    (digest.RETURN, 'returnorder', 'return_order', 'complete_date', 'customer__name'),
)
WHAT = {
    digest.PURCHASE: 'Purchase orders',
    digest.SALES: 'Sales orders',
    digest.BUILD: 'Build orders',
    digest.RETURN: 'Return orders',
}
# Suggestions that are looked at to count the ones a person can decide.
MAX_PROPOSALS = 500


def viewable(user: Any) -> list[str]:
    """The areas this person may view."""
    return [area for area, model_type, *_rest in AREAS if advice.can_view(user, model_type)]


def _area(area: str, model_type: str, statuses: str, done: str, name: str, on: date, period: int):
    model = records.model_class(model_type)
    open_orders = model.objects.filter(status__in=compat.open_status_codes(statuses))
    since = on - timedelta(days=period)
    late = open_orders.filter(target_date__lt=on).order_by('target_date', 'pk')
    return digest.Area(
        key=area,
        open=open_orders.count(),
        created=model.objects.filter(creation_date__gte=since).count(),
        completed=model.objects.filter(**{f'{done}__gte': since}).count(),
        late=tuple(
            digest.Late(reference=reference, record_id=pk, name=partner or '', target=target)
            for pk, reference, partner, target in late.values_list(
                'pk', 'reference', name, 'target_date'
            )[: digest.MAX_ITEMS]
        ),
        late_count=late.count(),
        due_soon=open_orders.filter(
            target_date__gte=on, target_date__lte=on + timedelta(days=period)
        ).count(),
    )


def _returns() -> tuple[int, int]:
    """(returned items that are back with no outcome, the open return orders they are on)."""
    from order.models import ReturnOrderLineItem

    waiting = ReturnOrderLineItem.objects.filter(
        order__status__in=compat.open_status_codes('return_order'),
        received_date__isnull=False,
        outcome=PENDING_OUTCOME,
    )
    return waiting.count(), waiting.values('order').distinct().count()


def _proposals(user: Any) -> tuple[int, date | None]:
    """(suggestions this person can decide, the day the oldest was made)."""
    pending = AIProposal.objects.filter(status=AIProposal.Status.PENDING).order_by('created')
    mine = [item for item in pending[:MAX_PROPOSALS] if proposals.can_decide(user, item)]
    return len(mine), (mine[0].created.date() if mine else None)


def _low() -> tuple[list[digest.Low], int]:
    """Active parts with a minimum stock and less than that in stock, the emptiest first."""
    from part.models import Part

    stock = advice.stock_by_part()
    found = [
        digest.Low(part_id=pk, name=name, stock=stock.get(pk, 0), minimum=float(minimum))
        for pk, name, minimum in Part.objects.filter(
            active=True, virtual=False, minimum_stock__gt=0
        ).values_list('pk', 'name', 'minimum_stock')
        if stock.get(pk, 0) < float(minimum)
    ]
    found.sort(key=lambda part: (part.stock / part.minimum, part.name))
    return found[: digest.MAX_ITEMS], len(found)


def week(user: Any, on: date, period: int = 7) -> tuple[digest.Week, list[str]]:
    """(the week as this person may see it, what was left out because they may not)."""
    areas, left_out = [], []
    for area, model_type, statuses, done, name in AREAS:
        if advice.can_view(user, model_type):
            areas.append(_area(area, model_type, statuses, done, name, on, period))
        else:
            left_out.append(f'{WHAT[area]}.')
    waiting, orders = _returns() if advice.can_view(user, 'returnorder') else (0, 0)
    mine, oldest = _proposals(user)
    low: list[digest.Low] = []
    low_count = 0
    if advice.can_view(user, 'part') and advice.can_view(user, 'stockitem'):
        low, low_count = _low()
    else:
        left_out.append('Stock levels: parts below their minimum are not counted.')
    return (
        digest.Week(
            today=on,
            days=period,
            areas=tuple(areas),
            returns_waiting=waiting,
            return_orders=orders,
            proposals_waiting=mine,
            oldest_proposal=oldest,
            low=tuple(low),
            low_count=low_count,
        ),
        left_out,
    )
