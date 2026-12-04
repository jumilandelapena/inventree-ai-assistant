"""Numbers in the model's words must come from the facts."""

import pytest

from inventree_ai.llm import numbers

FACTS = {
    'name': 'R_10K_0805 pack of 250',
    'in_stock': 1250,
    'use_per_day': 3.33,
    'lasts_days': 12.5,
    'on_order': 0,
    'due': '2026-12-05',
    'known': True,
    'nothing': None,
    'lines': [{'short': 40}, {'short': -7}],
}


def written(text):
    return [item[2] for item in numbers.numbers_in(text)]


def test_numbers_are_found_in_a_sentence():
    assert written('Order 36 now, it lasts 12.5 days (about 3%).') == ['36', '12.5', '3']
    assert written('1,250 in stock and 1,000,000 wanted.') == ['1,250', '1,000,000']
    assert numbers.numbers_in('1,250.5')[0][:2] == (1250.5, 1)
    assert written('It ends at 95.') == ['95']


def test_digits_inside_names_are_not_numbers():
    assert written('R_10K_0805 and BO0024 and 10K and M3x12') == []
    assert written('the 3rd count, 2x the usual') == []


def test_dates_are_read_as_their_parts():
    assert written('due on 2026-12-05') == ['2026', '12', '05']


def test_known_numbers_cover_values_and_texts():
    known = numbers.known_numbers(FACTS)
    assert {1250.0, 3.33, 12.5, 0.0, 2026.0, 12.0, 5.0, 40.0, 7.0, 250.0} <= known
    # True is not the number one, and digits inside a code are not numbers.
    assert 1.0 not in known
    assert 10.0 not in known


@pytest.mark.parametrize(
    'text',
    [
        'There are 1250 in stock.',
        'There are 1,250 in stock.',
        'Use is 3.33 a day.',
        'Use is 3.3 a day.',
        'Use is about 3 a day and it lasts 12.5 days.',
        'It lasts 13 days.',
        'Nothing is on order (0).',
        'Due on 2026-12-05, short by 40 and by 7.',
        'A pack of 250.',
        'No numbers here at all.',
        '',
    ],
)
def test_a_sentence_backed_by_the_facts(text):
    assert numbers.backed(text, FACTS)


@pytest.mark.parametrize(
    ('text', 'missing'),
    [
        ('Use is 3.4 a day.', ['3.4']),
        ('That is about 2 weeks.', ['2']),
        ('Order 500 more.', ['500']),
        ('It is 10 percent short.', ['10']),
        ('1250 in stock, 99 on order.', ['99']),
    ],
)
def test_a_number_from_nowhere_is_caught(text, missing):
    assert numbers.unbacked(text, numbers.known_numbers(FACTS)) == missing
    assert not numbers.backed(text, FACTS)


def test_several_sets_of_facts_can_back_a_sentence():
    assert numbers.backed('90 days and 1250 in stock', FACTS, {'window_days': 90})
    assert not numbers.backed('90 days', FACTS)
