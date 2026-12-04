"""Questions about the inventory, as a form that is checked before anything runs.

The model never writes SQL and never names a database column. It fills in a
small form: which kind of record, which conditions, how to sort, and for a
report what to count and how to group. This module holds the list of every
field that may be used. A form is checked against that list, value by value,
and only a form that passes is turned into a database query (``queries.py``).

One rule matters most: a condition that cannot be checked is never dropped.
Leaving out "less than 10 in stock" would answer another question, so the
whole form is refused instead. A column or a sort order that is unknown is
harmless and is simply left out.

Pure Python: nothing here needs Django.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

TEXT = 'text'
PATH = 'path'  # a place in a tree, such as a category: "Electronics/Passives"
NUMBER = 'number'
BOOL = 'bool'
DATE = 'date'
CHOICE = 'choice'

# What may be asked of each kind of field.
OPS: dict[str, tuple[str, ...]] = {
    TEXT: ('is', 'is_not', 'contains', 'starts_with', 'is_empty', 'is_not_empty'),
    PATH: ('is', 'under', 'contains', 'is_empty', 'is_not_empty'),
    NUMBER: ('is', 'is_not', 'gt', 'gte', 'lt', 'lte'),
    BOOL: ('is',),
    DATE: (
        'is',
        'before',
        'after',
        'in_last_days',
        'in_next_days',
        'is_empty',
        'is_not_empty',
    ),
    CHOICE: ('is', 'is_not'),
}
ALL_OPS = tuple(dict.fromkeys(op for ops in OPS.values() for op in ops))
NO_VALUE = ('is_empty', 'is_not_empty')

MEASURES = ('count', 'sum', 'avg', 'min', 'max')
BUCKETS = ('day', 'week', 'month', 'quarter', 'year')
CHARTS = ('bar', 'line', 'share', 'table')
ORDERS = ('value_desc', 'value_asc', 'label_asc')

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_GROUPS = 50
DEFAULT_GROUPS = 20
# A time line shows this many steps at most, the newest ones.
MAX_STEPS = 60
MAX_CONDITIONS = 12
MAX_COLUMNS = 8
MAX_TEXT = 200
MAX_DAYS = 3650


class SpecError(Exception):
    """A form that cannot be run. The message is shown to the person who asked."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Field:
    """One thing that can be asked about a kind of record."""

    key: str
    label: str
    kind: str
    # Where the value lives: a Django lookup path, or "@name" for a value that
    # ``queries.py`` works out (such as the stock on hand of a part).
    path: str = ''
    choices: tuple[str, ...] = ()
    # A few words for the model about what the field means.
    help: str = ''
    # A report may group by this field, or add it up.
    group: bool = False
    measure: bool = False
    # Shown with a result that adds this field up.
    caution: str = ''

    @property
    def source(self) -> str:
        """The lookup path, which is the key unless another one is given."""
        return self.path or self.key


