"""What the chat assistant can do (feature 26).

A tool is a function the model may call while it works on an answer. There
are two sorts, and neither changes a record:

- Tools that look something up. Each one checks the rights of the person the
  assistant is talking to, the same way the features do, so the assistant can
  never tell a person more than InvenTree itself would show them.
- Tools that prepare a suggestion. They store an ``AIProposal``, which the
  person sees as a card under the answer and approves or rejects there.

The tools reuse what the features are built on: the text index, the checked
question forms, the order and build rules, the reorder sums, the audit log
reader. They are not a second way into the database.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import (
    advice,
    auditlog,
    builds,
    buildstate,
    compat,
    embeddings,
    forecast,
    history,
    index,
    orders,
    orderstate,
    proposals,
    queries,
    records,
    specs,
    text,
)
from ..features import FeatureError
from ..forecast import n
from ..llm import guard, schemas

logger = logging.getLogger('inventree')

# The longest result a tool hands back, in characters. Each tool keeps its own
# lists short, so this is only the last line of defence.
MAX_RESULT_CHARS = 8000
# Suggestions the assistant may prepare for one answer.
MAX_PROPOSALS = 3
MAX_PARTS = 20
MAX_ROWS = 25
MAX_GROUPS = 30
MAX_NAMES = 15
MAX_POINTS = 12
MAX_PLACES = 10
MIN_SCORE = 0.15
REASON_LIMIT = 300
# The length of the field that tells suggestions for one record apart.
SLOT_LIMIT = 64
# What a suggestion says when the model gave no reason for it.
ASKED = 'Asked for in the chat.'
# The description of a purchase order that was approved in the chat.
ORDER_DESCRIPTION = 'Asked for in the chat with the AI assistant'

ORDER_WORDS = {
    'purchaseorder': 'purchase order',
    'salesorder': 'sales order',
    'returnorder': 'return order',
    'build': 'build order',
}


class ToolProblem(Exception):
    """A tool could not do what was asked. The message goes back to the model."""


class Args(BaseModel):
    """Base class of the input of a tool. Unknown fields are an error."""

    model_config = ConfigDict(extra='forbid')


@dataclass
class Context:
    """One turn of a conversation, as the tools see it."""

    user: Any
    # The job of this turn. Suggestions are stored under it.
    job: Any
    # False when the plugin settings do not let the chat prepare suggestions.
    may_propose: bool = True
    # What was looked up for this answer, in order, as the person is shown it.
    steps: list[dict[str, Any]] = field(default_factory=list)
    # Ids of the suggestions that were prepared.
    made: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Tool:
    """One thing the assistant can do."""

    name: str
    description: str
    args: type[Args]
    run: Callable[[Context, Any], dict[str, Any]]
    # May this person use it at all? A tool they may not use is not offered.
    allowed: Callable[[Any], bool]
    # What the step is called under the answer: "Looked for parts like ...".
    label: Callable[[Any], str]
    # True for a tool that prepares a suggestion.
    writes: bool = False


def _can(user: Any, model_type: str, permission: str = 'view') -> bool:
    return compat.user_can(user, records.model_class(model_type), permission)


def _model(app: str, name: str) -> Any:
    from django.apps import apps

    return apps.get_model(app, name)


def _quoted(value: Any, limit: int = 60) -> str:
    return f'"{text.one_line(str(value or ""), limit)}"'


def _count(number: int, one: str, many: str) -> str:
    return f'1 {one}' if number == 1 else f'{number} {many}'


# --- parts -----------------------------------------------------------------------


class FindParts(Args):
    """Input of find_parts."""

    query: str = Field(
        description=(
            'What to look for: a part name, a part number, or a few words that '
            'describe the part, such as "M3 stainless screw".'
        )
    )
    limit: int = Field(default=8, description='How many parts to return at most, 1 to 20.')


def _find_parts(ctx: Context, args: FindParts) -> dict[str, Any]:
    from django.db.models import Q
    from part.models import Part

    words = text.one_line(args.query, 200)
    if len(words) < 2:
        raise ToolProblem('Give at least two characters to look for.')
    limit = min(max(int(args.limit or 8), 1), MAX_PARTS)

    # A part that is named exactly comes first, then names that hold the
    # words, then what the text index finds.
    order: list[int] = list(
        Part.objects.filter(Q(name__iexact=words) | Q(IPN__iexact=words))
        .order_by('pk')
        .values_list('pk', flat=True)[:limit]
    )
    for pk in (
        Part.objects.filter(Q(name__icontains=words) | Q(IPN__icontains=words))
        .order_by('name', 'pk')
        .values_list('pk', flat=True)[:limit]
    ):
        if pk not in order:
            order.append(pk)
    hits = index.part_index().lookup(embeddings.embed_text(words), limit * 2, minimum=MIN_SCORE)
    for pk, _score in hits:
        if pk not in order:
            order.append(pk)

    parts = index.parts_by_id(order[: limit * 3])
    stock_known = _can(ctx.user, 'stockitem')
    found = []
    for pk in order:
        part = parts.get(pk)
        if part is None:
            continue
        row = {
            'part_id': part.pk,
            'name': part.full_name,
            'description': text.one_line(part.description or '', 120),
            'category': part.category.pathstring if part.category else '',
        }
        if not part.active:
            row['inactive'] = True
        if stock_known:
            row['in_stock'] = forecast.rounded(float(part.total_stock or 0))
        found.append(row)
        if len(found) >= limit:
            break
    if not found:
        return {'summary': f'No part matches {_quoted(words)}.', 'parts': []}
    return {
        'summary': f'{_count(len(found), "part", "parts")} found for {_quoted(words)}.',
        'parts': found,
        'note': 'The best match is first. Stock is the total over all locations.',
    }


class PartDetails(Args):
    """Input of part_details."""

    part_id: int = Field(description='The id of the part, as find_parts returned it.')


def _get_part(part_id: int) -> Any:
    from part.models import Part

    part = Part.objects.filter(pk=part_id).select_related('category', 'default_location').first()
    if part is None:
        raise ToolProblem(f'There is no part with id {part_id}. Use find_parts to find it.')
    return part


def _part_details(ctx: Context, args: PartDetails) -> dict[str, Any]:
    part = _get_part(args.part_id)
    kinds = [
        label
        for flag, label in (
            ('assembly', 'is built from other parts'),
            ('component', 'is used in assemblies'),
            ('purchaseable', 'is bought'),
            ('salable', 'is sold'),
            ('trackable', 'has serial numbers or batches'),
            ('virtual', 'is virtual'),
        )
        if getattr(part, flag, False)
    ]
    data: dict[str, Any] = {
        'part_id': part.pk,
        'name': part.full_name,
        'description': part.description or '',
        'keywords': part.keywords or '',
        'category': part.category.pathstring if part.category else '',
        'category_id': part.category_id,
        'units': part.units or '',
        'active': bool(part.active),
        'kind': kinds,
        'minimum_stock': forecast.rounded(float(part.minimum_stock or 0)),
        'default_location': (part.default_location.pathstring if part.default_location else ''),
    }
    said = part.full_name
    left_out = []

    if _can(ctx.user, 'stockitem'):
        from django.db.models import Sum
        from stock.models import StockItem

        places = (
            StockItem.objects.filter(StockItem.IN_STOCK_FILTER, part=part)
            .values('location__pathstring')
            .annotate(total=Sum('quantity'))
            .order_by('-total')
        )
        in_stock = sum(float(row['total'] or 0) for row in places)
        held = float(advice.allocated_by_part().get(part.pk, 0))
        data['in_stock'] = forecast.rounded(in_stock)
        data['set_aside_for_orders'] = forecast.rounded(held)
        data['free'] = forecast.rounded(max(in_stock - held, 0))
        data['stock_by_location'] = [
            {
                'location': row['location__pathstring'] or 'No location',
                'quantity': forecast.rounded(float(row['total'] or 0)),
            }
            for row in places[:MAX_PLACES]
        ]
        if len(places) > MAX_PLACES:
            data['more_locations'] = len(places) - MAX_PLACES
        said += f': {n(in_stock)} in stock, {n(max(in_stock - held, 0))} of it free'
    else:
        left_out.append('Stock levels, because this person may not view stock.')

    if _can(ctx.user, 'purchaseorder'):
        coming = advice.on_order().get(part.pk)
        data['on_order'] = forecast.rounded(coming.quantity) if coming else 0
        if coming and coming.due:
            data['next_delivery_due'] = coming.due.isoformat()
        data['suppliers'] = _suppliers_of(part)
    else:
        left_out.append(
            'Suppliers and open purchase orders, because this person may not view them.'
        )

    if left_out:
        data['left_out'] = left_out
    return {'summary': said + '.', **data}


def _suppliers_of(part: Any) -> list[dict[str, Any]]:
    from company.models import SupplierPart

    rows = (
        SupplierPart.objects.filter(part=part, active=True, supplier__isnull=False)
        .select_related('supplier')
        .order_by('pk')[:MAX_PLACES]
    )
    return [
        {
            'supplier_id': row.supplier_id,
            'supplier': row.supplier.name,
            'order_code': row.SKU or '',
            'pack_size': forecast.rounded(_pack(row)),
        }
        for row in rows
    ]


def _pack(supplier_part: Any) -> float:
    return float(getattr(supplier_part, 'pack_quantity_native', 1) or 1)


# --- names: suppliers, customers, categories, locations ------------------------------


class LookUp(Args):
    """Input of look_up."""

    kind: Literal['supplier', 'customer', 'category', 'location'] = Field(
        description='What to look for.'
    )
    search: str = Field(
        default='', description='Part of the name. Leave empty to list the first few.'
    )


_PLACES = {
    'supplier': ('company', 'Company'),
    'customer': ('company', 'Company'),
    'category': ('part', 'PartCategory'),
    'location': ('stock', 'StockLocation'),
}


def _may_look_up(user: Any) -> bool:
    return any(compat.user_can(user, _model(*path), 'view') for path in set(_PLACES.values()))


def _look_up(ctx: Context, args: LookUp) -> dict[str, Any]:
    model = _model(*_PLACES[args.kind])
    plural = {'category': 'categories'}.get(args.kind, f'{args.kind}s')
    if not compat.user_can(ctx.user, model, 'view'):
        raise ToolProblem(f'This person may not view {plural}.')
    words = text.one_line(args.search, 100)
    found = model.objects.all()
    if args.kind in ('supplier', 'customer'):
        found = found.filter(**{f'is_{args.kind}': True})
        if words:
            found = found.filter(name__icontains=words)
        rows = [
            {'id': pk, 'name': name}
            for pk, name in found.order_by('name').values_list('pk', 'name')[:MAX_NAMES]
        ]
    else:
        if words:
            found = found.filter(pathstring__icontains=words)
        rows = [
            {'id': pk, 'path': path}
            for pk, path in found.order_by('level', 'pathstring').values_list('pk', 'pathstring')[
                :MAX_NAMES
            ]
        ]
    total = found.count()
    said = f'{_count(total, args.kind, plural)} found'
    said += f' for {_quoted(words)}.' if words else '.'
    result: dict[str, Any] = {'summary': said, plural: rows}
    if total > len(rows):
        result['note'] = f'Only the first {len(rows)} are listed. Search for a name to narrow it.'
    return result


# --- lists and counts: the checked forms of the questions feature ------------------

Entity = Literal['part', 'stock', 'purchase_order', 'sales_order', 'build_order']


class ListRecords(Args):
    """Input of list_records."""

    entity: Entity = Field(description='The kind of record to list.')
    conditions: list[schemas.SpecCondition] = Field(
        default_factory=list,
        description='Conditions a record must meet. All of them must hold.',
    )
    sort: list[schemas.SpecSort] = Field(
        default_factory=list, description='How to order the lines. Empty for the usual order.'
    )
    limit: int = Field(default=10, description='How many lines to return, 1 to 25.')


class CountRecords(Args):
    """Input of count_records."""

    entity: Entity = Field(description='The kind of record to count.')
    conditions: list[schemas.SpecCondition] = Field(
        default_factory=list,
        description='Conditions a record must meet to be counted. All of them must hold.',
    )
    group_by: str = Field(
        default='',
        description='A field marked "can group" to split the number by. Empty for one number.',
    )
    bucket: Literal['', 'day', 'week', 'month', 'quarter', 'year'] = Field(
        default='', description='Only when group_by is a date: the size of the time steps.'
    )
    measure: Literal['count', 'sum', 'avg', 'min', 'max'] = Field(
        default='count', description="'count' counts records. The others work on measure_field."
    )
    measure_field: str = Field(
        default='', description='A field marked "can add up". Empty when measure is count.'
    )
    order: Literal['value_desc', 'value_asc', 'label_asc'] = Field(
        default='value_desc', description='Largest first, smallest first, or by name.'
    )
    limit: int = Field(default=20, description='How many groups to return, 1 to 30.')


def _may_ask(user: Any) -> bool:
    return bool(queries.allowed(user))


def _check_entity(ctx: Context, key: str) -> None:
    if key not in queries.allowed(ctx.user):
        label = specs.ENTITIES[key].label
        raise ToolProblem(f'This person may not view {label}.')


def _list_records(ctx: Context, args: ListRecords) -> dict[str, Any]:
    _check_entity(ctx, args.entity)
    on = queries.today()
    raw = args.model_dump()
    raw['limit'] = min(max(int(args.limit or 10), 1), MAX_ROWS)
    try:
        query = specs.check_query(raw, on)
    except specs.SpecError as exc:
        raise ToolProblem(exc.message) from exc
    table = queries.run_query(query, ctx.user, on)
    keys = [column['key'] for column in table['columns']]
    rows = [
        {'id': row['pk'], **dict(zip(keys, row['cells'], strict=True))} for row in table['rows']
    ]
    ran = specs.describe_query(query)
    return {
        'summary': f'{table["total"]} found. {ran}',
        'ran': ran,
        'total': table['total'],
        'shown': table['shown'],
        'columns': {column['key']: column['label'] for column in table['columns']},
        'rows': rows,
    }


def _count_records(ctx: Context, args: CountRecords) -> dict[str, Any]:
    _check_entity(ctx, args.entity)
    on = queries.today()
    raw = args.model_dump()
    raw['limit'] = min(max(int(args.limit or 20), 1), MAX_GROUPS)
    raw['chart'] = 'table'
    try:
        report = specs.check_report(raw, on)
    except specs.SpecError as exc:
        raise ToolProblem(exc.message) from exc
    answer = queries.run_report(report, ctx.user, on)
    ran = specs.describe_report(report)
    rows = [
        {'group': row['label'], 'value': forecast.rounded(float(row['value'] or 0))}
        for row in answer['rows'][:MAX_GROUPS]
    ]
    result: dict[str, Any] = {
        'summary': f'{answer["records"]} records counted. {ran}',
        'ran': ran,
        'measure': answer['measure'],
        'records_counted': answer['records'],
        'groups': answer.get('groups', len(rows)),
        'rows': rows,
    }
    for key in ('total', 'caution'):
        if answer.get(key) is not None:
            result[key] = answer[key]
    return result


# --- orders ----------------------------------------------------------------------


class OrderStatus(Args):
    """Input of order_status and record_history."""

    reference: str = Field(
        description='The number of the order as InvenTree shows it, such as "PO0020" or "BO0026".'
    )


_REFERENCE = re.compile(r'^([A-Z]*)0*(\d+)([A-Z]*)$')


def reference_key(reference: str) -> str:
    """A reference without what people leave out: "po-20" and "PO0020" are the same."""
    plain = re.sub(r'[^A-Z0-9]', '', str(reference or '').upper())
    match = _REFERENCE.match(plain)
    return f'{match.group(1)}{match.group(2)}{match.group(3)}' if match else plain


def _find_order(ctx: Context, reference: str) -> tuple[str, Any]:
    """(kind of record, record) for an order number, among what this person may view."""
    wanted = reference_key(reference)
    digits = re.sub(r'\D', '', wanted)
    if not wanted or not digits:
        raise ToolProblem('Give the number of the order, such as "PO0020".')
    looked_in = [model_type for model_type in ORDER_WORDS if _can(ctx.user, model_type)]
    if not looked_in:
        raise ToolProblem('This person may not view any kind of order.')
    for model_type in looked_in:
        model = records.model_class(model_type)
        for order in model.objects.filter(reference__icontains=digits).order_by('pk')[:200]:
            if reference_key(order.reference) == wanted:
                return model_type, order
    kinds = ', '.join(f'{ORDER_WORDS[model_type]}s' for model_type in looked_in)
    raise ToolProblem(
        f'No order has the number {_quoted(reference)}. Looked in: {kinds}. '
        'Use list_records to find orders.'
    )


def _may_view_orders(user: Any) -> bool:
    return any(_can(user, model_type) for model_type in ORDER_WORDS)


def _order_status(ctx: Context, args: OrderStatus) -> dict[str, Any]:
    from ..features import order_status

    model_type, order = _find_order(ctx, args.reference)
    on = queries.today()
    stock_known = _can(ctx.user, 'stockitem')
    head = {'kind': ORDER_WORDS[model_type], 'reference': order.reference, 'id': order.pk}
    if model_type == 'build':
        listed = buildstate.checklist(builds.checklist_build(order, stock_known=stock_known), on)
        return {
            'summary': f'{order.reference}: {listed.headline}',
            **head,
            'headline': listed.headline,
            'facts': dict(listed.figures),
            'steps': [
                {'state': step.state, 'step': step.title, 'what': step.reason}
                for step in listed.steps
            ],
        }
    state = orderstate.describe(
        orders.order_state(model_type, order, stock_known=stock_known),
        on,
        stale_days=order_status.STALE_DAYS,
        soon_days=order_status.SOON_DAYS,
    )
    result = {
        'summary': f'{order.reference}: {state.headline}',
        **head,
        'headline': state.headline,
        'facts': dict(state.figures),
        'points': [
            {'level': point.level, 'point': point.title, 'what': point.reason}
            for point in state.points[:MAX_POINTS]
        ],
    }
    if len(state.points) > MAX_POINTS:
        result['more_points'] = len(state.points) - MAX_POINTS
    return result


class RecordHistory(Args):
    """Input of record_history."""

    reference: str = Field(
        default='',
        description='For an order: its number, such as "PO0020". Leave empty for a part.',
    )
    part_id: int = Field(default=0, description='For a part: its id. Leave 0 for an order.')


def _may_view_history(user: Any) -> bool:
    return _may_view_orders(user) or _can(user, 'part')


def _record_history(ctx: Context, args: RecordHistory) -> dict[str, Any]:
    if args.part_id:
        if not _can(ctx.user, 'part'):
            raise ToolProblem('This person may not view parts.')
        record, what, name = _get_part(args.part_id), 'part', ''
        name = record.full_name
    elif args.reference:
        model_type, record = _find_order(ctx, args.reference)
        what, name = ORDER_WORDS[model_type], record.reference
    else:
        raise ToolProblem('Give the number of an order, or the id of a part.')
    try:
        entries, total, hidden = auditlog.read(record, ctx.user)
    except FeatureError as exc:
        raise ToolProblem(exc.message) from exc
    told = history.story(entries, queries.today(), what)
    result: dict[str, Any] = {
        'summary': f'{name}: {told.headline}',
        'record': name,
        'headline': told.headline,
        'points': [
            {
                'point': point.title,
                'what': point.reason,
                'details': [f'{label}: {words}' for label, words in point.items],
            }
            for point in told.points[:MAX_POINTS]
        ],
    }
    if total > len(entries):
        result['note'] = f'The log has {total} entries. Only the latest {len(entries)} were read.'
    if hidden:
        result['left_out'] = [f'{hidden} entries about kinds of record this person may not view.']
    return result


# --- advice ----------------------------------------------------------------------


class WhatToOrder(Args):
    """Input of what_to_order."""

    limit: int = Field(default=10, description='How many parts to return at most, 1 to 20.')


def _may_advise(user: Any) -> bool:
    from ..features import reorder_advice

    return reorder_advice.may_advise(user)


def _what_to_order(ctx: Context, args: WhatToOrder) -> dict[str, Any]:
    on = queries.today()
    rules = advice.policy()
    data = advice.reorder_data(ctx.user, on, rules)
    plans = [plan for supply in data.supplies if (plan := forecast.plan_reorder(supply, rules))]
    plans.sort(key=forecast.reorder_order)
    limit = min(max(int(args.limit or 10), 1), MAX_PARTS)
    checked = len(data.supplies)
    if not plans:
        headline = f'None of the {checked} parts that are bought needs ordering.'
    else:
        headline = f'{len(plans)} of {checked} parts that are bought need ordering.'
    rows = []
    for plan in plans[:limit]:
        source = data.sources.get(plan.part_id, {})
        row = {
            'part_id': plan.part_id,
            'part': plan.name,
            'urgency': plan.level,
            'why': plan.reason,
            'suggested_quantity': forecast.rounded(plan.quantity),
        }
        if source:
            row['supplier_id'] = source['supplier_id']
            row['supplier'] = source['supplier']
        rows.append(row)
    result: dict[str, Any] = {'summary': headline, 'headline': headline, 'parts': rows}
    if len(plans) > limit:
        result['more_parts'] = len(plans) - limit
    if data.left_out:
        result['left_out'] = data.left_out
    if not data.history_known:
        result['note'] = 'There is no recent stock history, so use per day could not be worked out.'
    return result


class WeekSummary(Args):
    """week_summary takes no input."""


def _may_view_week(user: Any) -> bool:
    from ..features import ops_digest

    return ops_digest.may_view(user)


def _week_summary(ctx: Context, args: WeekSummary) -> dict[str, Any]:
    from ..features import ops_digest

    told, left_out = ops_digest.build(ctx.user)
    result: dict[str, Any] = {
        'summary': told.headline,
        'headline': told.headline,
        'points': [
            {
                'level': point.level,
                'point': point.title,
                'what': point.reason,
                'named': [f'{item.label}: {item.text}' for item in point.items],
            }
            for point in told.points[:MAX_POINTS]
        ],
    }
    if left_out:
        result['left_out'] = left_out
    return result


# --- suggestions -------------------------------------------------------------------


def _room_for_one_more(ctx: Context) -> None:
    if len(ctx.made) >= MAX_PROPOSALS:
        raise ToolProblem(
            f'{MAX_PROPOSALS} suggestions were already prepared for this answer. '
            'Tell the person to decide those first.'
        )


def _prepared(ctx: Context, proposal: Any, what: str) -> dict[str, Any]:
    ctx.made.append(proposal.pk)
    return {
        'summary': f'Prepared a suggestion: {what}. It waits for approval.',
        'proposal_id': proposal.pk,
        'suggested': [
            {'what': row['label'], 'now': row['current'], 'suggested': row['proposed']}
            for row in proposals.rows(proposal)
        ],
        'note': (
            'Nothing was changed. The person sees this suggestion as a card under your '
            'answer and approves or rejects it there. Say so, and do not say it is done.'
        ),
    }


class ProposePartChange(Args):
    """Input of propose_part_change."""

    part_id: int = Field(description='The id of the part, as find_parts returned it.')
    description: str = Field(
        default='', description='The new description, at most 250 characters. Empty to keep it.'
    )
    keywords: str = Field(
        default='',
        description='The new search keywords, separated by commas. Empty to keep them.',
    )
    category_id: int = Field(
        default=0, description='The id of the category to move the part to. 0 to keep it.'
    )
    default_location_id: int = Field(
        default=0, description='The id of the new default location. 0 to keep it.'
    )
    reason: str = Field(
        default='', description='One sentence for the person on why this change is suggested.'
    )


def _propose_part_change(ctx: Context, args: ProposePartChange) -> dict[str, Any]:
    _room_for_one_more(ctx)
    part = _get_part(args.part_id)
    payload: dict[str, Any] = {}
    current: dict[str, Any] = {}
    for name in ('description', 'keywords'):
        limit = proposals.PART_TEXT[name][1]
        value = text.one_line(getattr(args, name), limit + 1)
        if not value:
            continue
        if len(value) > limit:
            raise ToolProblem(f'The {name} may be at most {limit} characters long.')
        if value != (getattr(part, name) or ''):
            payload[name], current[name] = value, getattr(part, name) or ''
    if args.category_id and args.category_id != part.category_id:
        if not _model('part', 'PartCategory').objects.filter(pk=args.category_id).exists():
            raise ToolProblem(f'There is no category with id {args.category_id}. Use look_up.')
        payload['category'], current['category'] = args.category_id, part.category_id
    if args.default_location_id and args.default_location_id != part.default_location_id:
        if (
            not _model('stock', 'StockLocation')
            .objects.filter(pk=args.default_location_id)
            .exists()
        ):
            raise ToolProblem(
                f'There is no location with id {args.default_location_id}. Use look_up.'
            )
        payload['default_location'] = args.default_location_id
        current['default_location'] = part.default_location_id
    if not payload:
        raise ToolProblem('Nothing would change: the part already has these values.')
    proposal = proposals.create(
        job=ctx.job,
        kind='part.update',
        model_id=part.pk,
        title=f'Change {part.name}',
        summary=text.one_line(args.reason, REASON_LIMIT) or ASKED,
        payload=payload,
        current=current,
        # One suggestion per set of fields: a new description replaces the one
        # suggested before, and leaves a suggested move alone.
        slot=','.join(sorted(payload))[:SLOT_LIMIT],
    )
    return _prepared(ctx, proposal, f'change {part.full_name}')


class OrderLine(Args):
    """One line of a purchase order to suggest."""

    part_id: int = Field(description='The id of the part to order.')
    quantity: float = Field(description='How many to order, in the units of the part.')


class ProposePurchaseOrder(Args):
    """Input of propose_purchase_order."""

    supplier_id: int = Field(
        description='The id of the supplier, as part_details, what_to_order or look_up gave it.'
    )
    lines: list[OrderLine] = Field(description='What to order from this supplier.')
    reason: str = Field(
        default='', description='One sentence for the person on why this order is suggested.'
    )


def _propose_purchase_order(ctx: Context, args: ProposePurchaseOrder) -> dict[str, Any]:
    from company.models import Company, SupplierPart

    _room_for_one_more(ctx)
    supplier = Company.objects.filter(pk=args.supplier_id, is_supplier=True).first()
    if supplier is None:
        raise ToolProblem(f'There is no supplier with id {args.supplier_id}. Use look_up.')
    if not args.lines:
        raise ToolProblem('Give at least one line to order.')
    if len(args.lines) > proposals.MAX_ORDER_LINES:
        raise ToolProblem(f'At most {proposals.MAX_ORDER_LINES} lines on one order.')
    reason = text.one_line(args.reason, REASON_LIMIT)
    packs: dict[int, float] = {}
    notes: dict[int, str] = {}
    for line in args.lines:
        part = _get_part(line.part_id)
        if not line.quantity or line.quantity <= 0:
            raise ToolProblem(f'Give a quantity above zero for {part.full_name}.')
        sold = (
            SupplierPart.objects.filter(supplier=supplier, part=part, active=True)
            .order_by('pk')
            .first()
        )
        if sold is None:
            others = ', '.join(row['supplier'] for row in _suppliers_of(part)) or 'nobody yet'
            raise ToolProblem(
                f'{supplier.name} does not sell {part.full_name}. It is sold by: {others}.'
            )
        size = _pack(sold)
        count = math.ceil(line.quantity / size - 1e-9)
        packs[sold.pk] = packs.get(sold.pk, 0) + count
        said = f'{n(line.quantity)} asked for'
        if size != 1:
            said += f', in packs of {n(size)}'
        notes[sold.pk] = text.one_line(f'{said}. {reason}'.strip(), proposals.NOTE_LIMIT)
    proposal = proposals.create(
        job=ctx.job,
        kind='purchase_order.create',
        model_id=supplier.pk,
        title=f'Purchase order for {supplier.name}',
        summary=f'{reason or ASKED} Approving creates a draft purchase order. It is not placed.',
        payload={
            'description': ORDER_DESCRIPTION,
            'lines': [
                {'supplier_part': pk, 'quantity': count, 'note': notes[pk]}
                for pk, count in packs.items()
            ],
        },
        # An order for the same things replaces the one suggested before.
        slot=','.join(str(pk) for pk in sorted(packs))[:SLOT_LIMIT],
    )
    return _prepared(ctx, proposal, f'a draft purchase order for {supplier.name}')


# --- the list ----------------------------------------------------------------------


def _forms() -> str:
    """The kinds of record and their fields, for the two tools that take a form."""
    return (
        'Kinds of record and their fields:\n'
        f'{specs.catalogue()}\n\n'
        'Comparisons each kind of field allows:\n'
        f'{specs.operators()}'
    )


def _tools() -> tuple[Tool, ...]:
    return (
        Tool(
            name='find_parts',
            description=(
                'Find parts by name, part number or description. Call this first '
                'whenever the person names a part, to get its id. The best match is '
                'first.'
            ),
            args=FindParts,
            run=_find_parts,
            allowed=lambda user: _can(user, 'part'),
            label=lambda args: f'Looked for parts like {_quoted(args.query)}',
        ),
        Tool(
            name='part_details',
            description=(
                'Everything about one part: stock in total and by location, what is '
                'set aside for orders, what is on order, the minimum stock, and who '
                'sells it. Call this for any question about the stock of one part.'
            ),
            args=PartDetails,
            run=_part_details,
            allowed=lambda user: _can(user, 'part'),
            label=lambda args: f'Read part {args.part_id}',
        ),
        Tool(
            name='look_up',
            description=(
                'Find a supplier, a customer, a part category or a stock location by '
                'name, to get its id.'
            ),
            args=LookUp,
            run=_look_up,
            allowed=_may_look_up,
            label=lambda args: (
                f'Looked up {args.kind} {_quoted(args.search)}'
                if args.search
                else f'Listed {args.kind} names'
            ),
        ),
        Tool(
            name='list_records',
            description=(
                'List parts, stock items, purchase orders, sales orders or build '
                'orders that meet conditions, such as open purchase orders of one '
                'supplier, or parts below their minimum stock. Fill in the form: the '
                'plugin checks it and runs it. Use only the fields listed here.\n\n' + _forms()
            ),
            args=ListRecords,
            run=_list_records,
            allowed=_may_ask,
            label=lambda args: f'Listed {specs.ENTITIES[args.entity].label}',
        ),
        Tool(
            name='count_records',
            description=(
                'Count records or add up a field, as one number or split by a group: '
                'how many parts per category, stock value by location, orders per '
                'month. It takes the same kinds of record, fields and conditions as '
                'list_records.'
            ),
            args=CountRecords,
            run=_count_records,
            allowed=_may_ask,
            label=lambda args: f'Counted {specs.ENTITIES[args.entity].label}',
        ),
        Tool(
            name='order_status',
            description=(
                'Where one order stands, by its number. For a purchase, sales or '
                'return order: what is done, what is late and what is short. For a '
                'build order: the steps that are left before it can be completed.'
            ),
            args=OrderStatus,
            run=_order_status,
            allowed=_may_view_orders,
            label=lambda args: f'Checked where {text.one_line(args.reference, 30)} stands',
        ),
        Tool(
            name='record_history',
            description=(
                'What happened to an order or a part, from the audit log: who changed '
                'what, and when.'
            ),
            args=RecordHistory,
            run=_record_history,
            allowed=_may_view_history,
            label=lambda args: (
                f'Read the history of part {args.part_id}'
                if args.part_id
                else f'Read the history of {text.one_line(args.reference, 30)}'
            ),
        ),
        Tool(
            name='what_to_order',
            description=(
                'The parts that will run short before a delivery can arrive, the most '
                'urgent first, each with a suggested quantity and its supplier. The '
                'numbers are worked out by the plugin from stock, open orders and use.'
            ),
            args=WhatToOrder,
            run=_what_to_order,
            allowed=_may_advise,
            label=lambda args: 'Worked out what needs ordering',
        ),
        Tool(
            name='week_summary',
            description=(
                'The week in operations: orders that are late or due soon, returned '
                'items and suggestions that wait for a decision, parts below their '
                'minimum stock.'
            ),
            args=WeekSummary,
            run=_week_summary,
            allowed=_may_view_week,
            label=lambda args: 'Looked at this week',
        ),
        Tool(
            name='propose_part_change',
            description=(
                'Prepare a suggestion to change a part: its description, its '
                'keywords, its category or its default location. It changes nothing. '
                'The person approves or rejects it under your answer.'
            ),
            args=ProposePartChange,
            run=_propose_part_change,
            allowed=lambda user: _can(user, 'part', 'change'),
            label=lambda args: f'Prepared a change to part {args.part_id}',
            writes=True,
        ),
        Tool(
            name='propose_purchase_order',
            description=(
                'Prepare a suggestion for a draft purchase order with one supplier. '
                'It orders nothing. The person approves or rejects it under your '
                'answer, and a draft still has to be placed by a person. Every part '
                'must be sold by that supplier: part_details says who sells a part.'
            ),
            args=ProposePurchaseOrder,
            run=_propose_purchase_order,
            allowed=lambda user: _can(user, 'purchaseorder', 'add'),
            label=lambda args: 'Prepared a draft purchase order',
            writes=True,
        ),
    )


TOOLS: dict[str, Tool] = {}


def registry() -> dict[str, Tool]:
    """Every tool by name. Built on first use, because the descriptions read the field lists."""
    if not TOOLS:
        TOOLS.update({tool.name: tool for tool in _tools()})
    return TOOLS


def offered(ctx: Context) -> list[Tool]:
    """The tools this person's assistant gets for this turn."""
    return [
        tool
        for tool in registry().values()
        if (ctx.may_propose or not tool.writes) and tool.allowed(ctx.user)
    ]


