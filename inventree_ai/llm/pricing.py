"""Token prices and the cost of one model call.

Prices are US dollars per million tokens, taken from Anthropic's public price
list. A cache write costs 1.25 times the input price and a cache read 0.1
times, unless the table gives a figure. The table can be replaced through the
plugin setting ``PRICE_TABLE`` (JSON) when prices change.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal

MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Price:
    """Dollars per million tokens for one model."""

    input: Decimal
    output: Decimal
    cache_write: Decimal | None = None
    cache_read: Decimal | None = None

    def write_rate(self) -> Decimal:
        """Price of a cache write (default 1.25 x input)."""
        return self.cache_write if self.cache_write is not None else self.input * Decimal('1.25')

    def read_rate(self) -> Decimal:
        """Price of a cache read (default 0.1 x input)."""
        return self.cache_read if self.cache_read is not None else self.input * Decimal('0.1')


def _p(inp: str, out: str, read: str | None = None) -> Price:
    return Price(Decimal(inp), Decimal(out), None, Decimal(read) if read else None)


DEFAULT_PRICES: dict[str, Price] = {
    'claude-opus-5-5': _p('4', '20', '0.20'),
    'claude-opus-5': _p('5', '25'),
    'claude-opus-4-8': _p('5', '25'),
    'claude-sonnet-5-5': _p('2', '10', '0.10'),
    'claude-sonnet-5': _p('2', '10'),
    'claude-haiku-5-5': _p('0.10', '0.50'),
    'claude-fable-5-2': _p('8', '40', '0.20'),
}

# The mock backend costs nothing.
FREE = Price(Decimal(0), Decimal(0))


def parse_price_table(raw: str | None) -> dict[str, Price]:
    """Read a price table from the ``PRICE_TABLE`` setting.

    The setting is JSON such as ``{"claude-opus-5-5": {"input": 4, "output": 20}}``.
    Models in it replace the built-in prices. Bad JSON raises ``ValueError``.
    """
    table = dict(DEFAULT_PRICES)
    if not raw or not raw.strip():
        return table
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f'PRICE_TABLE is not valid JSON: {exc}') from exc
    if not isinstance(data, dict):
        raise ValueError('PRICE_TABLE must be a JSON object keyed by model id')
    for model, entry in data.items():
        if not isinstance(entry, dict) or 'input' not in entry or 'output' not in entry:
            raise ValueError(f'PRICE_TABLE entry for {model!r} needs "input" and "output"')
        table[str(model)] = Price(
            Decimal(str(entry['input'])),
            Decimal(str(entry['output'])),
            Decimal(str(entry['cache_write'])) if 'cache_write' in entry else None,
            Decimal(str(entry['cache_read'])) if 'cache_read' in entry else None,
        )
    return table


def cost_usd(
    model: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
    prices: dict[str, Price] | None = None,
) -> Decimal | None:
    """Cost of one call in dollars, or ``None`` when the model has no price.

    ``input_tokens`` is the uncached part only, as the API reports it.
    """
    table = prices if prices is not None else DEFAULT_PRICES
    price = table.get(model)
    if price is None:
        return None
    total = (
        Decimal(input_tokens) * price.input
        + Decimal(output_tokens) * price.output
        + Decimal(cache_write_tokens) * price.write_rate()
        + Decimal(cache_read_tokens) * price.read_rate()
    ) / MILLION
    return total.quantize(Decimal('0.000001'))