@dataclass(frozen=True)
class Entity:
    """A kind of record questions can be about."""

    key: str
    # How it is called in a sentence: "parts".
    label: str
    # The record type its view permission is checked on, and that links open.
    model: str
    fields: tuple[Field, ...]
    columns: tuple[str, ...]
    # Field and direction used when the form names no order.
    order: tuple[str, bool]
    help: str = ''
    by_key: dict[str, Field] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Index the fields by key."""
        object.__setattr__(self, 'by_key', {item.key: item for item in self.fields})


_MONEY = 'Amounts in different currencies are added up as they are, without conversion.'

_PO_STATUS = ('pending', 'placed', 'on hold', 'complete', 'cancelled', 'lost', 'returned')
_SO_STATUS = (
    'pending',
    'in progress',
    'shipped',
    'on hold',
    'complete',
    'cancelled',
    'lost',
    'returned',
)
_BUILD_STATUS = ('pending', 'production', 'on hold', 'cancelled', 'complete')
_STOCK_STATUS = (
    'ok',
    'attention',
    'damaged',
    'destroyed',
    'rejected',
    'lost',
    'quarantined',
    'returned',
)

ENTITIES: dict[str, Entity] = {
    entity.key: entity
    for entity in (
        Entity(
            key='part',
            label='parts',
            model='part',
            help='The catalogue: one record per kind of item.',
            columns=('name', 'description', 'category', 'in_stock'),
            order=('name', False),
            fields=(
                Field('name', 'Part', TEXT),
                Field('ipn', 'IPN', TEXT, 'IPN', help='internal part number'),
                Field('description', 'Description', TEXT),
                Field('keywords', 'Keywords', TEXT),
                Field(
                    'category',
                    'Category',
                    PATH,
                    'category__pathstring',
                    group=True,
                    help='full path, such as "Electronics/Passives/Resistors"',
                ),
                Field('units', 'Units', TEXT, group=True),
                Field(
                    'in_stock',
                    'In stock',
                    NUMBER,
                    '@in_stock',
                    measure=True,
                    help=(
                        'quantity on hand, all locations together, variants included; '
                        'to add up stock over many parts use stock and its quantity'
                    ),
                    caution=(
                        'The stock of a template part includes its variants, so a total '
                        'over parts can count the same stock twice.'
                    ),
                ),
                Field('minimum_stock', 'Minimum stock', NUMBER, help='the level set on the part'),
                Field(
                    'below_minimum',
                    'Below minimum',
                    BOOL,
                    '@below_minimum',
                    group=True,
                    help='a minimum is set and the stock on hand is under it',
                ),
                Field('active', 'Active', BOOL, group=True),
                Field('assembly', 'Assembly', BOOL, group=True, help='is built from other parts'),
                Field(
                    'component', 'Component', BOOL, group=True, help='can be used in an assembly'
                ),
                Field('purchaseable', 'Purchaseable', BOOL, group=True),
                Field('salable', 'Salable', BOOL, group=True),
                Field('trackable', 'Trackable', BOOL, group=True, help='has serial numbers'),
                Field('virtual', 'Virtual', BOOL, group=True),
                Field('is_template', 'Template', BOOL, group=True),
                Field('created', 'Created', DATE, 'creation_date', group=True),
            ),
        ),
        Entity(
            key='stock',
            label='stock items',
            model='stockitem',
            help='What is physically there: one record per batch, serial or pile in a place.',
            columns=('part', 'location', 'quantity', 'batch', 'status'),
            order=('part', False),
            fields=(
                Field('part', 'Part', TEXT, 'part__name', group=True),
                Field(
                    'category',
                    'Category',
                    PATH,
                    'part__category__pathstring',
                    group=True,
                    help='category of the part, as a full path',
                ),
                Field(
                    'location',
                    'Location',
                    PATH,
                    'location__pathstring',
                    group=True,
                    help='full path, such as "Factory/Storage Room A"',
                ),
                Field('quantity', 'Quantity', NUMBER, measure=True),
                Field('batch', 'Batch', TEXT, group=True),
                Field('serial', 'Serial', TEXT),
                Field('status', 'Status', CHOICE, choices=_STOCK_STATUS, group=True),
                Field(
                    'available',
                    'Available',
                    BOOL,
                    '@available',
                    group=True,
                    help='on hand and usable: not sold, installed, consumed or still being built',
                ),
                Field('expiry_date', 'Expires', DATE, group=True),
                Field(
                    'expired',
                    'Expired',
                    BOOL,
                    '@expired',
                    group=True,
                    help='available, with an expiry date in the past',
                ),
                Field('updated', 'Updated', DATE, group=True),
                Field('stocktake_date', 'Last counted', DATE, group=True),
                Field('supplier', 'Supplier', TEXT, 'supplier_part__supplier__name', group=True),
                Field('purchase_price', 'Unit price', NUMBER, measure=True, caution=_MONEY),
                Field(
                    'value',
                    'Value',
                    NUMBER,
                    '@value',
                    measure=True,
                    caution=_MONEY,
                    help='quantity times unit price',
                ),
            ),
        ),
        Entity(
            key='purchase_order',
            label='purchase orders',
            model='purchaseorder',
            help='Orders placed with suppliers.',
            columns=('reference', 'supplier', 'status', 'target_date', 'total_price'),
            order=('created', True),
            fields=(
                Field('reference', 'Order', TEXT),
                Field('supplier', 'Supplier', TEXT, 'supplier__name', group=True),
                Field('description', 'Description', TEXT),
                Field('status', 'Status', CHOICE, choices=_PO_STATUS, group=True),
                Field(
                    'open',
                    'Open',
                    BOOL,
                    '@open',
                    group=True,
                    help='pending, placed or on hold: not finished',
                ),
                Field(
                    'overdue',
                    'Overdue',
                    BOOL,
                    '@overdue',
                    group=True,
                    help='open, with a target date in the past',
                ),
                Field('created', 'Created', DATE, 'creation_date', group=True),
                Field('issued', 'Issued', DATE, 'issue_date', group=True),
                Field('target_date', 'Target date', DATE, group=True),
                Field('completed', 'Completed', DATE, 'complete_date', group=True),
                Field('total_price', 'Value', NUMBER, measure=True, caution=_MONEY),
                Field('currency', 'Currency', TEXT, 'total_price_currency', group=True),
            ),
        ),
        Entity(
            key='sales_order',
            label='sales orders',
            model='salesorder',
            help='Orders from customers.',
            columns=('reference', 'customer', 'status', 'target_date', 'total_price'),
            order=('created', True),
            fields=(
                Field('reference', 'Order', TEXT),
                Field('customer', 'Customer', TEXT, 'customer__name', group=True),
                Field('description', 'Description', TEXT),
                Field('status', 'Status', CHOICE, choices=_SO_STATUS, group=True),
                Field(
                    'open',
                    'Open',
                    BOOL,
                    '@open',
                    group=True,
                    help='pending, in progress, shipped or on hold: not finished',
                ),
                Field(
                    'overdue',
                    'Overdue',
                    BOOL,
                    '@overdue',
                    group=True,
                    help='open, with a target date in the past',
                ),
                Field('created', 'Created', DATE, 'creation_date', group=True),
                Field('target_date', 'Target date', DATE, group=True),
                Field('shipped', 'Shipped', DATE, 'shipment_date', group=True),
                Field('total_price', 'Value', NUMBER, measure=True, caution=_MONEY),
                Field('currency', 'Currency', TEXT, 'total_price_currency', group=True),
            ),
        ),
        Entity(
            key='build_order',
            label='build orders',
            model='build',
            help='Orders to make an assembly.',
            columns=('reference', 'part', 'quantity', 'completed', 'status', 'target_date'),
            order=('created', True),
            fields=(
                Field('reference', 'Order', TEXT),
                Field('title', 'Title', TEXT),
                Field('part', 'Part', TEXT, 'part__name', group=True),
                Field('quantity', 'Quantity', NUMBER, measure=True, help='number to build'),
                Field('completed', 'Completed', NUMBER, measure=True, help='number built so far'),
                Field('status', 'Status', CHOICE, choices=_BUILD_STATUS, group=True),
                Field(
                    'active',
                    'Active',
                    BOOL,
                    '@active',
                    group=True,
                    help='pending, in production or on hold: not finished',
                ),
                Field(
                    'overdue',
                    'Overdue',
                    BOOL,
                    '@overdue',
                    group=True,
                    help='active, with a target date in the past',
                ),
                Field('priority', 'Priority', NUMBER),
                Field('created', 'Created', DATE, 'creation_date', group=True),
                Field('target_date', 'Target date', DATE, group=True),
                Field('finished', 'Finished', DATE, 'completion_date', group=True),
            ),
        ),
    )
}


# --- the checked form -----------------------------------------------------------


@dataclass(frozen=True)
class Condition:
    """One checked condition. ``value`` has the type of the field."""

    field: Field
    op: str
    value: Any = None


@dataclass(frozen=True)
class Query:
    """A list of records: which, in what order, and what to show of each."""

    entity: Entity
    conditions: tuple[Condition, ...]
    sort: tuple[tuple[Field, bool], ...]
    limit: int
    columns: tuple[Field, ...]


@dataclass(frozen=True)
class Report:
    """One number per group: what is counted or added up, and by what."""

    entity: Entity
    conditions: tuple[Condition, ...]
    group: Field | None
    bucket: str
    measure: str
    measure_field: Field | None
    chart: str
    order: str
    limit: int


def _get(raw: Any, key: str, default: Any = None) -> Any:
    """Read from a dict or from an object (a parsed model answer)."""
    if isinstance(raw, dict):
        return raw.get(key, default)
    return getattr(raw, key, default)


def _words(value: Any) -> str:
    return ' '.join(str(value if value is not None else '').replace('_', ' ').split())


def _entity(raw: Any) -> Entity:
    key = _words(_get(raw, 'entity')).lower().replace(' ', '_')
    entity = ENTITIES.get(key)
    if entity is None:
        known = ', '.join(item.label for item in ENTITIES.values())
        raise SpecError(f'Questions can be about {known}.')
    return entity


def _field(entity: Entity, key: Any) -> Field | None:
    return entity.by_key.get(_words(key).lower().replace(' ', '_'))


_NUMBER = re.compile(r'^[+-]?\d+(\.\d+)?$')
_TRUE = ('true', 'yes', 'y', '1')
_FALSE = ('false', 'no', 'n', '0')


def _number(text: str, item: Field) -> Decimal:
    cleaned = text.replace(',', '').replace(' ', '')
    if not _NUMBER.match(cleaned):
        raise SpecError(f'"{text}" is not a number ({item.label}).')
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:  # pragma: no cover - the pattern guards this
        raise SpecError(f'"{text}" is not a number ({item.label}).') from exc


def _date(text: str, item: Field, today: date) -> date:
    lowered = text.lower()
    if lowered in ('today', 'now'):
        return today
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise SpecError(f'"{text}" is not a date ({item.label}). Use YYYY-MM-DD.') from exc


def _days(text: str, item: Field) -> int:
    if not text.isdigit() or not 1 <= int(text) <= MAX_DAYS:
        raise SpecError(f'"{text}" is not a number of days ({item.label}).')
    return int(text)


def _value(item: Field, op: str, raw: Any, today: date) -> Any:
    """The value of a condition with the type of its field. Raises ``SpecError``."""
    if op in NO_VALUE:
        return None
    # A value is taken as typed: "R_10K" keeps its underscore.
    text = ' '.join(str(raw if raw is not None else '').split())
    if not text:
        raise SpecError(f'The condition on {item.label} has no value.')
    if len(text) > MAX_TEXT:
        raise SpecError(f'The value for {item.label} is too long.')
    if item.kind == NUMBER:
        return _number(text, item)
    if item.kind == BOOL:
        lowered = text.lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        raise SpecError(f'{item.label} is yes or no, not "{text}".')
    if item.kind == DATE:
        if op in ('in_last_days', 'in_next_days'):
            return _days(text, item)
        return _date(text, item, today)
    if item.kind == CHOICE:
        lowered = text.lower().replace('_', ' ')
        if lowered not in item.choices:
            raise SpecError(f'{item.label} is one of: {", ".join(item.choices)}. "{text}" is not.')
        return lowered
    if item.kind == PATH:
        return text.strip('/')
    return text


def _conditions(entity: Entity, raw: Any, today: date) -> tuple[Condition, ...]:
    entries = list(_get(raw, 'conditions') or [])
    if len(entries) > MAX_CONDITIONS:
        raise SpecError(f'At most {MAX_CONDITIONS} conditions.')
    checked: list[Condition] = []
    for entry in entries:
        item = _field(entity, _get(entry, 'field'))
        if item is None:
            # Never dropped: without it the answer would be to another question.
            raise SpecError(
                f'"{_words(_get(entry, "field"))}" is not something {entity.label} '
                'can be filtered by.'
            )
        op = _words(_get(entry, 'op')).lower().replace(' ', '_')
        if op not in OPS[item.kind]:
            raise SpecError(f'{item.label} cannot be compared with "{op}".')
        checked.append(Condition(item, op, _value(item, op, _get(entry, 'value'), today)))
    return tuple(checked)


def _limit(raw: Any, default: int, highest: int) -> int:
    value = _get(raw, 'limit')
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return default
    return min(value, highest)


def check_query(raw: Any, today: date) -> Query:
    """Check a list form. Raises :class:`SpecError` when it cannot be run."""
    entity = _entity(raw)
    conditions = _conditions(entity, raw, today)

    sort: list[tuple[Field, bool]] = []
    for entry in list(_get(raw, 'sort') or [])[:3]:
        item = _field(entity, _get(entry, 'field'))
        if item is not None and item not in [earlier for earlier, _desc in sort]:
            sort.append((item, _words(_get(entry, 'direction')).lower().startswith('desc')))
    if not sort:
        item = entity.by_key[entity.order[0]]
        sort.append((item, entity.order[1]))

    columns: list[Field] = []
    for key in list(_get(raw, 'columns') or []):
        item = _field(entity, key)
        if item is not None and item not in columns:
            columns.append(item)
    if not columns:
        columns = [entity.by_key[key] for key in entity.columns]
    # What a condition or the order is about is worth seeing in the table.
    for item in [*(condition.field for condition in conditions), *(f for f, _d in sort)]:
        if item not in columns and len(columns) < MAX_COLUMNS:
            columns.append(item)

    return Query(
        entity=entity,
        conditions=conditions,
        sort=tuple(sort),
        limit=_limit(raw, DEFAULT_LIMIT, MAX_LIMIT),
        columns=tuple(columns[:MAX_COLUMNS]),
    )


def check_report(raw: Any, today: date) -> Report:
    """Check a report form. Raises :class:`SpecError` when it cannot be run."""
    entity = _entity(raw)
    conditions = _conditions(entity, raw, today)

    group = None
    group_key = _words(_get(raw, 'group_by'))
    if group_key:
        group = _field(entity, group_key)
        if group is None or not group.group:
            raise SpecError(f'{entity.label.capitalize()} cannot be grouped by "{group_key}".')
    bucket = _words(_get(raw, 'bucket')).lower()
    if group is not None and group.kind == DATE:
        bucket = bucket if bucket in BUCKETS else 'month'
    else:
        bucket = ''

    measure = _words(_get(raw, 'measure')).lower() or 'count'
    if measure not in MEASURES:
        raise SpecError(f'A report can show: {", ".join(MEASURES)}. Not "{measure}".')
    measure_field = None
    if measure != 'count':
        key = _words(_get(raw, 'measure_field'))
        measure_field = _field(entity, key)
        if measure_field is None or not measure_field.measure:
            usable = ', '.join(item.label for item in entity.fields if item.measure)
            raise SpecError(
                f'"{key}" cannot be added up for {entity.label}. Usable: {usable or "nothing"}.'
            )

    dated = group is not None and group.kind == DATE
    chart = _words(_get(raw, 'chart')).lower()
    if chart not in CHARTS:
        chart = 'line' if dated else 'bar'
    if group is None:
        # One number is not a chart.
        chart = 'table'
    elif chart == 'share' and dated:
        chart = 'line'
    elif chart == 'share' and measure not in ('count', 'sum'):
        # Averages and extremes are not parts of a whole.
        chart = 'bar'
    order = _words(_get(raw, 'order')).lower().replace(' ', '_')
    if order not in ORDERS:
        order = 'value_desc'
    if dated:
        # A time line is read from left to right.
        order = 'label_asc'

    return Report(
        entity=entity,
        conditions=conditions,
        group=group,
        bucket=bucket,
        measure=measure,
        measure_field=measure_field,
        chart=chart,
        order=order,
        # How far back a time line goes is a condition on the date, not a limit.
        limit=MAX_STEPS if dated else _limit(raw, DEFAULT_GROUPS, MAX_GROUPS),
    )


# --- saying what ran, in words ---------------------------------------------------

_OP_WORDS = {
    'is': 'is',
    'is_not': 'is not',
    'contains': 'contains',
    'starts_with': 'starts with',
    'under': 'is in or under',
    'gt': 'is more than',
    'gte': 'is at least',
    'lt': 'is less than',
    'lte': 'is at most',
    'before': 'is before',
    'after': 'is after',
    'is_empty': 'is empty',
    'is_not_empty': 'is not empty',
}


def show(value: Any) -> str:
    """A value as it is written in a sentence or a table."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, Decimal):
        text = format(value, 'f')
        return text.rstrip('0').rstrip('.') if '.' in text else text
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def describe_condition(condition: Condition) -> str:
    """One condition in words: "In stock is less than 100"."""
    label, op, value = condition.field.label, condition.op, condition.value
    if op in NO_VALUE:
        return f'{label} {_OP_WORDS[op]}'
    if op == 'in_last_days':
        return f'{label} is in the last {value} days'
    if op == 'in_next_days':
        return f'{label} is in the next {value} days'
    if condition.field.kind == BOOL:
        return label if value else f'not {label[:1].lower()}{label[1:]}'
    quoted = f'"{show(value)}"' if condition.field.kind in (TEXT, PATH, CHOICE) else show(value)
    return f'{label} {_OP_WORDS[op]} {quoted}'


