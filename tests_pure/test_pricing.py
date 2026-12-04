from decimal import Decimal

import pytest

from inventree_ai.llm import pricing


def test_cost_of_a_plain_call():
    cost = pricing.cost_usd('claude-opus-5-5', input_tokens=1_000_000, output_tokens=1_000_000)
    assert cost == Decimal('24.000000')


def test_cache_tokens_use_their_own_rates():
    cost = pricing.cost_usd(
        'claude-opus-5-5', cache_write_tokens=1_000_000, cache_read_tokens=1_000_000
    )
    # write = 1.25 x input (4), read = the listed 0.20
    assert cost == Decimal('5.200000')


def test_cache_read_defaults_to_a_tenth_of_input():
    price = pricing.Price(Decimal(5), Decimal(25))
    assert price.read_rate() == Decimal('0.5')
    assert price.write_rate() == Decimal('6.25')


def test_unknown_model_has_no_cost():
    assert pricing.cost_usd('some-future-model', input_tokens=10) is None


def test_small_calls_keep_six_decimals():
    cost = pricing.cost_usd('claude-opus-5-5', input_tokens=393, output_tokens=107)
    assert cost == Decimal('0.003712')


def test_price_table_override_replaces_one_model():
    table = pricing.parse_price_table('{"claude-opus-5-5": {"input": 1, "output": 2}}')
    assert table['claude-opus-5-5'].input == Decimal(1)
    assert table['claude-haiku-5-5'] == pricing.DEFAULT_PRICES['claude-haiku-5-5']
    cost = pricing.cost_usd('claude-opus-5-5', input_tokens=1_000_000, prices=table)
    assert cost == Decimal('1.000000')


def test_empty_price_table_gives_defaults():
    assert pricing.parse_price_table('') == pricing.DEFAULT_PRICES
    assert pricing.parse_price_table(None) == pricing.DEFAULT_PRICES


@pytest.mark.parametrize(
    'raw',
    ['not json', '[1, 2]', '{"m": 5}', '{"m": {"input": 1}}'],
)
def test_bad_price_table_is_rejected(raw):
    with pytest.raises(ValueError):
        pricing.parse_price_table(raw)
