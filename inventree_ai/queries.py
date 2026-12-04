"""Run a checked question form against the database.

Only a form that passed :mod:`inventree_ai.specs` gets here, so every field,
comparison and value is known. The query is built with Django's ORM from that
form. No SQL is written by hand and nothing typed by a person or produced by
the model ever becomes part of a query except as a bound value.

Every run is read-only and checks that the user may view that kind of record.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db import models
from django.db.models import (
    Avg,
    BooleanField,
    Case,
    Count,
    DecimalField,
    ExpressionWrapper,
    F,
    Max,
    Min,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Trunc
from rest_framework.exceptions import PermissionDenied

from . import compat, records, specs

# Prefix of the values this module works out and adds to a query.
COMPUTED = 'ai_'
NO_GROUP = '(none)'


def today() -> date:
    """Today's date, in the server's time zone."""
    from django.conf import settings
    from django.utils import timezone

    return timezone.localdate() if settings.USE_TZ else date.today()


def allowed(user: Any) -> list[str]:
    """Keys of the kinds of record this user may ask about."""
    return [
        entity.key
        for entity in specs.ENTITIES.values()
        if compat.user_can(user, records.model_class(entity.model), 'view')
    ]


def _flag(condition: Q) -> Case:
    return Case(
        When(condition, then=Value(True)), default=Value(False), output_field=BooleanField()
    )


def _part_stock() -> Any:
    """Stock on hand of a part, its variants included (as InvenTree counts it)."""
    from stock.models import StockItem

    on_hand = (
        StockItem.objects.filter(
            StockItem.IN_STOCK_FILTER,
            part__tree_id=OuterRef('tree_id'),
            part__lft__gte=OuterRef('lft'),
            part__rght__lte=OuterRef('rght'),
        )
        .order_by()
        .values('part__tree_id')
        .annotate(total=Sum('quantity'))
        .values('total')
    )
    return Coalesce(
        Subquery(on_hand[:1], output_field=DecimalField()),
        Value(Decimal(0)),
        output_field=DecimalField(),
    )


def _base(entity: specs.Entity, on: date) -> Any:
    """All records of a kind, with the worked-out values added."""
    model = records.model_class(entity.model)
    found = model.objects.all()
    if entity.key == 'part':
        found = found.annotate(ai_in_stock=_part_stock())
        return found.annotate(
            ai_below_minimum=_flag(Q(minimum_stock__gt=0, ai_in_stock__lt=F('minimum_stock')))
        )
    if entity.key == 'stock':
        available = model.IN_STOCK_FILTER
        return found.annotate(
            ai_available=_flag(available),
            ai_expired=_flag(available & Q(expiry_date__lt=on)),
            ai_value=ExpressionWrapper(
                F('quantity') * F('purchase_price'), output_field=DecimalField()
            ),
        )
    codes = compat.open_status_codes(entity.key)
    still_open = Q(status__in=codes)
    name = 'ai_active' if entity.key == 'build_order' else 'ai_open'
    return found.annotate(
        **{
            name: _flag(still_open),
            'ai_overdue': _flag(still_open & Q(target_date__lt=on)),
        }
    )


def _source(item: specs.Field) -> str:
    """The name a field has in a query."""
    path = item.source
    return COMPUTED + path[1:] if path.startswith('@') else path


def _is_datetime(entity: specs.Entity, item: specs.Field) -> bool:
    if item.source.startswith('@') or '__' in item.source:
        return False
    model = records.model_class(entity.model)
    return isinstance(model._meta.get_field(item.source), models.DateTimeField)


def _status_codes(entity: specs.Entity) -> dict[str, int]:
    return compat.status_codes(entity.key)


def _condition(entity: specs.Entity, condition: specs.Condition, on: date) -> Q:
    """One checked condition as a database filter."""
    item, op, value = condition.field, condition.op, condition.value
    name = _source(item)
    if op in specs.NO_VALUE:
        empty = Q(**{f'{name}__isnull': True})
        if item.kind in (specs.TEXT, specs.PATH):
            empty |= Q(**{name: ''})
        return empty if op == 'is_empty' else ~empty

    if item.kind == specs.TEXT:
        lookup = {
            'is': 'iexact',
            'is_not': 'iexact',
            'contains': 'icontains',
            'starts_with': 'istartswith',
        }[op]
        match = Q(**{f'{name}__{lookup}': value})
        return ~match if op == 'is_not' else match
    if item.kind == specs.PATH:
        if op == 'contains':
            return Q(**{f'{name}__icontains': value})
        match = Q(**{f'{name}__iexact': value})
        if op == 'under':
            match |= Q(**{f'{name}__istartswith': f'{value}/'})
        return match
    if item.kind == specs.NUMBER:
        if op == 'is_not':
            return ~Q(**{name: value})
        return Q(**{name if op == 'is' else f'{name}__{op}': value})
    if item.kind == specs.BOOL:
        return Q(**{name: value})
    if item.kind == specs.CHOICE:
        code = _status_codes(entity).get(value)
        if code is None:
            # A status this InvenTree does not have matches nothing.
            return Q(pk__in=[])
        match = Q(**{name: code})
        return ~match if op == 'is_not' else match

    # Dates. A date-and-time field is compared by its day.
    day = f'{name}__date' if _is_datetime(entity, item) else name
    if op in ('in_last_days', 'in_next_days'):
        first, last = specs.window(op, value, on)
        return Q(**{f'{day}__gte': first, f'{day}__lte': last})
    lookup = {'is': '', 'before': '__lt', 'after': '__gt'}[op]
    return Q(**{f'{day}{lookup}': value})


def _filtered(entity: specs.Entity, conditions: tuple[specs.Condition, ...], on: date) -> Any:
    found = _base(entity, on)
    for condition in conditions:
        found = found.filter(_condition(entity, condition, on))
    return found


def _check_access(entity: specs.Entity, user: Any) -> None:
    if not compat.user_can(user, records.model_class(entity.model), 'view'):
        raise PermissionDenied(f'You do not have permission to view {entity.label}.')


def _cell(entity: specs.Entity, item: specs.Field, value: Any) -> Any:
    """A value as it goes into the table: text, a yes or no, or nothing."""
    if value is None:
        return None
    if item.kind == specs.BOOL:
        return bool(value)
    if item.kind == specs.CHOICE:
        names = {code: name for name, code in _status_codes(entity).items()}
        return names.get(value, str(value)).capitalize()
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (Decimal, float)):
        return specs.show(Decimal(str(value)).quantize(Decimal('0.0001')))
    return str(value)


def run_query(query: specs.Query, user: Any, on: date | None = None) -> dict[str, Any]:
    """The lines a list form asks for, as a table."""
    entity = query.entity
    _check_access(entity, user)
    on = on or today()
    found = _filtered(entity, query.conditions, on)
    total = found.count()

    order = []
    for item, descending in query.sort:
        name = F(_source(item))
        order.append(name.desc(nulls_last=True) if descending else name.asc(nulls_last=True))
    found = found.order_by(*order, 'pk')

    names = [_source(item) for item in query.columns]
    rows = [
        {
            'pk': line[0],
            'cells': [
                _cell(entity, item, value)
                for item, value in zip(query.columns, line[1:], strict=True)
            ],
        }
        for line in found.values_list('pk', *names)[: query.limit]
    ]
    return {
        'entity': entity.key,
        'model': entity.model,
        'columns': [
            {'key': item.key, 'label': item.label, 'kind': item.kind} for item in query.columns
        ],
        'rows': rows,
        'total': total,
        'shown': len(rows),
    }


_AGGREGATES = {'sum': Sum, 'avg': Avg, 'min': Min, 'max': Max}


def _group_text(report: specs.Report, value: Any) -> str:
    """The name of one group, as it is shown on the chart."""
    item = report.group
    if value is None or value == '':
        return NO_GROUP
    if item is None:
        return ''
    if item.kind == specs.BOOL:
        return 'Yes' if value else 'No'
    if item.kind == specs.CHOICE:
        names = {code: name for name, code in _status_codes(report.entity).items()}
        return names.get(value, str(value)).capitalize()
    if isinstance(value, (date, datetime)):
        if report.bucket == 'year':
            return f'{value.year}'
        if report.bucket == 'quarter':
            return f'{value.year} Q{(value.month - 1) // 3 + 1}'
        if report.bucket == 'month':
            return f'{value.year}-{value.month:02d}'
        return value.isoformat()[:10]
    return str(value)


def _number(value: Any) -> float:
    return round(float(value or 0), 4)


def _next_step(day: date, bucket: str) -> date:
    """The first day of the time step after the one that starts on ``day``."""
    if bucket in ('day', 'week'):
        return day + timedelta(days=1 if bucket == 'day' else 7)
    months = {'month': 1, 'quarter': 3, 'year': 12}[bucket]
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _time_line(report: specs.Report, grouped: Any) -> tuple[list[dict[str, Any]], bool]:
    """The newest time steps of a report, oldest first, and whether older ones were cut.

    A step in which nothing happened has no row in the database. For a count
    or a total it is added as zero, so that a quiet month shows as a dip and
    not as a straight line between its neighbours.
    """
    lines = list(grouped.order_by(F('ai_group').desc(nulls_last=True))[: report.limit + 1])
    cut = len(lines) > report.limit
    lines = lines[: report.limit]
    dated = sorted(
        (line for line in lines if line['ai_group'] is not None), key=lambda line: line['ai_group']
    )
    undated = [line for line in lines if line['ai_group'] is None]
    rows: list[dict[str, Any]] = []
    if dated and report.measure in ('count', 'sum'):
        values = {_day(line['ai_group']): line['ai_value'] for line in dated}
        step, last = min(values), max(values)
        while step <= last:
            rows.append({'label': _group_text(report, step), 'value': _number(values.get(step))})
            step = _next_step(step, report.bucket)
        cut = cut or len(rows) > report.limit
        rows = rows[-report.limit :]
    else:
        rows = [
            {'label': _group_text(report, line['ai_group']), 'value': _number(line['ai_value'])}
            for line in dated
        ]
    rows += [{'label': NO_GROUP, 'value': _number(line['ai_value'])} for line in undated]
    return rows, cut


def _day(value: Any) -> date:
    return value.date() if isinstance(value, datetime) else value


def run_report(report: specs.Report, user: Any, on: date | None = None) -> dict[str, Any]:
    """One number per group, for a chart and a table."""
    entity = report.entity
    _check_access(entity, user)
    on = on or today()
    found = _filtered(entity, report.conditions, on)

    if report.measure == 'count' or report.measure_field is None:
        amount: Any = Count('pk')
    else:
        amount = _AGGREGATES[report.measure](_source(report.measure_field))

    outcome: dict[str, Any] = {
        'entity': entity.key,
        'measure': specs.measure_label(report),
        'group': specs.group_label(report),
        'chart': report.chart,
        'records': found.count(),
    }
    if report.measure_field is not None and report.measure_field.caution:
        outcome['caution'] = report.measure_field.caution

    if report.group is None:
        value = _number(found.aggregate(value=amount)['value'])
        outcome.update(rows=[{'label': 'All', 'value': value}], groups=1, total=value)
        return outcome

    name = _source(report.group)
    if report.bucket:
        key: Any = Trunc(name, report.bucket, output_field=models.DateField())
    elif report.group.kind in (specs.TEXT, specs.PATH):
        # No text and empty text are one group, not two.
        key = Coalesce(F(name), Value(''), output_field=models.CharField())
    else:
        key = F(name)
    grouped = found.annotate(ai_group=key).values('ai_group').annotate(ai_value=amount)
    by_name: list[Any] = [F('ai_group').asc(nulls_last=True)]
    if not report.bucket and report.group.kind in (specs.TEXT, specs.PATH):
        # Records without a name come last, not first.
        by_name.insert(0, Case(When(ai_group='', then=Value(1)), default=Value(0)))
    order = {
        'value_desc': [F('ai_value').desc(nulls_last=True), *by_name],
        'value_asc': [F('ai_value').asc(nulls_last=True), *by_name],
        'label_asc': by_name,
    }[report.order]
    grouped = grouped.order_by(*order)

    groups = grouped.count()
    if report.bucket:
        rows, cut = _time_line(report, grouped)
        outcome.update(steps=report.bucket, cut=cut)
    else:
        rows = [
            {'label': _group_text(report, line['ai_group']), 'value': _number(line['ai_value'])}
            for line in grouped[: report.limit]
        ]
    outcome.update(rows=rows, groups=groups)
    if report.measure in ('count', 'sum'):
        # A share of the whole only means something for things that add up.
        outcome['total'] = _number(found.aggregate(value=amount)['value'])
    return outcome