def _where(conditions: tuple[Condition, ...]) -> str:
    if not conditions:
        return ''
    return ' where ' + ' and '.join(describe_condition(item) for item in conditions)


# Words for an order, by kind of field: (ascending, descending).
_SORT_TEXT = ('A to Z', 'Z to A')
_SORT_WORDS = {
    NUMBER: ('lowest first', 'highest first'),
    DATE: ('earliest first', 'latest first'),
    BOOL: ('no first', 'yes first'),
}


def describe_query(query: Query, limits: bool = True) -> str:
    """The list that ran, in one sentence. ``limits`` adds how many lines at most."""
    order = ', '.join(
        f'{item.label} ({_SORT_WORDS.get(item.kind, _SORT_TEXT)[desc]})'
        for item, desc in query.sort
    )
    text = f'{query.entity.label.capitalize()}{_where(query.conditions)}, sorted by {order}.'
    return f'{text} At most {query.limit} lines.' if limits else text


_MEASURE_WORDS = {
    'sum': 'Total',
    'avg': 'Average',
    'min': 'Lowest',
    'max': 'Highest',
}


def _lower(label: str) -> str:
    """A label inside a sentence: "Category" becomes "category", "IPN" stays."""
    return label if label[:2].isupper() else f'{label[:1].lower()}{label[1:]}'


