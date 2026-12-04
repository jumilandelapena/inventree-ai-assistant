"""Read the plugin's settings.

Settings are defined in :mod:`inventree_ai.core` and edited in InvenTree under
Admin Center > Plugins > InvenTree AI Assistant.
"""

from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation
from typing import Any

from . import compat
from .llm import gateway, pricing

_TRUE = {'1', 'true', 'yes', 'on'}


def get(key: str, default: Any = None) -> Any:
    """Value of one plugin setting, or ``default`` when it is unset."""
    plugin = compat.get_plugin()
    if plugin is None:
        return default
    value = plugin.get_setting(key, backup_value=default)
    return default if value is None or value == '' else value


def flag(key: str, default: bool = False) -> bool:
    """A setting read as true or false."""
    value = get(key, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE


def is_enabled() -> bool:
    """The master switch. Off (or plugin inactive) turns every feature off."""
    return compat.get_plugin() is not None and flag('AI_ENABLED', True)


def api_key() -> str:
    """The Claude API key: the plugin setting first, then the environment."""
    return str(get('API_KEY', '') or os.environ.get('ANTHROPIC_API_KEY', '')).strip()


def gateway_config() -> gateway.Config:
    """Which backend and model the gateway should use."""
    backend = str(get('BACKEND', gateway.BACKEND_AUTO))
    if backend not in gateway.BACKENDS:
        backend = gateway.BACKEND_AUTO
    return gateway.Config(
        backend=backend,
        api_key=api_key(),
        model=str(get('AI_MODEL', gateway.DEFAULT_MODEL)).strip() or gateway.DEFAULT_MODEL,
    )


def output_language() -> str:
    """Language the model should write in."""
    return str(get('OUTPUT_LANGUAGE', 'English')).strip() or 'English'


def monthly_budget() -> Decimal:
    """Spending cap in US dollars per calendar month. Zero means no cap."""
    try:
        cap = Decimal(str(get('MONTHLY_BUDGET_USD', 0)))
    except InvalidOperation:
        return Decimal(0)
    return max(cap, Decimal(0))


def price_table() -> dict[str, pricing.Price]:
    """Token prices: the built-in table with the ``PRICE_TABLE`` setting on top."""
    try:
        return pricing.parse_price_table(str(get('PRICE_TABLE', '') or ''))
    except ValueError:
        return dict(pricing.DEFAULT_PRICES)
