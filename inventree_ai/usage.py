"""Record what each model call cost, and add it up."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from . import config
from .llm import gateway, pricing
from .models import AIJob, AIUsageLog

ZERO = Decimal(0)

OUTCOME_OK = 'ok'
# How the usage screen names the way a call ended. Other codes are shown as they are.
OUTCOME_LABELS = {
    OUTCOME_OK: 'Answered',
    'refused': 'Declined by the model',
    'truncated': 'Cut off before the end',
    'bad_output': 'Answer did not fit the form',
}
# How many earlier months the usage screen offers.
MONTHS_LISTED = 12

_MONTH = re.compile(r'^(\d{4})-(\d{2})$')


class BadMonth(ValueError):
    """A month that is not written as YYYY-MM, or that has not begun yet."""


def record(
    *,
    job: AIJob | None,
    feature: str,
    user: Any,
    backend: str,
    llm_model: str,
    usage: gateway.Usage,
    request_id: str = '',
    outcome: str = OUTCOME_OK,
) -> AIUsageLog:
    """Write one usage row. The mock backend is recorded at zero cost."""
    if backend == gateway.BACKEND_MOCK:
        cost: Decimal | None = ZERO
    else:
        cost = pricing.cost_usd(
            llm_model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            prices=config.price_table(),
        )
    return AIUsageLog.objects.create(
        job=job,
        feature=feature,
        user=user,
        backend=backend,
        llm_model=llm_model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_write_tokens=usage.cache_write_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cost_usd=cost,
        request_id=request_id[:100],
        outcome=outcome[:40],
    )


def month_start(now: datetime | None = None) -> datetime:
    """First instant of the current calendar month, in the server's time zone."""
    now = now or timezone.now()
    if timezone.is_aware(now):
        now = timezone.localtime(now)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_month(start: datetime) -> datetime:
    """First instant of the month after the one that begins at ``start``."""
    return (start.replace(day=28) + timedelta(days=4)).replace(day=1)


def month_key(start: datetime) -> str:
    """A month as the usage screen names it: 2026-12."""
    return f'{start:%Y-%m}'


def month_of(text: str | None) -> datetime:
    """First instant of the month written as YYYY-MM. Nothing means this month."""
    current = month_start()
    if not text:
        return current
    match = _MONTH.match(str(text).strip())
    if not match:
        raise BadMonth(text)
    year, month = int(match.group(1)), int(match.group(2))
    if year < 2000 or not 1 <= month <= 12:
        raise BadMonth(text)
    start = current.replace(year=year, month=month)
    if start > current:
        raise BadMonth(text)
    return start


def month_spend() -> Decimal:
    """Dollars spent so far this calendar month."""
    total = AIUsageLog.objects.filter(created__gte=month_start()).aggregate(t=Sum('cost_usd'))
    return total['t'] or ZERO


def budget_reached() -> bool:
    """True when a cap is set and this month's spend has reached it."""
    cap = config.monthly_budget()
    return cap > ZERO and month_spend() >= cap


def feature_titles() -> dict[str, str]:
    """The name of each feature as people see it, by its key.

    A feature on a record's panel has a short name there ("Category"), and
    some share one ("Where it stands" on three kinds of order). In a list of
    all features the kind of record is added.
    """
    from . import features, records

    titles = {}
    for key, feature in features.registry().items():
        where = records.NAMES.get(feature.model_type)
        titles[key] = f'{feature.title} ({where})' if where else feature.title
    return titles


def outcome_label(code: str) -> str:
    """How a call ended, in words."""
    return OUTCOME_LABELS.get(code) or code.replace('_', ' ').capitalize() or 'Unknown'


def cached_share(totals: dict[str, Any]) -> float | None:
    """The part of all input that was read from the prompt cache, from 0 to 1.

    The API counts input in three parts that do not overlap: read fresh,
    written to the cache, and read from the cache.
    """
    read = totals.get('cache_read_tokens') or 0
    whole = (totals.get('input_tokens') or 0) + (totals.get('cache_write_tokens') or 0) + read
    return round(read / whole, 4) if whole else None


