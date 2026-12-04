"""Read from InvenTree what the advice features need.

Everything here is a plain read: sums of stock, open orders, the stock
history. The arithmetic on top of it lives in :mod:`inventree_ai.forecast` and
:mod:`inventree_ai.bomrules`, which know nothing about Django.

A person only gets advice from records they may view. What they may not view
is left out, and the result says so.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from django.db.models import Count as CountOf
from django.db.models import F, Sum

from . import bomrules, compat, config, forecast, records

# Stock history codes (InvenTree's StockHistoryCode) that take stock out.
REMOVED = 12
BUILT_IN = 57
SHIPPED = 60
SENT = 100
USE_EVENTS = (REMOVED, BUILT_IN, SHIPPED, SENT)
COUNTED = 10

# A copied old history row and the new row of the same action lie this close.
_TWIN = timedelta(seconds=2)

MAX_PLACES = 30


def can_view(user: Any, model_type: str) -> bool:
    """May this user view this kind of record?"""
    return compat.user_can(user, records.model_class(model_type), 'view')


def _days(key: str, default: int, least: int, most: int) -> int:
    try:
        value = int(float(config.get(key, default)))
    except (TypeError, ValueError):
        return default
    return min(max(value, least), most)


def policy() -> forecast.Policy:
    """The reorder policy from the plugin settings."""
    return forecast.Policy(
        window_days=_days('ADVICE_WINDOW_DAYS', 90, 7, 730),
        lead_days=_days('ADVICE_LEAD_DAYS', 14, 1, 365),
        safety_days=_days('ADVICE_SAFETY_DAYS', 7, 0, 180),
        cover_days=_days('ADVICE_COVER_DAYS', 30, 1, 365),
    )


def _number(value: Any) -> float:
    return float(value or 0)


# --- stock and open orders -----------------------------------------------------


def stock_by_part() -> dict[int, float]:
    """What is in stock of each part, by InvenTree's own meaning of "in stock"."""
    from stock.models import StockItem

    rows = (
        StockItem.objects.filter(StockItem.IN_STOCK_FILTER)
        .values('part')
        .annotate(total=Sum('quantity'))
    )
    return {row['part']: _number(row['total']) for row in rows}


def on_order() -> dict[int, forecast.Incoming]:
    """What open purchase orders will still bring of each part, and the first due date."""
    from order.models import PurchaseOrderLineItem

    lines = PurchaseOrderLineItem.objects.filter(
        order__status__in=compat.open_status_codes('purchase_order'),
        quantity__gt=F('received'),
        part__isnull=False,
    ).values_list(
        'part__part',
        'quantity',
        'received',
        'part__pack_quantity_native',
        'target_date',
        'order__target_date',
    )
    amounts: dict[int, float] = defaultdict(float)
    due: dict[int, date] = {}
    for part_id, quantity, received, pack, line_due, order_due in lines:
        amounts[part_id] += (_number(quantity) - _number(received)) * (_number(pack) or 1)
        when = line_due or order_due
        if when and (part_id not in due or when < due[part_id]):
            due[part_id] = when
    return {
        part_id: forecast.Incoming(quantity=amount, due=due.get(part_id))
        for part_id, amount in amounts.items()
    }


def build_demand() -> dict[int, float]:
    """What open build orders still have to take from stock, by part."""
    from build.models import BuildLine

    lines = BuildLine.objects.filter(
        build__status__in=compat.open_status_codes('build_order'),
        bom_item__consumable=False,
    ).values_list('bom_item__sub_part', 'quantity', 'consumed')
    needed: dict[int, float] = defaultdict(float)
    for part_id, quantity, consumed in lines:
        needed[part_id] += max(_number(quantity) - _number(consumed), 0)
    return needed


def sales_demand() -> dict[int, float]:
    """What open sales orders still have to ship, by part."""
    from order.models import SalesOrderLineItem

    lines = SalesOrderLineItem.objects.filter(
        order__status__in=compat.open_status_codes('sales_order'),
        quantity__gt=F('shipped'),
        part__isnull=False,
    ).values_list('part', 'quantity', 'shipped')
    needed: dict[int, float] = defaultdict(float)
    for part_id, quantity, shipped in lines:
        needed[part_id] += _number(quantity) - _number(shipped)
    return needed


