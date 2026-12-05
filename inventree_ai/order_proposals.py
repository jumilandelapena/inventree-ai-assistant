"""The proposal kinds of the order features (17, 18, 20 and 21).

They are written apart from :mod:`inventree_ai.proposals` only to keep that
file readable. It imports this module at its end and adds :data:`KINDS` to its
own, so everything here goes through the same approve and reject code.
"""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import PermissionDenied, ValidationError

from . import compat, matching, orders
from . import proposals as base
from .forecast import n

Payload = dict[str, Any]
Row = base.Row

# --- supplier_part.create: items of a quote that the supplier does not sell us yet ---

MAX_ITEMS = 50
NAME_LIMIT = 100
CODE_LIMIT = 100


def _clean_supplier_parts(payload: Any) -> Payload:
    items = payload.get('items') if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        raise base._fail('Expected the items to add.')
    if len(items) > MAX_ITEMS:
        raise base._fail(f'At most {MAX_ITEMS} items.')
    cleaned = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise base._fail('Each item must be an object.')
        sku = base._text(item.get('sku'), 'sku', CODE_LIMIT, required=True)
        key = matching.code(sku)
        if not key:
            raise base._fail('An order code needs a letter or a digit.', 'sku')
        if key in seen:
            raise base._fail('The same order code is listed twice.')
        seen.add(key)
        part = base._positive_id(item['part'], 'part') if item.get('part') else 0
        cleaned.append(
            {
                'sku': sku,
                'mpn': base._text(item.get('mpn', ''), 'mpn', CODE_LIMIT),
                'description': base._text(
                    item.get('description', ''), 'description', base.DESCRIPTION_LIMIT
                ),
                # An existing part, or 0 when the part is made new.
                'part': part,
                # The name of the new part. Empty for an existing one.
                'name': ''
                if part
                else base._text(item.get('name'), 'name', NAME_LIMIT, required=True),
                'note': base._text(item.get('note', ''), 'note', base.NOTE_LIMIT),
            }
        )
    return {'items': cleaned}


def _item_key(index: int) -> str:
    """Rows are told apart by their place in the list: an order code can be long."""
    return f'item-{index}'


def _rows_supplier_parts(payload: Payload, current: Payload) -> list[Row]:
    items = payload.get('items') or []
    names = orders.part_names(item['part'] for item in items if item['part'])
    rows = []
    for index, item in enumerate(items):
        if item['part']:
            name = names.get(item['part'])
            rows.append(
                Row(
                    key=_item_key(index),
                    label=item['sku'],
                    current=None,
                    proposed=f'Supplier part of {name}' if name else '(this part no longer exists)',
                    note=item.get('note', ''),
                    optional=len(items) > 1,
                )
            )
        else:
            rows.append(
                Row(
                    key=_item_key(index),
                    label=f'{item["sku"]} (new part)',
                    current=None,
                    proposed=item['name'],
                    editable=True,
                    limit=NAME_LIMIT,
                    note=item.get('note', ''),
                    optional=len(items) > 1,
                )
            )
    return rows