def measure_label(report: Report) -> str:
    """What the number of a report is: "Number of parts", "Total quantity"."""
    if report.measure == 'count' or report.measure_field is None:
        return f'Number of {report.entity.label}'
    return f'{_MEASURE_WORDS[report.measure]} {_lower(report.measure_field.label)}'


def group_label(report: Report) -> str:
    """What a report is grouped by: "Category", "Created (month)"."""
    if report.group is None:
        return ''
    if report.bucket:
        return f'{report.bucket.capitalize()} ({_lower(report.group.label)})'
    return report.group.label


def describe_report(report: Report, limits: bool = True) -> str:
    """The report that ran, in one sentence. ``limits`` adds how many groups at most."""
    text = measure_label(report)
    if report.measure != 'count':
        text += f' of {report.entity.label}'
    text += _where(report.conditions)
    if report.group is None:
        return f'{text}.'
    text += f', by {_lower(group_label(report))}.'
    if not limits:
        return text
    if report.bucket:
        return f'{text} The newest {report.limit} {report.bucket}s at most.'
    return f'{text} At most {report.limit} groups.'


def _condition_forms(conditions: tuple[Condition, ...]) -> list[dict[str, str]]:
    return [
        {'field': item.field.key, 'op': item.op, 'value': show(item.value)} for item in conditions
    ]


