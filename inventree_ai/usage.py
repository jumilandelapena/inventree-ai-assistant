"""Record what each model call cost, and add it up."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from django.db.models import Count, Sum
from django.utils import timezone

from . import config
from .llm import gateway, pricing
from .models import AIJob, AIUsageLog

ZERO = Decimal(0)


def record(
    *,
    job: AIJob | None,
    feature: str,
    user: Any,
    backend: str,
    llm_model: str,
    usage: gateway.Usage,
    request_id: str = '',
    outcome: str = 'ok',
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
    """First instant of the current calendar month."""
    now = now or timezone.now()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_spend() -> Decimal:
    """Dollars spent so far this calendar month."""
    total = AIUsageLog.objects.filter(created__gte=month_start()).aggregate(t=Sum('cost_usd'))
    return total['t'] or ZERO


def budget_reached() -> bool:
    """True when a cap is set and this month's spend has reached it."""
    cap = config.monthly_budget()
    return cap > ZERO and month_spend() >= cap


def summary() -> dict[str, Any]:
    """Totals for this month, split by feature, for the usage screen."""
    rows = AIUsageLog.objects.filter(created__gte=month_start())
    totals = rows.aggregate(
        calls=Count('id'),
        input_tokens=Sum('input_tokens'),
        output_tokens=Sum('output_tokens'),
        cache_write_tokens=Sum('cache_write_tokens'),
        cache_read_tokens=Sum('cache_read_tokens'),
        cost_usd=Sum('cost_usd'),
    )
    by_feature = (
        rows.values('feature', 'backend', 'llm_model')
        .annotate(
            calls=Count('id'),
            input_tokens=Sum('input_tokens'),
            output_tokens=Sum('output_tokens'),
            cache_read_tokens=Sum('cache_read_tokens'),
            cost_usd=Sum('cost_usd'),
        )
        .order_by('feature', 'backend', 'llm_model')
    )
    cap = config.monthly_budget()
    return {
        'month': month_start().date().isoformat(),
        'totals': {key: (value or 0) for key, value in totals.items()},
        'by_feature': list(by_feature),
        'budget': {
            'cap_usd': cap,
            'spent_usd': totals['cost_usd'] or ZERO,
            'reached': cap > ZERO and (totals['cost_usd'] or ZERO) >= cap,
        },
    }
