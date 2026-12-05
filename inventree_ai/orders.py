"""Read orders and the catalogue for the order features (17 to 21).

The rules are in :mod:`inventree_ai.orderstate` and
:mod:`inventree_ai.matching`, which know nothing about Django. This module
turns InvenTree's records into the plain data those rules work on.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from django.db.models import Sum

from . import advice, compat, matching, orderstate
from .orderstate import PURCHASE, RETURN, SALES

# The kind of order behind each record type.
KINDS = {'purchaseorder': PURCHASE, 'salesorder': SALES, 'returnorder': RETURN}
PENDING_OUTCOME = 10
# The states of a return order in which its lines are still decided.
OPEN_RETURN = ('pending', 'in_progress', 'on_hold')


def _number(value: Any) -> float:
    return float(value or 0)


# --- the catalogue, for matching ---------------------------------------------------


def sources(supplier: Any) -> list[matching.Source]:
    """What this supplier sells us: its active supplier parts of active parts."""
    from company.models import SupplierPart

    rows = (
        SupplierPart.objects.filter(supplier=supplier, active=True, part__active=True)
        .order_by('pk')
        .values_list('pk', 'SKU', 'part_id', 'part__name', 'manufacturer_part__MPN')
    )
    return [
        matching.Source(
            supplier_part=pk, sku=sku or '', part_id=part_id, part_name=name, mpn=mpn or ''
        )
        for pk, sku, part_id, name, mpn in rows
    ]


def _items(parts: Any) -> list[matching.Item]:
    from company.models import ManufacturerPart

    rows = list(parts.order_by('pk').values_list('pk', 'name', 'IPN'))
    numbers: dict[int, list[str]] = defaultdict(list)
    for part_id, mpn in ManufacturerPart.objects.filter(
        part__in=[pk for pk, _name, _ipn in rows]
    ).values_list('part_id', 'MPN'):
        if mpn:
            numbers[part_id].append(mpn)
    return [
        matching.Item(part_id=pk, name=name, ipn=ipn or '', mpns=tuple(numbers.get(pk, ())))
        for pk, name, ipn in rows
    ]


def bought_items() -> list[matching.Item]:
    """The parts a supplier part can be made for: active and bought."""
    from part.models import Part

    return _items(Part.objects.filter(active=True, purchaseable=True, virtual=False))


def sold_items() -> list[matching.Item]:
    """The parts that can go on a sales order: active and sold."""
    from part.models import Part

    return _items(Part.objects.filter(active=True, salable=True))


def part_names(part_ids: Any) -> dict[int, str]:
    """The full name of each part, as InvenTree shows it."""
    from part.models import Part

    return {part.pk: part.full_name for part in Part.objects.filter(pk__in=list(part_ids))}


# --- a delivery against the lines of a purchase order ------------------------------


def ordered_lines(order: Any) -> list[matching.Ordered]:
    """The lines of a purchase order, as a packing slip is matched to them."""
    rows = order.lines.select_related('part__part', 'part__manufacturer_part').order_by('pk')
    lines = []
    for line in rows:
        source = line.part
        if source is None or source.part is None:
            # A line without a part cannot be booked into stock.
            continue
        maker = source.manufacturer_part
        lines.append(
            matching.Ordered(
                line_id=line.pk,
                sku=source.SKU or '',
                part_id=source.part_id,
                part_name=source.part.name,
                mpn=(maker.MPN or '') if maker else '',
                ipn=source.part.IPN or '',
                quantity=_number(line.quantity),
                received=_number(line.received),
            )
        )
    return lines


def destinations(line_ids: Any) -> dict[int, tuple[int, str]]:
    """Where each line of a purchase order goes when it is received: (id, name).

    InvenTree's own order: the line, then the order, then the default location
    of the part. A line with none of the three is not in the answer.
    """
    from order.models import PurchaseOrderLineItem

    rows = PurchaseOrderLineItem.objects.filter(pk__in=list(line_ids)).select_related(
        'destination', 'order__destination', 'part__part__default_location'
    )
    found = {}
    for line in rows:
        place = line.get_destination()
        if place is not None:
            found[line.pk] = (place.pk, place.pathstring or place.name)
    return found


# --- where an order stands -----------------------------------------------------------


def _purchase_lines(order: Any) -> list[orderstate.Line]:
    lines = []
    for line in order.lines.select_related('part__part').order_by('pk'):
        source = line.part
        name = source.part.full_name if source and source.part else '(no part)'
        if source and source.SKU:
            name = f'{name} ({source.SKU})'
        lines.append(
            orderstate.Line(
                line_id=line.pk,
                name=name,
                part_id=source.part_id if source else None,
                quantity=_number(line.quantity),
                done=_number(line.received),
                due=line.target_date,
            )
        )
    return lines


def _sales_lines(order: Any, stock_known: bool) -> list[orderstate.Line]:
    from order.models import SalesOrderAllocation

    held = {
        row['line']: _number(row['total'])
        for row in SalesOrderAllocation.objects.filter(
            line__order=order, shipment__shipment_date__isnull=True
        )
        .values('line')
        .annotate(total=Sum('quantity'))
    }
    free: dict[int, float] = {}
    if stock_known:
        stock, taken = advice.stock_by_part(), advice.allocated_by_part()
        free = {part: max(amount - taken.get(part, 0), 0) for part, amount in stock.items()}
    lines = []
    for line in order.lines.select_related('part').order_by('pk'):
        quantity, shipped = _number(line.quantity), _number(line.shipped)
        allocated = held.get(line.pk, 0)
        # Two lines for the same part cannot both count on the same free stock.
        loose = max(quantity - shipped - allocated, 0)
        on_hand = free.get(line.part_id, 0) if line.part_id else 0
        if line.part_id in free:
            free[line.part_id] = max(on_hand - loose, 0)
        lines.append(
            orderstate.Line(
                line_id=line.pk,
                name=line.part.full_name if line.part else '(no part)',
                part_id=line.part_id,
                quantity=quantity,
                done=shipped,
                due=line.target_date,
                allocated=allocated,
                free=on_hand,
            )
        )
    return lines


def outcome_names() -> dict[int, str]:
    """Number -> name of what can be decided for a returned item."""
    return {value: name for name, value in compat.return_outcomes().items()}


def item_name(item: Any) -> str:
    """A stock item in a few words: its part, and its serial number if it has one."""
    name = item.part.full_name if item and item.part else '(no item)'
    serial = str(getattr(item, 'serial', '') or '').strip()
    return f'{name} (serial {serial})' if serial else name


def _return_lines(order: Any) -> list[orderstate.Line]:
    names = outcome_names()
    return [
        orderstate.Line(
            line_id=line.pk,
            name=item_name(line.item),
            part_id=line.item.part_id if line.item else None,
            quantity=_number(line.quantity) or 1,
            done=1 if line.received_date else 0,
            outcome=names.get(int(line.outcome or 0), ''),
        )
        for line in order.lines.select_related('item__part').order_by('pk')
    ]


def order_state(model_type: str, order: Any, *, stock_known: bool = True) -> orderstate.Order:
    """An order as the rules in :mod:`inventree_ai.orderstate` need it."""
    kind = KINDS[model_type]
    if kind == PURCHASE:
        partner, lines, completed = order.supplier, _purchase_lines(order), order.complete_date
    elif kind == SALES:
        partner, completed = order.customer, order.shipment_date
        lines = _sales_lines(order, stock_known)
    else:
        partner, lines, completed = order.customer, _return_lines(order), order.complete_date
    waiting = 0
    if kind == SALES:
        waiting = order.shipments.filter(shipment_date__isnull=True, allocations__isnull=False)
        waiting = waiting.distinct().count()
    return orderstate.Order(
        kind=kind,
        reference=order.reference,
        status=compat.order_status_name(kind, order.status),
        partner=partner.name if partner else '',
        created=order.creation_date,
        issued=order.issue_date,
        target=order.target_date,
        completed=completed,
        lines=tuple(lines),
        pending_shipments=waiting,
        stock_known=stock_known,
    )