def _revise_supplier_parts(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    items = {_item_key(index): item for index, item in enumerate(payload.get('items') or [])}
    base._unknown_rows(set(values) | skip, set(items))
    if any(items[key]['part'] for key in values):
        raise base._fail('Only the name of a new part can be edited here.', 'values')
    kept = [
        {**item, 'name': values.get(key, item['name'])}
        for key, item in items.items()
        if key not in skip
    ]
    base._some_left(kept)
    return {'items': kept}


def _apply_supplier_parts(supplier: Any, data: Payload, request: Any, current: Payload) -> Payload:
    """Create the supplier parts, and first the parts that do not exist yet."""
    from company.models import SupplierPart
    from company.serializers import SupplierPartSerializer
    from part.models import Part
    from part.serializers import PartSerializer

    if not supplier.is_supplier:
        raise base._fail('This company is not marked as a supplier.', 'supplier')
    context = {'request': request}
    new_parts: list[int] = []
    made: list[int] = []
    for item in data['items']:
        label = item['sku']
        if SupplierPart.objects.filter(supplier=supplier, SKU__iexact=item['sku']).exists():
            raise ValidationError(
                {label: ['This supplier already has a part with this order code. Leave it out.']}
            )
        part_id = item['part']
        if not part_id and not compat.user_can(request.user, Part, 'add'):
            raise PermissionDenied(
                'You do not have permission to add parts. Leave the new parts out, or '
                'ask someone who may add parts to approve this.'
            )
        try:
            if not part_id:
                part = PartSerializer(
                    data={
                        'name': item['name'],
                        'description': item['description'],
                        'purchaseable': True,
                        'component': True,
                        'active': True,
                    },
                    context=context,
                )
                part.is_valid(raise_exception=True)
                part_id = part.save().pk
                new_parts.append(part_id)
            source = SupplierPartSerializer(
                data={
                    'part': part_id,
                    'supplier': supplier.pk,
                    'SKU': item['sku'],
                    'description': item['description'],
                    'note': f'MPN {item["mpn"]}'[:100] if item['mpn'] else '',
                },
                context=context,
            )
            source.is_valid(raise_exception=True)
            made.append(source.save().pk)
        except (ValidationError, DjangoValidationError) as exc:
            # Name the item, so the person knows which one to fix or leave out.
            raise ValidationError({label: base._messages(exc)}) from exc
    return {'supplier_parts': made, 'parts': new_parts}


# --- sales_order.create: a draft sales order for one customer --------------------

SALES_DESCRIPTION = 'Drafted from a customer message by the AI assistant'


def _clean_sales_order(payload: Any) -> Payload:
    lines = payload.get('lines') if isinstance(payload, dict) else None
    if not isinstance(lines, list) or not lines:
        raise base._fail('Expected the lines of the order.')
    if len(lines) > base.MAX_ORDER_LINES:
        raise base._fail(f'At most {base.MAX_ORDER_LINES} lines.')
    cleaned = []
    seen: set[int] = set()
    for line in lines:
        if not isinstance(line, dict):
            raise base._fail('Each line must be an object.')
        part = base._positive_id(line.get('part'), 'part')
        if part in seen:
            raise base._fail('The same part is on two lines.')
        seen.add(part)
        entry = {
            'part': part,
            'quantity': base._amount(line.get('quantity'), 'quantity'),
            'note': base._text(line.get('note', ''), 'note', base.NOTE_LIMIT),
        }
        if line.get('price'):
            entry['price'] = base._price(line['price'], 'price')
        cleaned.append(entry)
    return {**base._order_head(payload), 'lines': cleaned}


def _sales_key(line: Payload) -> str:
    return f'line-{line["part"]}'


def _rows_sales_order(payload: Payload, current: Payload) -> list[Row]:
    lines = payload.get('lines') or []
    names = orders.part_names(line['part'] for line in lines)
    return [
        Row(
            key=_sales_key(line),
            label=names.get(line['part'], '(this part no longer exists)'),
            current=None,
            proposed=n(line['quantity']),
            editable=True,
            limit=12,
            note=base._line_note(line, payload.get('currency', '')),
            optional=len(lines) > 1,
        )
        for line in lines
    ]


def _revise_sales_order(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    lines = payload.get('lines') or []
    base._unknown_rows(set(values) | skip, {_sales_key(line) for line in lines})
    kept = []
    for line in lines:
        key = _sales_key(line)
        if key in skip:
            continue
        quantity = base._amount(values[key], 'values') if key in values else line['quantity']
        kept.append({**line, 'quantity': quantity})
    base._some_left(kept)
    return {**payload, 'lines': kept}


def _apply_sales_order(customer: Any, data: Payload, request: Any, current: Payload) -> Payload:
    """Create the sales order, as a draft that is not yet issued."""
    from order.serializers import SalesOrderLineItemSerializer, SalesOrderSerializer
    from part.models import Part

    if not customer.is_customer:
        raise base._fail('This company is not marked as a customer.', 'customer')
    wanted = [line['part'] for line in data['lines']]
    valid = set(
        Part.objects.filter(pk__in=wanted, active=True, salable=True).values_list('pk', flat=True)
    )
    if len(valid) != len(wanted):
        raise base._fail(
            'A part of this suggestion can no longer be sold. Leave it out, or read '
            'the message again.',
            'skip',
        )
    context = {'request': request}
    head = {'customer': customer.pk, 'description': data.get('description') or SALES_DESCRIPTION}
    if data.get('reference'):
        head['customer_reference'] = data['reference']
    if data.get('target_date'):
        head['target_date'] = data['target_date']
    if data.get('currency'):
        head['order_currency'] = data['currency']
    order = SalesOrderSerializer(data=head, context=context)
    order.is_valid(raise_exception=True)
    made = order.save()
    base._created_by(made, request.user)
    for line in data['lines']:
        values = {
            'order': made.pk,
            'part': line['part'],
            'quantity': line['quantity'],
            'notes': line.get('note', ''),
        }
        if line.get('price'):
            values['sale_price'] = line['price']
            if data.get('currency'):
                values['sale_price_currency'] = data['currency']
        row = SalesOrderLineItemSerializer(data=values, context=context)
        row.is_valid(raise_exception=True)
        row.save()
    return {'sales_order': made.pk, 'reference': made.reference}


# --- return_order.triage: what happens with each returned item -------------------

OUTCOMES = {
    'return': 'Return to the customer',
    'repair': 'Repair',
    'replace': 'Replace',
    'refund': 'Refund',
    'reject': 'Reject the claim',
}
NOT_DECIDED = 'Not decided'


def _clean_triage(payload: Any) -> Payload:
    lines = payload.get('lines') if isinstance(payload, dict) else None
    if not isinstance(lines, list) or not lines:
        raise base._fail('Expected the lines to decide.')
    if len(lines) > base.MAX_ORDER_LINES:
        raise base._fail(f'At most {base.MAX_ORDER_LINES} lines.')
    cleaned = []
    seen: set[int] = set()
    for line in lines:
        if not isinstance(line, dict):
            raise base._fail('Each line must be an object.')
        line_id = base._positive_id(line.get('line'), 'line')
        if line_id in seen:
            raise base._fail('A line is listed twice.')
        seen.add(line_id)
        outcome = str(line.get('outcome') or '').strip().lower()
        if outcome not in OUTCOMES:
            raise base._fail(f'Must be one of: {", ".join(OUTCOMES)}.', 'outcome')
        cleaned.append(
            {
                'line': line_id,
                'outcome': outcome,
                'reason': base._text(line.get('reason', ''), 'reason', 40),
                'note': base._text(line.get('note', ''), 'note', base.NOTE_LIMIT),
            }
        )
    return {'lines': cleaned}


def _triage_lines(line_ids: list[int]) -> dict[int, Any]:
    from order.models import ReturnOrderLineItem

    return {
        line.pk: line
        for line in ReturnOrderLineItem.objects.filter(pk__in=line_ids).select_related('item__part')
    }


def _rows_triage(payload: Payload, current: Payload) -> list[Row]:
    lines = payload.get('lines') or []
    known = _triage_lines([entry['line'] for entry in lines])
    names = orders.outcome_names()
    rows = []
    for entry in lines:
        line = known.get(entry['line'])
        now = names.get(int(line.outcome or 0), '') if line is not None else ''
        rows.append(
            Row(
                key=f'line-{entry["line"]}',
                label=orders.item_name(line.item)
                if line is not None
                else '(this line no longer exists)',
                current=OUTCOMES.get(now, NOT_DECIDED),
                proposed=OUTCOMES[entry['outcome']],
                note=entry.get('note', ''),
                optional=len(lines) > 1,
            )
        )
    return rows


def _revise_triage(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    lines = payload.get('lines') or []
    base._unknown_rows(skip, {f'line-{entry["line"]}' for entry in lines})
    if values:
        raise base._fail(
            'An outcome cannot be changed here. Leave the line out and set it on the order.',
            'values',
        )
    kept = [entry for entry in lines if f'line-{entry["line"]}' not in skip]
    base._some_left(kept)
    return {'lines': kept}


def _apply_triage(order: Any, data: Payload, request: Any, current: Payload) -> Payload:
    """Set the outcome of each line, where nobody decided it in the meantime."""
    from order.serializers import ReturnOrderLineItemSerializer

    if compat.order_status_name('return', order.status) not in orders.OPEN_RETURN:
        raise base._fail('This return order is closed.', 'order')
    codes = compat.return_outcomes()
    known = _triage_lines([entry['line'] for entry in data['lines']])
    for entry in data['lines']:
        line = known.get(entry['line'])
        if line is None or line.order_id != order.pk:
            raise base._fail(
                'A line of this suggestion is no longer on the order. Leave it out.', 'skip'
            )
        label = orders.item_name(line.item)
        if int(line.outcome or 0) != orders.PENDING_OUTCOME:
            # Somebody decided it after the suggestion was made. Their choice wins.
            raise ValidationError({label: ['An outcome was set in the meantime. Leave it out.']})
        if entry['outcome'] not in codes:
            raise ValidationError({label: ['This InvenTree does not know this outcome.']})
        serializer = ReturnOrderLineItemSerializer(
            line,
            data={'outcome': codes[entry['outcome']]},
            partial=True,
            context={'request': request},
        )
        try:
            serializer.is_valid(raise_exception=True)
            serializer.save()
        except (ValidationError, DjangoValidationError) as exc:
            raise ValidationError({label: base._messages(exc)}) from exc
    return {'decided': len(data['lines'])}


# --- purchase_order.receive: book a delivery into stock ----------------------------

BATCH_LIMIT = 100
NOT_PLACED = (
    'Items can only be received while the order is placed. This one is not placed, '
    'or it is complete already.'
)


def _clean_receive(payload: Any) -> Payload:
    lines = payload.get('lines') if isinstance(payload, dict) else None
    if not isinstance(lines, list) or not lines:
        raise base._fail('Expected the lines to receive.')
    if len(lines) > base.MAX_ORDER_LINES:
        raise base._fail(f'At most {base.MAX_ORDER_LINES} lines.')
    cleaned = []
    for line in lines:
        if not isinstance(line, dict):
            raise base._fail('Each line must be an object.')
        cleaned.append(
            {
                'line': base._positive_id(line.get('line'), 'line'),
                'quantity': base._amount(line.get('quantity'), 'quantity'),
                'batch': base._text(line.get('batch', ''), 'batch', BATCH_LIMIT),
                'note': base._text(line.get('note', ''), 'note', base.NOTE_LIMIT),
            }
        )
    return {'lines': cleaned}


def _receive_key(index: int) -> str:
    """One delivery can bring the same line in two batches, so rows go by their place."""
    return f'item-{index}'


def _receive_lines(line_ids: list[int]) -> dict[int, Any]:
    from order.models import PurchaseOrderLineItem

    return {
        line.pk: line
        for line in PurchaseOrderLineItem.objects.filter(pk__in=line_ids).select_related(
            'part__part'
        )
    }


def _rows_receive(payload: Payload, current: Payload) -> list[Row]:
    lines = payload.get('lines') or []
    ids = [entry['line'] for entry in lines]
    known, places = _receive_lines(ids), orders.destinations(ids)
    rows = []
    for index, entry in enumerate(lines):
        line = known.get(entry['line'])
        if line is None or line.part is None:
            label, now = '(this line is no longer on the order)', None
        else:
            label = f'{line.part.part.name} ({line.part.SKU})'
            now = f'{n(float(line.received or 0))} of {n(float(line.quantity or 0))} received'
        place = places.get(entry['line'])
        pieces = [f'Goes to {place[1]}.' if place else 'No destination is set for this line.']
        if entry['batch']:
            pieces.append(f'Batch {entry["batch"]}.')
        if entry['note']:
            pieces.append(entry['note'])
        rows.append(
            Row(
                key=_receive_key(index),
                label=label,
                current=now,
                proposed=n(entry['quantity']),
                editable=True,
                limit=12,
                note=' '.join(pieces),
                optional=len(lines) > 1,
            )
        )
    return rows


def _revise_receive(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    lines = payload.get('lines') or []
    keys = {_receive_key(index) for index in range(len(lines))}
    base._unknown_rows(set(values) | skip, keys)
    kept = []
    for index, entry in enumerate(lines):
        key = _receive_key(index)
        if key in skip:
            continue
        quantity = base._amount(values[key], 'values') if key in values else entry['quantity']
        kept.append({**entry, 'quantity': quantity})
    base._some_left(kept)
    return {'lines': kept}


def _apply_receive(order: Any, data: Payload, request: Any, current: Payload) -> Payload:
    """Receive the items with InvenTree's own serializer, as the person who approves."""
    from order.serializers import PurchaseOrderReceiveSerializer

    if compat.order_status_name('purchase', order.status) != 'placed':
        raise base._fail(NOT_PLACED, 'order')
    ids = [entry['line'] for entry in data['lines']]
    known, places = _receive_lines(ids), orders.destinations(ids)
    items = []
    for entry in data['lines']:
        line = known.get(entry['line'])
        if line is None or line.order_id != order.pk or line.part is None:
            raise base._fail(
                'A line of this suggestion is no longer on the order. Leave it out.', 'skip'
            )
        label = f'{line.part.part.name} ({line.part.SKU})'
        place = places.get(line.pk)
        if place is None:
            raise ValidationError(
                {
                    label: [
                        'No destination is set for this line, the order or the part. Set '
                        'one, or leave the line out.'
                    ]
                }
            )
        item = {'line_item': line.pk, 'quantity': entry['quantity'], 'location': place[0]}
        if entry['batch']:
            item['batch_code'] = entry['batch']
        if entry['note']:
            item['note'] = entry['note']
        items.append(item)
    serializer = PurchaseOrderReceiveSerializer(
        data={'items': items}, context={'request': request, 'order': order}
    )
    serializer.is_valid(raise_exception=True)
    made = serializer.save()
    return {'received': len(items), 'stock_items': [item.pk for item in made]}


KINDS = (
    base.Kind(
        key='supplier_part.create',
        model_type='company',
        permission='add',
        clean=_clean_supplier_parts,
        rows=_rows_supplier_parts,
        revise=_revise_supplier_parts,
        apply=_apply_supplier_parts,
        access='supplierpart',
    ),
    base.Kind(
        key='sales_order.create',
        model_type='company',
        permission='add',
        clean=_clean_sales_order,
        rows=_rows_sales_order,
        revise=_revise_sales_order,
        apply=_apply_sales_order,
        access='salesorder',
    ),
    base.Kind(
        key='return_order.triage',
        model_type='returnorder',
        permission='change',
        clean=_clean_triage,
        rows=_rows_triage,
        revise=_revise_triage,
        apply=_apply_triage,
    ),
    base.Kind(
        key='purchase_order.receive',
        model_type='purchaseorder',
        # InvenTree asks for the same right on its own "receive" action.
        permission='add',
        clean=_clean_receive,
        rows=_rows_receive,
        revise=_revise_receive,
        apply=_apply_receive,
    ),
)