def _months(selected: datetime, current: datetime) -> list[str]:
    """The months that can be looked at, newest first: those with calls, and this one."""
    seen = (
        AIUsageLog.objects.annotate(month=TruncMonth('created'))
        .values_list('month', flat=True)
        .distinct()
        .order_by('-month')[:MONTHS_LISTED]
    )
    keys = {month_key(month) for month in seen if month is not None}
    keys.update((month_key(selected), month_key(current)))
    return sorted(keys, reverse=True)


def _by_day(rows: Any, start: datetime, end: datetime, current: datetime) -> list[dict[str, Any]]:
    """Calls and cost of every day of the month so far, the quiet days included."""
    counted = {
        row['day']: row
        for row in rows.annotate(day=TruncDate('created'))
        .values('day')
        .annotate(calls=Count('id'), cost_usd=Sum('cost_usd'))
        .order_by('day')
    }
    today = timezone.now()
    if timezone.is_aware(today):
        today = timezone.localtime(today)
    last = today.date() if start == current else (end - timedelta(days=1)).date()
    days = []
    day = start.date()
    while day <= last:
        found = counted.get(day)
        days.append(
            {
                'day': day.isoformat(),
                'calls': found['calls'] if found else 0,
                'cost_usd': (found['cost_usd'] if found else None) or ZERO,
            }
        )
        day += timedelta(days=1)
    return days


def summary(month: str | None = None) -> dict[str, Any]:
    """Calls, tokens and cost of one month, for the usage screen.

    ``month`` is written as YYYY-MM. Nothing means the current month. The
    budget is always that of the current month, because that is the one that
    stops calls.
    """
    current = month_start()
    start = month_of(month)
    end = next_month(start)
    rows = AIUsageLog.objects.filter(created__gte=start, created__lt=end)
    failed = ~Q(outcome=OUTCOME_OK)
    totals = rows.aggregate(
        calls=Count('id'),
        failed=Count('id', filter=failed),
        unpriced=Count('id', filter=Q(cost_usd__isnull=True)),
        input_tokens=Sum('input_tokens'),
        output_tokens=Sum('output_tokens'),
        cache_write_tokens=Sum('cache_write_tokens'),
        cache_read_tokens=Sum('cache_read_tokens'),
        cost_usd=Sum('cost_usd'),
    )
    totals = {key: (value or 0) for key, value in totals.items()}

    titles = feature_titles()
    by_feature = [
        {**row, 'title': titles.get(row['feature'], row['feature'])}
        for row in rows.values('feature', 'backend', 'llm_model')
        .annotate(
            calls=Count('id'),
            failed=Count('id', filter=failed),
            input_tokens=Sum('input_tokens'),
            output_tokens=Sum('output_tokens'),
            cache_write_tokens=Sum('cache_write_tokens'),
            cache_read_tokens=Sum('cache_read_tokens'),
            cost_usd=Sum('cost_usd'),
        )
        .order_by('feature', 'backend', 'llm_model')
    ]
    # What costs most comes first, then what is used most.
    by_feature.sort(key=lambda row: (-(row['cost_usd'] or ZERO), -row['calls'], row['title']))

    outcomes = [
        {'outcome': row['outcome'], 'label': outcome_label(row['outcome']), 'calls': row['calls']}
        for row in rows.values('outcome').annotate(calls=Count('id')).order_by('-calls', 'outcome')
    ]

    cap = config.monthly_budget()
    spent = (totals['cost_usd'] or ZERO) if start == current else month_spend()
    return {
        'month': start.date().isoformat(),
        'month_key': month_key(start),
        'is_current': start == current,
        'months': _months(start, current),
        'totals': {**totals, 'cached_share': cached_share(totals)},
        'by_feature': by_feature,
        'by_day': _by_day(rows, start, end, current),
        'outcomes': outcomes,
        'budget': {
            'cap_usd': cap,
            'spent_usd': spent,
            'reached': cap > ZERO and spent >= cap,
        },
    }
