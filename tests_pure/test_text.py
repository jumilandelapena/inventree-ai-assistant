from inventree_ai import text


def test_one_line_collapses_whitespace():
    assert text.one_line('  a\n b\t c ', 50) == 'a b c'


def test_one_line_cuts_at_a_word():
    long = 'Resistor ' + 'very ' * 60 + 'long'
    cut = text.one_line(long, 250)
    assert len(cut) <= 250
    assert cut.endswith('very')


def test_one_line_handles_a_single_huge_word():
    assert len(text.one_line('x' * 400, 250)) == 250


def test_keywords_are_joined_lowercased_and_deduplicated():
    assert text.join_keywords(['SMD', 'smd', ' Resistor ', ''], 250) == 'smd, resistor'


def test_keywords_that_do_not_fit_are_dropped():
    joined = text.join_keywords(['a' * 100, 'b' * 100, 'c' * 100], 250)
    assert len(joined) <= 250
    assert joined.count(',') == 1


def test_money_keeps_small_prices_readable():
    assert text.money(0.0042) == '0.0042'
    assert text.money(0.98, 'USD') == '0.98 USD'
    assert text.money(245, 'EUR') == '245.00 EUR'
    assert text.money(0.011) == '0.011'
    assert text.money(1234.5) == '1234.50'
