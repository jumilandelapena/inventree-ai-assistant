"""Mock answers for questions and reports in plain words (features 10 and 11).

The real model understands a question. The mock looks for known words and
shapes: a kind of record, a category or supplier named in the request, "less
than 100", "overdue", "in the next 30 days", "per category". That is enough
for the usual questions about stock and orders, and it says so plainly when a
question has nothing it knows.

Like the model, the mock only fills in the form. The form is checked and run
by the same code either way.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from .. import specs
from .mock import MOCK_NOTE, _singular

HELP = (
    'The mock backend understands simple questions about parts, stock items, '
    'purchase orders, sales orders and build orders, such as "resistors with '
    'less than 100 in stock" or "overdue purchase orders". Add a Claude API key '
    'in the plugin settings to ask in your own words.'
)

_COMPARE = re.compile(
    r'\b(less than|fewer than|under|below|at most|no more than|up to|more than|over|'
    r'above|at least|exactly)\s+(\d[\d,]*(?:\.\d+)?)\b'
)
_COMPARE_OPS = {
    'less than': 'lt',
    'fewer than': 'lt',
    'under': 'lt',
    'below': 'lt',
    'at most': 'lte',
    'no more than': 'lte',
    'up to': 'lte',
    'more than': 'gt',
    'over': 'gt',
    'above': 'gt',
    'at least': 'gte',
    'exactly': 'is',
}
_PERIOD = re.compile(
    r'\b(last|past|previous|next|coming|within)\s+(?:the\s+)?(\d+)?\s*(day|week|month|quarter|year)s?\b'
)
_DAYS = {'day': 1, 'week': 7, 'month': 30, 'quarter': 91, 'year': 365}
_TOP = re.compile(
    r'\b(?:top|first|show|list)\s+(\d+)\b|'
    r'\b(\d+)\s+(?:largest|biggest|highest|lowest|smallest|oldest|newest|latest)\b'
)
_GROUP = re.compile(
    r'\b(?:by|per|for each|for every|in each|of each|in every|each|every)\s+'
    r'(part category|category|categories|stock location|location|supplier|customer|status|'
    r'part|batch|currency|unit|day|week|month|quarter|year)\b'
)
_WORD = re.compile(r'[a-z0-9]+')

# The number a comparison or "top 5" is about, when the question names none.
_MAIN_NUMBER = {
    'part': 'in_stock',
    'stock': 'quantity',
    'purchase_order': 'total_price',
    'sales_order': 'total_price',
    'build_order': 'quantity',
}
_OPEN_FIELD = {
    'purchase_order': 'open',
    'sales_order': 'open',
    'build_order': 'active',
}
_AMOUNT_WORDS = r'\b(quantity|quantities|how much|total stock|units|pieces)\b'
_STATUS_WORDS = {
    'completed': 'complete',
    'finished': 'complete',
    'canceled': 'cancelled',
    'in production': 'production',
    'quarantine': 'quarantined',
}
_PART_FLAGS = (
    (r'\bassembl', 'assembly'),
    (r'\bpurchas(e)?able', 'purchaseable'),
    (r'\b(salable|saleable|sellable)', 'salable'),
    (r'\b(trackable|serialized|serialised)', 'trackable'),
    (r'\btemplates?\b', 'is_template'),
    (r'\bvirtual', 'virtual'),
)
_PART_EMPTY = (
    (r'\b(without|no|missing)\s+(a\s+|an\s+)?description', 'description'),
    (r'\b(without|no|missing)\s+(a\s+|an\s+)?(ipn|internal part number)', 'ipn'),
    (r'\b(without|no|missing)\s+(a\s+|an\s+)?category|\buncategori[sz]ed', 'category'),
    (r'\b(without|no|missing)\s+(a\s+|any\s+)?keywords?', 'keywords'),
)


def _today(facts: dict[str, Any]) -> date:
    try:
        return date.fromisoformat(str(facts.get('today') or '')[:10])
    except ValueError:
        return date.today()


def _has(text: str, *patterns: str) -> bool:
    return any(re.search(pattern, text) for pattern in patterns)


def _entity(text: str, group: str) -> tuple[str, bool]:
    """The kind of record a question is about, and whether it said so itself."""
    if _has(text, r'\bpurchase orders?\b', r'\bpos?\b', r'\bspen[dt]\b', r'\bspending\b'):
        return 'purchase_order', True
    if _has(text, r'\bsales orders?\b', r'\bcustomer orders?\b', r'\brevenue\b'):
        return 'sales_order', True
    if _has(text, r'\bbuild orders?\b', r'\bbuilds?\b', r'\bproduction orders?\b'):
        return 'build_order', True
    if _has(text, r'\borders?\b'):
        if _has(text, r'\bcustomers?\b') or group == 'customer':
            return 'sales_order', True
        return 'purchase_order', True
    if _has(
        text,
        r'\bstock items?\b',
        r'\bbatch(es)?\b',
        r'\bserials?\b',
        r'\bexpir',
        r'\bdamaged\b',
        r'\bquarantin',
        r'\blocations?\b',
        r'\bstored\b',
        r"\bwhat( is|'s) in\b",
        r'\bworth\b',
        r'\bvalue\b',
        r'\bcounted\b',
    ):
        return 'stock', True
    if group in ('location', 'batch', 'part'):
        return 'stock', True
    if group == 'customer':
        return 'sales_order', True
    if group == 'supplier':
        return 'purchase_order', True
    return 'part', _has(text, r'\bparts?\b', r'\bcomponents?\b', r'\bitems?\b', r'\bstock\b')


def _named(text: str, names: list[Any], *, tree: bool) -> str:
    """The longest name from a list that the question mentions, or ''.

    For a tree (categories, locations) the last step of the path is what a
    person says: "resistors" for "Electronics/Passives/Resistors".
    """
    words = {_singular(word) for word in _WORD.findall(text)}
    best, best_size = '', 0
    for name in names:
        name = str(name or '').strip()
        said = name.rsplit('/', 1)[-1] if tree else name
        said_words = [_singular(word) for word in _WORD.findall(said.lower())]
        if not said_words:
            continue
        # One word is matched as a word, a longer name as it is written.
        found = said_words[0] in words if len(said_words) == 1 else said.lower() in text
        size = len(said)
        # Among equal names, the one higher in the tree is the wider and safer match.
        if found and (size > best_size or (size == best_size and len(name) < len(best))):
            best, best_size = name, size
    return best


def _condition(field: str, op: str, value: Any = '') -> dict[str, str]:
    return {'field': field, 'op': op, 'value': str(value)}


def _date_field(entity: str, text: str, forward: bool) -> str:
    if entity == 'stock':
        if 'expir' in text or forward:
            return 'expiry_date'
        return 'stocktake_date' if 'counted' in text else 'updated'
    if entity == 'part':
        return 'created'
    if forward or _has(text, r'\bdue\b', r'\btarget\b'):
        return 'target_date'
    if entity == 'sales_order' and _has(text, r'\bshipped\b'):
        return 'shipped'
    if entity == 'purchase_order' and _has(text, r'\b(completed|received)\b'):
        return 'completed'
    return 'created'


def _conditions(text: str, entity: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    """Every condition the mock can find in the question."""
    today = _today(facts)
    spec = specs.ENTITIES[entity]
    found: list[dict[str, str]] = []
    # Words that were understood as a period must not also be read as a number.
    rest = text

    period = _PERIOD.search(text)
    if period:
        direction, count, unit = period.groups()
        forward = direction in ('next', 'coming', 'within')
        days = int(count or 1) * _DAYS[unit]
        found.append(
            _condition(
                _date_field(entity, text, forward),
                'in_next_days' if forward else 'in_last_days',
                min(days, specs.MAX_DAYS),
            )
        )
        rest = text.replace(period.group(0), ' ')
    elif _has(text, r'\bthis year\b'):
        found.append(
            _condition(_date_field(entity, text, False), 'after', f'{today.year - 1}-12-31')
        )
    elif _has(text, r'\bthis month\b'):
        last_month = date.fromordinal(today.replace(day=1).toordinal() - 1)
        found.append(_condition(_date_field(entity, text, False), 'after', last_month.isoformat()))

    if 'category' in spec.by_key:
        category = _named(text, facts.get('categories') or [], tree=True)
        if category:
            found.append(_condition('category', 'under', category))
    if 'location' in spec.by_key:
        location = _named(text, facts.get('locations') or [], tree=True)
        if location:
            found.append(_condition('location', 'under', location))
    if 'supplier' in spec.by_key:
        supplier = _named(text, facts.get('suppliers') or [], tree=False)
        if supplier:
            found.append(_condition('supplier', 'is', supplier))
    if 'customer' in spec.by_key:
        customer = _named(text, facts.get('customers') or [], tree=False)
        if customer:
            found.append(_condition('customer', 'is', customer))

    status = spec.by_key.get('status')
    if status is not None:
        said = rest
        for word, name in _STATUS_WORDS.items():
            said = re.sub(rf'\b{word}\b', name, said)
        for name in sorted(status.choices, key=len, reverse=True):
            # "ok" and "attention" are too common as words to mean a status.
            if name in ('ok', 'attention'):
                continue
            if re.search(rf'\b(not|except|excluding)\s+{re.escape(name)}\b', said):
                found.append(_condition('status', 'is_not', name))
                break
            if re.search(rf'\b{re.escape(name)}\b', said):
                found.append(_condition('status', 'is', name))
                break

    if entity in _OPEN_FIELD:
        if _has(text, r'\b(overdue|late|past due)\b'):
            found.append(_condition('overdue', 'is', 'yes'))
        elif _has(
            text, r'\b(open|outstanding|unfinished|active|in progress|running)\b'
        ) and not any(item['field'] == 'status' for item in found):
            found.append(_condition(_OPEN_FIELD[entity], 'is', 'yes'))

    compare = _COMPARE.search(rest)
    number = _MAIN_NUMBER[entity]
    if entity == 'part' and _has(text, r'\bminimum\b') and compare:
        number = 'minimum_stock'
    if compare:
        found.append(
            _condition(number, _COMPARE_OPS[compare.group(1)], compare.group(2).replace(',', ''))
        )

    if entity == 'part':
        if _has(text, r'\b(out of stock|no stock|zero stock|none in stock|not in stock)\b'):
            found.append(_condition('in_stock', 'is', '0'))
        elif _has(
            text,
            r'\bbelow (the |their |its )?minimum\b',
            r'\blow (on )?stock\b',
            r'\brunning low\b',
            r'\bre-?order',
        ):
            found.append(_condition('below_minimum', 'is', 'yes'))
        elif _has(text, r'\bin stock\b') and not compare:
            found.append(_condition('in_stock', 'gt', '0'))
        if _has(text, r'\b(inactive|not active|obsolete)\b'):
            found.append(_condition('active', 'is', 'no'))
        elif _has(text, r'\bactive\b'):
            found.append(_condition('active', 'is', 'yes'))
        for pattern, key in _PART_FLAGS:
            if _has(text, pattern):
                found.append(_condition(key, 'is', 'yes'))
        for pattern, key in _PART_EMPTY:
            if _has(text, pattern):
                found.append(_condition(key, 'is_empty'))

    if entity == 'stock':
        if _has(text, r'\bexpired\b'):
            found.append(_condition('expired', 'is', 'yes'))
        elif 'expir' in text and not period:
            found.append(_condition('expiry_date', 'in_next_days', 30))
        if _has(text, r'\b(never|not) (been )?counted\b'):
            found.append(_condition('stocktake_date', 'is_empty'))
        batch = re.search(
            r'\bbatch\s+(?:number\s+|no\.?\s+)?([a-z0-9][a-z0-9._-]*\d[a-z0-9._-]*)', text
        )
        if batch:
            found.append(_condition('batch', 'is', batch.group(1)))
        gone = _has(text, r'\b(sold|installed|consumed|gone|every stock item|all stock items)\b')
        unusable = any(
            item['field'] == 'status'
            and item['value'] in ('destroyed', 'lost', 'rejected', 'quarantined')
            for item in found
        )
        if not gone and not unusable and not any(item['field'] == 'expired' for item in found):
            found.append(_condition('available', 'is', 'yes'))
    return found


def _sort(text: str, entity: str, conditions: list[dict[str, str]]) -> list[dict[str, str]]:
    number = _MAIN_NUMBER[entity]
    for item in conditions:
        if item['field'] in ('minimum_stock',):
            number = item['field']
    newest = _date_field(entity, text, False)
    if _has(text, r'\b(newest|latest|most recent|recent)\b'):
        return [{'field': newest, 'direction': 'desc'}]
    if _has(text, r'\boldest\b'):
        return [{'field': newest, 'direction': 'asc'}]
    if _has(text, r'\b(lowest|least|smallest|fewest)\b'):
        return [{'field': number, 'direction': 'asc'}]
    if _has(text, r'\b(highest|most|largest|biggest|top)\b'):
        return [{'field': number, 'direction': 'desc'}]
    for item in conditions:
        if item['field'] == number and item['op'] in ('lt', 'lte'):
            return [{'field': number, 'direction': 'asc'}]
        if item['field'] == number and item['op'] in ('gt', 'gte'):
            return [{'field': number, 'direction': 'desc'}]
        if item['op'] == 'in_next_days':
            return [{'field': item['field'], 'direction': 'asc'}]
        if item['op'] == 'in_last_days':
            return [{'field': item['field'], 'direction': 'desc'}]
        if item['field'] == 'overdue':
            return [{'field': 'target_date', 'direction': 'asc'}]
    return []


def _limit(text: str, default: int) -> int:
    top = _TOP.search(text)
    if not top:
        return default
    return max(1, min(int(top.group(1) or top.group(2)), specs.MAX_LIMIT))


def _question(facts: dict[str, Any]) -> str:
    return ' '.join(str(facts.get('question') or '').lower().split())


def _not_allowed(entity: str, facts: dict[str, Any]) -> str:
    may_see = facts.get('may_see')
    if isinstance(may_see, list) and entity not in may_see:
        label = specs.ENTITIES[entity].label
        return f'This question is about {label}, which you do not have permission to view.'
    return ''


def _unanswerable_question(message: str) -> dict[str, Any]:
    return {
        'answerable': False,
        'entity': '',
        'conditions': [],
        'sort': [],
        'limit': specs.DEFAULT_LIMIT,
        'columns': [],
        'interpretation': message,
        'reasoning': MOCK_NOTE,
        'confidence': 'low',
    }


def question_spec(facts: dict[str, Any]) -> dict[str, Any]:
    """A list form for a question, from the words the mock knows."""
    text = _question(facts)
    entity, said = _entity(text, '')
    if blocked := _not_allowed(entity, facts):
        return _unanswerable_question(blocked)
    conditions = _conditions(text, entity, facts)
    sort = _sort(text, entity, conditions)
    if not text or not (said or conditions or sort):
        return _unanswerable_question(HELP)

    form = {
        'answerable': True,
        'entity': entity,
        'conditions': conditions,
        'sort': sort,
        'limit': _limit(text, specs.DEFAULT_LIMIT),
        'columns': [],
    }
    try:
        understood = specs.describe_query(specs.check_query(form, _today(facts)), limits=False)
    except specs.SpecError as exc:  # pragma: no cover - the mock only uses known fields
        return _unanswerable_question(exc.message)
    return {
        **form,
        'interpretation': understood,
        'reasoning': f'Matched on known words in the question. {MOCK_NOTE}',
        'confidence': 'medium' if conditions else 'low',
    }


# --- reports -----------------------------------------------------------------------

_GROUP_FIELDS = {
    'part category': 'category',
    'category': 'category',
    'categories': 'category',
    'stock location': 'location',
    'location': 'location',
    'supplier': 'supplier',
    'customer': 'customer',
    'status': 'status',
    'part': 'part',
    'batch': 'batch',
    'currency': 'currency',
    'unit': 'units',
}


def _unanswerable_report(message: str) -> dict[str, Any]:
    return {
        'answerable': False,
        'entity': '',
        'conditions': [],
        'group_by': '',
        'bucket': '',
        'measure': 'count',
        'measure_field': '',
        'chart': 'table',
        'order': 'value_desc',
        'limit': specs.DEFAULT_GROUPS,
        'title': '',
        'interpretation': message,
        'reasoning': MOCK_NOTE,
        'confidence': 'low',
    }


def _measure(text: str, entity: str) -> tuple[str, str]:
    """What number the report shows: the measure and the field it works on."""
    spec = specs.ENTITIES[entity]
    money = 'value' if 'value' in spec.by_key else 'total_price'
    number = _MAIN_NUMBER[entity]
    if _has(text, r'\b(average|avg|mean)\b'):
        field = money if _has(text, r'\b(value|worth|price|spen[dt]|cost)\b') else number
        return 'avg', field if field in spec.by_key else number
    if _has(text, r'\b(worth|value|spen[dt]|spending|revenue|cost)\b') and money in spec.by_key:
        return 'sum', money
    if _has(text, _AMOUNT_WORDS):
        return 'sum', number
    if entity == 'stock' and not _has(text, r'\b(how many|number of|count|items?|batch(es)?)\b'):
        # "Stock per part" asks how much there is, not how many lines hold it.
        return 'sum', number
    return 'count', ''


def report_spec(facts: dict[str, Any]) -> dict[str, Any]:
    """A report form for a question, from the words the mock knows."""
    text = _question(facts)
    grouped = _GROUP.search(text)
    said_group = grouped.group(1) if grouped else ''
    if not said_group and _has(text, r'\b(monthly|over time|trend)\b'):
        said_group = 'month'
    elif not said_group and _has(text, r'\b(yearly|annual)\b'):
        said_group = 'year'
    elif not said_group and _has(text, r'\bweekly\b'):
        said_group = 'week'

    entity, said = _entity(text, _GROUP_FIELDS.get(said_group, ''))
    if entity == 'part' and not _has(text, r'\bparts?\b') and _has(text, _AMOUNT_WORDS):
        # A total over parts would count the stock of variants twice.
        entity = 'stock'
    if blocked := _not_allowed(entity, facts):
        return _unanswerable_report(blocked)
    spec = specs.ENTITIES[entity]
    # The name of a group is not a condition: "per category" names no category.
    conditions = _conditions(
        text.replace(grouped.group(0), ' ') if grouped else text, entity, facts
    )
    measure, measure_field = _measure(text, entity)
    asks = _has(text, r'\b(how many|how much|number of|count|total|sum|average|share|breakdown)\b')
    if not text or not (said or said_group or conditions or asks):
        return _unanswerable_report(HELP)

    group_by, bucket = '', ''
    if said_group in specs.BUCKETS:
        group_by, bucket = _date_field(entity, text, False), said_group
    elif said_group:
        group_by = _GROUP_FIELDS[said_group]
        if group_by not in spec.by_key or not spec.by_key[group_by].group:
            return _unanswerable_report(
                f'{spec.label.capitalize()} cannot be grouped by {said_group}. {MOCK_NOTE}'
            )

    if _has(text, r'\b(pie|share|shares|proportion|percentage|percent)\b') and not bucket:
        chart = 'share'
    elif _has(text, r'\btable\b'):
        chart = 'table'
    else:
        chart = 'line' if bucket else 'bar'

    form = {
        'answerable': True,
        'entity': entity,
        'conditions': conditions,
        'group_by': group_by,
        'bucket': bucket,
        'measure': measure,
        'measure_field': measure_field,
        'chart': chart,
        'order': 'label_asc' if bucket else 'value_desc',
        'limit': _limit(text, specs.DEFAULT_GROUPS),
    }
    try:
        report = specs.check_report(form, _today(facts))
    except specs.SpecError as exc:  # pragma: no cover - the mock only uses known fields
        return _unanswerable_report(exc.message)
    title = specs.measure_label(report)
    if report.group is not None:
        title += f' by {specs.group_label(report).lower()}'
    if report.group is None:
        # One number needs no chart.
        form['chart'] = 'table'
    return {
        **form,
        'title': title[:80],
        'interpretation': specs.describe_report(report, limits=False),
        'reasoning': f'Matched on known words in the question. {MOCK_NOTE}',
        'confidence': 'medium',
    }
