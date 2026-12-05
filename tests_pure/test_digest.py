"""The week in operations: the rules behind the digest."""

from datetime import date

from inventree_ai import digest
from inventree_ai.digest import BUILD, PURCHASE, RETURN, SALES, Area, Late, Low, Week
from inventree_ai.forecast import HIGH, LOW, MEDIUM
from inventree_ai.llm import mock_operations, numbers

TODAY = date(2026, 6, 15)


def week(*areas, **more):
    return Week(today=TODAY, areas=tuple(areas), **more)


def point(told, key):
    return next(point for point in told.points if point.key == key)


def keys(told):
    return [point.key for point in told.points]


LATE = (
    Late('PO-7', 7, 'Acme Parts', date(2026, 6, 1)),
    Late('PO-9', 9, 'Bolt Bros', date(2026, 6, 12)),
)


def test_a_quiet_week_says_so():
    told = digest.digest(week())
    assert told.headline == 'This week: nothing is late and nothing waits for a decision.'
    assert (told.points, told.attention) == ([], 0)
    assert told.figures == [
        ('Week', '2026-06-08 to 2026-06-15'),
        ('Late orders', '0'),
        ('Due soon', '0'),
        ('Waiting for a decision', '0'),
    ]


def test_late_orders_come_first_with_the_oldest_named():
    told = digest.digest(week(Area(PURCHASE, open=5, late=LATE, late_count=2)))
    late = point(told, 'late-purchase')
    assert (late.level, late.title) == (HIGH, 'Late purchase orders')
    assert late.reason == (
        '2 of 5 open purchase orders are past the target date. The oldest is PO-7 '
        '(Acme Parts), 14 days late.'
    )
    assert late.figures == {'late': 2, 'open': 5, 'most_days_late': 14}
    first, second = late.items
    assert (first.label, first.text, first.model, first.record_id) == (
        'PO-7',
        'Acme Parts, due 2026-06-01, 14 days late',
        'purchaseorder',
        7,
    )
    assert second.text == 'Bolt Bros, due 2026-06-12, 3 days late'
    assert told.headline == 'This week: 2 open orders are late.'
    assert keys(told) == ['late-purchase', 'flow-purchase']


def test_one_late_order_reads_as_one():
    told = digest.digest(
        week(Area(BUILD, open=1, late=(Late('BO-1', 1, '', date(2026, 6, 14)),), late_count=1))
    )
    assert point(told, 'late-build').reason == (
        '1 of 1 open build order is past the target date. The oldest is BO-1, 1 day late.'
    )
    assert point(told, 'late-build').items[0].text == 'due 2026-06-14, 1 day late'
    assert told.headline == 'This week: 1 open order is late.'


def test_only_the_first_late_orders_are_named():
    many = tuple(Late(f'SO-{index}', index, 'Zeta', date(2026, 6, 1)) for index in range(9))
    told = digest.digest(week(Area(SALES, open=20, late=many, late_count=9)))
    assert len(point(told, 'late-sales').items) == digest.MAX_ITEMS
    assert point(told, 'late-sales').figures['late'] == 9


def test_what_is_due_and_what_moved():
    told = digest.digest(week(Area(SALES, open=12, created=3, completed=2, due_soon=4)))
    due = point(told, 'due-sales')
    assert (due.level, due.reason) == (MEDIUM, '4 open sales orders are due in the next 7 days.')
    flow = point(told, 'flow-sales')
    assert (flow.level, flow.title) == (LOW, 'Sales orders')
    assert flow.reason == '3 created and 2 completed in the last 7 days. 12 are open.'
    # An area with nothing in it is not mentioned.
    assert keys(digest.digest(week(Area(RETURN)))) == []


def test_returns_suggestions_and_low_stock_wait_for_a_person():
    told = digest.digest(
        week(
            returns_waiting=3,
            return_orders=2,
            proposals_waiting=1,
            oldest_proposal=date(2026, 6, 9),
            low=(Low(4, 'Screw M3', 20, 100), Low(5, 'Nut M3', 0, 50)),
            low_count=6,
        )
    )
    assert point(told, 'returns').reason == (
        '3 returned items are back and wait for a decision, on 2 return orders.'
    )
    suggestions = point(told, 'proposals')
    assert suggestions.reason == (
        '1 suggestion of the assistant waits for your decision. The oldest is from 2026-06-09.'
    )
    assert suggestions.figures == {'suggestions_waiting': 1, 'oldest_days': 6}
    low = point(told, 'low')
    assert low.reason == '6 parts are below the minimum stock.'
    assert [(item.label, item.text, item.model) for item in low.items] == [
        ('Screw M3', '20 in stock, minimum 100', 'part'),
        ('Nut M3', '0 in stock, minimum 50', 'part'),
    ]
    assert told.headline == (
        'This week: 4 things wait for a decision, 6 parts are below minimum stock.'
    )
    assert told.attention == 3
    assert dict(told.figures)['Waiting for a decision'] == '4'


def test_the_points_are_in_the_order_they_matter():
    told = digest.digest(
        week(
            Area(PURCHASE, open=5, created=1, late=LATE, late_count=2, due_soon=1),
            Area(SALES, open=3, late=(Late('SO-1', 1, 'Zeta', date(2026, 6, 10)),), late_count=1),
            returns_waiting=1,
            return_orders=1,
        )
    )
    assert keys(told) == [
        'late-purchase',
        'late-sales',
        'returns',
        'due-purchase',
        'flow-purchase',
        'flow-sales',
    ]
    assert told.headline == 'This week: 3 open orders are late, 1 thing waits for a decision.'
    assert dict(told.figures)['Late orders'] == '3'


# --- the mock's words ------------------------------------------------------------


def as_facts(told):
    return {
        'week': {'headline': told.headline, 'days': 7},
        'findings': [
            {
                'key': item.key,
                'title': item.title,
                'level': item.level,
                'codes': [item.code],
                'area': item.area,
                'statement': item.reason,
                **item.figures,
            }
            for item in told.points
        ],
    }


def test_the_mock_starts_with_what_is_most_pressing():
    told = digest.digest(
        week(Area(PURCHASE, open=5, created=1, late=LATE, late_count=2, due_soon=1), low_count=0)
    )
    facts = as_facts(told)
    answer = mock_operations.digest_notes(facts)
    assert answer['summary'].startswith(f'{told.headline} Start here: 2 of 5 open purchase')
    assert 'Ask the suppliers for new delivery dates' in answer['summary']
    assert numbers.backed(answer['summary'], facts)
    # A point that only counts gets no note.
    assert {note['key'] for note in answer['notes']} == {'late-purchase', 'due-purchase'}


def test_the_mock_calls_a_week_without_work_quiet():
    told = digest.digest(week(Area(SALES, open=2, created=1)))
    answer = mock_operations.digest_notes(as_facts(told))
    assert 'A quiet week.' in answer['summary']
    assert answer['notes'] == []
    assert mock_operations.digest_notes({})['notes'] == []