def allocated_by_part() -> dict[int, float]:
    """Stock that is set aside for open build orders and sales orders, by part."""
    from build.models import BuildItem
    from order.models import SalesOrderAllocation

    held: dict[int, float] = defaultdict(float)
    builds = (
        BuildItem.objects.filter(
            build_line__build__status__in=compat.open_status_codes('build_order')
        )
        .values('stock_item__part')
        .annotate(total=Sum('quantity'))
    )
    for row in builds:
        if row['stock_item__part']:
            held[row['stock_item__part']] += _number(row['total'])
    sales = (
        SalesOrderAllocation.objects.filter(
            shipment__shipment_date=None,
            line__order__status__in=compat.open_status_codes('sales_order'),
        )
        .values('item__part')
        .annotate(total=Sum('quantity'))
    )
    for row in sales:
        if row['item__part']:
            held[row['item__part']] += _number(row['total'])
    return held


def lead_times() -> dict[int, int]:
    """The usual delivery time of each supplier in days, from completed orders."""
    from order.models import PurchaseOrder

    complete = compat.status_codes('purchase_order').get('complete')
    if complete is None:
        return {}
    done = PurchaseOrder.objects.filter(
        status=complete, issue_date__isnull=False, complete_date__isnull=False
    ).values_list('supplier', 'issue_date', 'complete_date')
    spans: dict[int, list[int]] = defaultdict(list)
    for supplier_id, issued, completed in done:
        if supplier_id:
            spans[supplier_id].append((completed - issued).days)
    usual = {supplier_id: forecast.typical_lead(days) for supplier_id, days in spans.items()}
    return {supplier_id: days for supplier_id, days in usual.items() if days}