def query_form(query: Query) -> dict[str, Any]:
    """The checked list form as plain data, to show exactly what ran."""
    return {
        'entity': query.entity.key,
        'conditions': _condition_forms(query.conditions),
        'sort': [
            {'field': item.key, 'direction': 'desc' if desc else 'asc'} for item, desc in query.sort
        ],
        'limit': query.limit,
        'columns': [item.key for item in query.columns],
    }


def report_form(report: Report) -> dict[str, Any]:
    """The checked report form as plain data, to show exactly what ran."""
    return {
        'entity': report.entity.key,
        'conditions': _condition_forms(report.conditions),
        'group_by': report.group.key if report.group else '',
        'bucket': report.bucket,
        'measure': report.measure,
        'measure_field': report.measure_field.key if report.measure_field else '',
        'chart': report.chart,
        'order': report.order,
        'limit': report.limit,
    }


def window(op: str, days: int, today: date) -> tuple[date, date]:
    """First and last day of "the last N days" or "the next N days"."""
    if op == 'in_last_days':
        return today - timedelta(days=days), today
    return today, today + timedelta(days=days)


# --- the list of fields, as the model reads it -----------------------------------


def catalogue() -> str:
    """Every kind of record and field, as text for the system prompt.

    The text only depends on this file, so it is the same for every call.
    """
    lines: list[str] = []
    for entity in ENTITIES.values():
        lines.append(f'{entity.key}: {entity.help}')
        for item in entity.fields:
            notes = [item.kind]
            if item.choices:
                notes.append('one of ' + ', '.join(item.choices))
            if item.group:
                notes.append('can group')
            if item.measure:
                notes.append('can add up')
            if item.help:
                notes.append(item.help)
            lines.append(f'  - {item.key} ({"; ".join(notes)})')
    return '\n'.join(lines)


def operators() -> str:
    """The comparisons each kind of field allows, as text for the system prompt."""
    return '\n'.join(f'- {kind}: {", ".join(ops)}' for kind, ops in OPS.items())