def _problem_text(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors()[:4]:
        where = '.'.join(str(step) for step in error.get('loc', ())) or 'input'
        parts.append(f'{where}: {error.get("msg", "not valid")}')
    return 'The input does not fit this tool. ' + '; '.join(parts)


def call(ctx: Context, name: str, raw: Any) -> tuple[bool, dict[str, Any]]:
    """Run one tool for this turn. Returns (did it work, its result).

    It never raises: what goes wrong is told to the model as the result, so
    that it can try something else or tell the person. Every call is noted in
    ``ctx.steps``.
    """
    tool = registry().get(name)
    if tool is None or tool not in offered(ctx):
        # Also when the model names a tool this person was not offered.
        result = {'error': f'There is no tool "{text.one_line(str(name), 60)}" here.'}
        ctx.steps.append(
            {
                'tool': str(name)[:60],
                'label': 'Tried something it cannot do',
                'ok': False,
                'summary': result['error'],
            }
        )
        return False, result
    label = f'Used {tool.name}'
    try:
        args = tool.args.model_validate(raw if isinstance(raw, dict) else {})
        label = tool.label(args)
        result = tool.run(ctx, args)
        ok = True
    except ValidationError as exc:
        ok, result = False, {'error': _problem_text(exc)}
    except ToolProblem as exc:
        ok, result = False, {'error': str(exc)}
    except Exception:
        # A tool that breaks must not end the conversation.
        logger.exception('inventree-ai: chat tool %s failed', tool.name)
        ok, result = False, {'error': 'This could not be looked up. Something went wrong.'}
    ctx.steps.append(
        {
            'tool': tool.name,
            'label': label,
            'ok': ok,
            'summary': text.one_line(str(result.get('summary') or result.get('error') or ''), 240),
        }
    )
    return ok, result


def render(name: str, result: dict[str, Any]) -> str:
    """A result as the model gets it: JSON inside a block that marks it as data.

    What a tool returns is read from the inventory: part descriptions, notes,
    names. It can hold anything, so it is wrapped like every other record text.
    """
    body = json.dumps(result, ensure_ascii=False, default=str)
    body, _cut = guard.clip(body, MAX_RESULT_CHARS)
    return guard.wrap_untrusted(name, body)