def supplier_choice(part_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Where each part is bought: its primary supplier part, else the first one."""
    from company.models import SupplierPart
    from django.core.exceptions import FieldError

    found = SupplierPart.objects.filter(
        part__in=part_ids, active=True, supplier__isnull=False
    ).select_related('supplier')
    try:
        rows = list(found.order_by('part', '-primary', 'pk'))
    except FieldError:
        # InvenTree releases without a "primary" flag on supplier parts.
        rows = list(found.order_by('part', 'pk'))
    chosen: dict[int, dict[str, Any]] = {}
    for row in rows:
        if row.part_id in chosen or not getattr(row.supplier, 'active', True):
            continue
        chosen[row.part_id] = {
            'supplier_part': row.pk,
            'sku': row.SKU or '',
            'supplier_id': row.supplier_id,
            'supplier': row.supplier.name,
            'pack': _number(getattr(row, 'pack_quantity_native', 1)) or 1,
            'multiple': int(getattr(row, 'multiple', 1) or 1),
        }
    return chosen


# --- stock history -------------------------------------------------------------


def _start_of(day: date) -> datetime:
    from django.conf import settings
    from django.utils import timezone

    start = datetime.combine(day, time.min)
    return timezone.make_aware(start) if settings.USE_TZ else start


def _day(stamp: datetime) -> date:
    from django.utils import timezone

    return timezone.localtime(stamp).date() if timezone.is_aware(stamp) else stamp.date()


def _quantity_change(changes: Any) -> tuple[float, float] | None:
    """The quantity before and after, when a history row recorded a change of it."""
    pair = (changes or {}).get('quantity') if isinstance(changes, dict) else None
    if not isinstance(pair, (list, tuple)) or len(pair) != 2 or pair[0] is None:
        return None
    try:
        return float(pair[0]), float(pair[1] if pair[1] is not None else 0)
    except (TypeError, ValueError):
        return None


def _deltas(extra: Any) -> dict[str, Any]:
    deltas = (extra or {}).get('deltas') if isinstance(extra, dict) else None
    return deltas if isinstance(deltas, dict) else {}


def _positive(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


@dataclass
class History:
    """The stock history of a period, ready for the arithmetic."""

    counts: list[forecast.Count] = field(default_factory=list)
    moves: list[forecast.Move] = field(default_factory=list)
    # False when this InvenTree keeps no history the plugin can read.
    known: bool = True

    def used_by_part(self) -> dict[int, float]:
        """Everything that left stock in the period, by part."""
        used: dict[int, float] = defaultdict(float)
        for move in self.moves:
            used[move.part_id] += move.amount
        return used


def history(since: date) -> History:
    """Counts and stock that left since a day, read from InvenTree's audit log.

    Each row of the log belongs to one stock item. Its part is taken from the
    row itself, so the history of an item that was used up and deleted still
    counts. A dataset that was upgraded from an older InvenTree can hold an
    action twice, as the copied old row and as a new one. The copy is skipped.
    """
    try:
        from audit.models import AuditLogEntry
    except ImportError:
        return History(known=False)
    from django.contrib.contenttypes.models import ContentType
    from part.models import Part
    from stock.models import StockItem

    item_type = ContentType.objects.get_for_model(StockItem)
    part_type = ContentType.objects.get_for_model(Part).pk
    rows = list(
        AuditLogEntry.objects.filter(
            content_type=item_type,
            event_type__in=(*USE_EVENTS, COUNTED),
            timestamp__gte=_start_of(since),
        )
        .order_by('timestamp', 'pk')
        .values(
            'object_pk',
            'event_type',
            'timestamp',
            'changes',
            'additional_data',
            'parent_content_type_id',
            'parent_object_pk',
        )
    )

    # The time of every new-style row, to recognise the copied twin of it.
    fresh: dict[tuple[str, int], list[datetime]] = defaultdict(list)
    for row in rows:
        if 'tracking_id' not in (row['additional_data'] or {}):
            fresh[(row['object_pk'], row['event_type'])].append(row['timestamp'])

    def is_copy(row: dict[str, Any]) -> bool:
        if 'tracking_id' not in (row['additional_data'] or {}):
            return False
        return any(
            abs(stamp - row['timestamp']) <= _TWIN
            for stamp in fresh.get((row['object_pk'], row['event_type']), [])
        )

    rows = [row for row in rows if not is_copy(row)]
    item_ids = {int(row['object_pk']) for row in rows if str(row['object_pk']).isdigit()}
    items = {
        pk: (part_id, _number(quantity), path or '')
        for pk, part_id, quantity, path in StockItem.objects.filter(pk__in=item_ids).values_list(
            'pk', 'part', 'quantity', 'location__pathstring'
        )
    }

    found = History()
    part_ids: set[int] = set()
    pending: list[tuple[str, int, int, date, Any]] = []
    for row in rows:
        item_id = int(row['object_pk']) if str(row['object_pk']).isdigit() else 0
        part_id = 0
        if row['parent_content_type_id'] == part_type and str(row['parent_object_pk']).isdigit():
            part_id = int(row['parent_object_pk'])
        elif item_id in items:
            part_id = items[item_id][0]
        if not part_id:
            continue
        day = _day(row['timestamp'])
        change = _quantity_change(row['changes'])
        deltas = _deltas(row['additional_data'])
        if row['event_type'] == COUNTED:
            # Only a count that changed the quantity says what was on record.
            if change is not None and change[0] != change[1]:
                pending.append(('count', part_id, item_id, day, change))
                part_ids.add(part_id)
            continue
        amount = _positive(deltas.get('removed'))
        if amount is None and change is not None and change[0] > change[1]:
            amount = change[0] - change[1]
        if amount is None and row['event_type'] != REMOVED:
            # Built in or shipped: the item left as a whole.
            amount = _positive(deltas.get('quantity'))
            if amount is None and item_id in items:
                amount = _positive(items[item_id][1])
        if amount is None:
            continue
        pending.append(('move', part_id, item_id, day, (amount, row['event_type'] == REMOVED)))
        part_ids.add(part_id)

    names = dict(Part.objects.filter(pk__in=part_ids).values_list('pk', 'name'))
    for kind, part_id, item_id, day, data in pending:
        name = names.get(part_id)
        if name is None:
            continue
        if kind == 'count':
            found.counts.append(
                forecast.Count(
                    part_id=part_id,
                    name=name,
                    day=day,
                    before=data[0],
                    after=data[1],
                    item_id=item_id,
                    location=items[item_id][2] if item_id in items else '',
                )
            )
        else:
            found.moves.append(
                forecast.Move(
                    part_id=part_id,
                    name=name,
                    day=day,
                    amount=data[0],
                    manual=data[1],
                    item_id=item_id,
                )
            )
    return found


# --- reorder ---------------------------------------------------------------------


@dataclass
class ReorderData:
    """Everything the reorder advice is worked out from."""

    supplies: list[forecast.Supply]
    # Where each part is bought, by part id.
    sources: dict[int, dict[str, Any]]
    # What this person may not view and was therefore not counted.
    left_out: list[str]
    history_known: bool


def reorder_data(user: Any, on: date, rules: forecast.Policy) -> ReorderData:
    """Stock, demand, open orders and use of every part that is bought."""
    from part.models import Part

    parts = list(
        Part.objects.filter(active=True, purchaseable=True, is_template=False, virtual=False)
        .order_by('pk')
        .values_list('pk', 'name', 'minimum_stock')
    )
    stock = stock_by_part()
    left_out: list[str] = []
    needed: dict[int, float] = defaultdict(float)
    if can_view(user, 'build'):
        for part_id, amount in build_demand().items():
            needed[part_id] += amount
    else:
        left_out.append('Build orders: what they still need is not counted.')
    if can_view(user, 'salesorder'):
        for part_id, amount in sales_demand().items():
            needed[part_id] += amount
    else:
        left_out.append('Sales orders: what they still have to ship is not counted.')

    buying = can_view(user, 'purchaseorder')
    incoming = on_order() if buying else {}
    leads = lead_times() if buying else {}
    sources = supplier_choice([pk for pk, _name, _minimum in parts]) if buying else {}
    if not buying:
        left_out.append(
            'Purchase orders: nothing counts as on order, and no supplier or delivery '
            'time is known.'
        )

    past = history(on - timedelta(days=rules.window_days))
    used = past.used_by_part()
    supplies = []
    for part_id, name, minimum in parts:
        source = sources.get(part_id, {})
        supplies.append(
            forecast.Supply(
                part_id=part_id,
                name=name,
                on_hand=stock.get(part_id, 0),
                needed=needed.get(part_id, 0),
                on_order=incoming[part_id].quantity if part_id in incoming else 0,
                minimum=_number(minimum),
                used=used.get(part_id, 0),
                lead_days=leads.get(source.get('supplier_id', 0)),
                pack=source.get('pack', 1),
                multiple=source.get('multiple', 1),
            )
        )
    return ReorderData(
        supplies=supplies, sources=sources, left_out=left_out, history_known=past.known
    )


# --- build orders ----------------------------------------------------------------


@dataclass
class BuildData:
    """Everything the build risk is worked out from."""

    jobs: list[forecast.BuildJob]
    free: dict[int, float]
    incoming: dict[int, forecast.Incoming]
    left_out: list[str]
    # Lines on which a variant or a substitute may be used, by (build, part).
    flexible: set[tuple[int, int]]


def build_data(user: Any) -> BuildData:
    """Every open build order with its lines, free stock and open purchase orders."""
    from build.models import Build, BuildItem, BuildLine

    open_codes = compat.open_status_codes('build_order')
    builds = {
        build.pk: build
        for build in Build.objects.filter(status__in=open_codes).select_related('part')
    }
    lines = (
        BuildLine.objects.filter(build__in=builds, bom_item__consumable=False)
        .select_related('bom_item__sub_part')
        .annotate(ai_substitutes=CountOf('bom_item__substitutes', distinct=True))
        .order_by('build', 'pk')
    )
    # Summed on its own: joined to the substitutes it would count twice.
    set_aside = dict(
        BuildItem.objects.filter(build_line__build__in=builds)
        .values('build_line')
        .annotate(total=Sum('quantity'))
        .values_list('build_line', 'total')
    )
    needs: dict[int, list[forecast.Need]] = defaultdict(list)
    flexible: set[tuple[int, int]] = set()
    for line in lines:
        part = line.bom_item.sub_part
        if part is None or part.virtual:
            continue
        needs[line.build_id].append(
            forecast.Need(
                part_id=part.pk,
                name=part.name,
                required=max(_number(line.quantity) - _number(line.consumed), 0),
                allocated=_number(set_aside.get(line.pk)),
            )
        )
        if line.bom_item.allow_variants or line.ai_substitutes:
            flexible.add((line.build_id, part.pk))

    jobs = [
        forecast.BuildJob(
            build_id=build.pk,
            reference=build.reference,
            title=build.part.name if build.part else build.title,
            target=build.target_date,
            priority=int(build.priority or 0),
            needs=tuple(needs.get(build.pk, [])),
        )
        for build in builds.values()
    ]
    stock = stock_by_part()
    held = allocated_by_part()
    free = {part_id: amount - held.get(part_id, 0) for part_id, amount in stock.items()}
    left_out: list[str] = []
    if can_view(user, 'purchaseorder'):
        incoming = on_order()
    else:
        incoming = {}
        left_out.append('Purchase orders: nothing counts as on order.')
    return BuildData(jobs=jobs, free=free, incoming=incoming, left_out=left_out, flexible=flexible)


# --- bill of materials -------------------------------------------------------------


def bom_lines(part: Any) -> list[bomrules.Line]:
    """The lines of a part's bill of materials, with what the rules need to know."""
    from company.models import SupplierPart
    from part.models import BomItem

    if hasattr(part, 'get_bom_items'):
        items = part.get_bom_items()
    else:
        items = BomItem.objects.filter(part=part)
    items = list(items.select_related('sub_part').order_by('pk'))
    component_ids = [item.sub_part_id for item in items if item.sub_part_id]
    suppliers = dict(
        SupplierPart.objects.filter(part__in=component_ids, active=True)
        .values('part')
        .annotate(total=CountOf('pk'))
        .values_list('part', 'total')
    )
    lines = []
    for item in items:
        component = item.sub_part
        if component is None:
            continue
        lines.append(
            bomrules.Line(
                line_id=item.pk,
                part_id=component.pk,
                name=component.name,
                quantity=_number(item.quantity),
                reference=item.reference or '',
                units=component.units or '',
                active=bool(component.active),
                is_template=bool(component.is_template),
                allow_variants=bool(item.allow_variants),
                purchaseable=bool(component.purchaseable),
                assembly=bool(component.assembly),
                suppliers=int(suppliers.get(component.pk, 0)),
                consumable=bool(item.consumable),
                validated=bool(item.validated),
            )
        )
    return lines


# --- storage locations -------------------------------------------------------------


def _category_default(part: Any) -> int | None:
    """The default location of the part's category, or of the nearest parent that has one."""
    category = part.category
    while category is not None:
        if category.default_location_id:
            return category.default_location_id
        category = category.parent
    return None


def location_candidates(part: Any) -> list[dict[str, Any]]:
    """Places new stock of a part could go, with what each holds today.

    Structural locations are left out, since InvenTree does not allow stock in
    them. With many locations, the ones that have something to do with the
    part are kept.
    """
    from stock.models import StockItem, StockLocation

    in_stock = StockItem.objects.filter(StockItem.IN_STOCK_FILTER, location__isnull=False)
    held = dict(
        in_stock.filter(part=part)
        .values('location')
        .annotate(total=Sum('quantity'))
        .values_list('location', 'total')
    )
    alike: dict[int, int] = {}
    if part.category_id:
        alike = dict(
            in_stock.filter(part__category=part.category_id)
            .exclude(part=part)
            .values('location')
            .annotate(total=CountOf('part', distinct=True))
            .values_list('location', 'total')
        )
    filled = dict(
        in_stock.values('location').annotate(total=CountOf('pk')).values_list('location', 'total')
    )
    usual = _category_default(part)

    found = []
    locations = StockLocation.objects.filter(structural=False).select_related('location_type')
    for location in locations.order_by('pathstring'):
        entry = {
            'id': location.pk,
            'path': location.pathstring,
            'description': location.description or '',
            'type': location.location_type.name if location.location_type else '',
            'holds_this_part': forecast.rounded(_number(held.get(location.pk))),
            'same_category_parts': int(alike.get(location.pk, 0)),
            'stock_items': int(filled.get(location.pk, 0)),
            'category_default': location.pk == usual,
            'external': bool(getattr(location, 'external', False)),
            'current_default': location.pk == part.default_location_id,
        }
        found.append({key: value for key, value in entry.items() if value not in ('', 0, False)})

    if len(found) > MAX_PLACES:

        def weight(entry: dict[str, Any]) -> tuple[Any, ...]:
            return (
                -int(bool(entry.get('holds_this_part'))),
                -int(bool(entry.get('category_default') or entry.get('current_default'))),
                -int(entry.get('same_category_parts', 0)),
                -int(entry.get('stock_items', 0)),
                entry['path'],
            )

        found = sorted(sorted(found, key=weight)[:MAX_PLACES], key=lambda entry: entry['path'])
    return found
