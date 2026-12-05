"""Where an order stands: the rules behind the order status explainer."""

from datetime import date, timedelta

from inventree_ai import orderstate
from inventree_ai.forecast import HIGH, LOW, MEDIUM
from inventree_ai.orderstate import PURCHASE, RETURN, SALES, Line, Order, describe

TODAY = date(2026, 6, 15)


def ago(days):
    return TODAY - timedelta(days=days)


def ahead(days):
    return TODAY + timedelta(days=days)


def codes(state):
    return [point.code for point in state.points]


def point(state, code):
    return next(point for point in state.points if point.code == code)


def purchase(status='placed', lines=(), **more):
    return Order(kind=PURCHASE, reference='PO-1', status=status, lines=tuple(lines), **more)


def sales(status='in_progress', lines=(), **more):
    return Order(kind=SALES, reference='SO-1', status=status, lines=tuple(lines), **more)


def returned(status='in_progress', lines=(), **more):
    return Order(kind=RETURN, reference='RMA-1', status=status, lines=tuple(lines), **more)


# --- words ---------------------------------------------------------------------


def test_a_day_is_told_from_today():
    assert orderstate.when(TODAY, TODAY) == 'today'
    assert orderstate.when(ago(1), TODAY) == '1 day ago'
    assert orderstate.when(ago(12), TODAY) == '12 days ago'
    assert orderstate.when(ahead(3), TODAY) == 'in 3 days'


# --- purchase orders -----------------------------------------------------------


def test_a_placed_order_counts_what_is_received():
    state = describe(
        purchase(
            issued=ago(5),
            target=ahead(10),
            lines=[
                Line(1, 'Screw', quantity=100, done=100),
                Line(2, 'Nut', quantity=50, done=20),
                Line(3, 'Washer', quantity=10),
            ],
        ),
        TODAY,
    )
    assert state.open
    assert state.headline == 'Placed 5 days ago. 1 of 3 lines are received in full.'
    assert (state.lines, state.lines_done) == (3, 1)
    assert codes(state) == ['line_open', 'line_open']
    nut = state.points[0]
    assert nut.title == 'Nut'
    assert nut.reason == '20 of 50 received.'
    assert nut.figures == {'ordered': 50, 'received': 20, 'still_to_come': 30, 'days_late': 0}
    assert state.level == LOW


def test_an_overdue_order_marks_its_open_lines_as_late():
    state = describe(
        purchase(
            target=ago(4),
            lines=[Line(1, 'Screw', quantity=100, done=100), Line(2, 'Nut', quantity=50)],
        ),
        TODAY,
    )
    assert codes(state) == ['overdue', 'line_late']
    overdue = point(state, 'overdue')
    assert overdue.level == HIGH
    assert overdue.reason == f'The target date {ago(4).isoformat()} passed 4 days ago.'
    assert overdue.figures == {'days_late': 4}
    late = point(state, 'line_late')
    assert late.reason == '0 of 50 received. It was due 4 days ago.'
    assert late.figures['days_late'] == 4
    assert state.level == HIGH


def test_a_line_with_its_own_date_is_judged_by_it():
    state = describe(
        purchase(
            target=ahead(30),
            lines=[
                Line(1, 'Screw', quantity=5, due=ago(2)),
                Line(2, 'Nut', quantity=5, due=ahead(2)),
            ],
        ),
        TODAY,
    )
    assert [(p.code, p.title) for p in state.points] == [
        ('line_late', 'Screw'),
        ('line_open', 'Nut'),
    ]


def test_the_later_line_comes_first_among_late_lines():
    state = describe(
        purchase(
            lines=[
                Line(1, 'A little late', quantity=5, due=ago(1)),
                Line(2, 'Very late', quantity=5, due=ago(20)),
            ]
        ),
        TODAY,
    )
    assert [p.title for p in state.points if p.code == 'line_late'] == [
        'Very late',
        'A little late',
    ]


def test_a_draft_is_never_late_but_grows_old():
    fresh = describe(
        purchase('pending', created=ago(2), target=ago(1), lines=[Line(1, 'A', quantity=1)]),
        TODAY,
    )
    assert fresh.headline.startswith('Draft, not placed yet.')
    assert 'line_late' not in codes(fresh)
    assert 'draft_old' not in codes(fresh)
    # The date of a draft that passed is still worth saying.
    assert 'overdue' in codes(fresh)

    old = describe(purchase('pending', created=ago(9), lines=[Line(1, 'A', quantity=1)]), TODAY)
    stale = point(old, 'draft_old')
    assert stale.level == MEDIUM
    assert stale.reason == 'It was created 9 days ago and is still a draft.'


def test_how_old_a_draft_may_be_is_a_parameter():
    order = purchase('pending', created=ago(9), lines=[Line(1, 'A', quantity=1)])
    assert 'draft_old' not in codes(describe(order, TODAY, stale_days=30))


def test_a_near_date_is_named():
    state = describe(purchase(target=ahead(2), lines=[Line(1, 'A', quantity=1)]), TODAY)
    soon = point(state, 'due_soon')
    assert soon.level == MEDIUM
    assert soon.reason == f'The target date {ahead(2).isoformat()} is in 2 days.'
    today = describe(purchase(target=TODAY, lines=[Line(1, 'A', quantity=1)]), TODAY)
    assert point(today, 'due_soon').reason.endswith('is today.')
    assert 'due_soon' not in codes(
        describe(purchase(target=ahead(9), lines=[Line(1, 'A', quantity=1)]), TODAY)
    )


def test_no_date_and_no_lines_are_said():
    state = describe(purchase(lines=[Line(1, 'A', quantity=1)]), TODAY)
    assert 'no_date' in codes(state)
    empty = describe(purchase(), TODAY)
    assert codes(empty) == ['empty']
    assert empty.headline == 'Placed.'


def test_everything_received_means_ready_to_complete():
    state = describe(
        purchase(target=ago(3), lines=[Line(1, 'A', quantity=2, done=2)]),
        TODAY,
    )
    # Late or not: with everything in, the only thing left is to complete it.
    assert codes(state) == ['ready_to_complete']
    assert state.points[0].reason == 'Every line is received. The order can be completed.'


def test_on_hold_is_said():
    state = describe(purchase('on_hold', lines=[Line(1, 'A', quantity=1)]), TODAY)
    assert state.headline.startswith('On hold.')
    assert 'on_hold' in codes(state)


def test_a_closed_order_has_nothing_to_do():
    done = describe(
        purchase(
            'complete', target=ago(10), completed=ago(12), lines=[Line(1, 'A', quantity=1, done=1)]
        ),
        TODAY,
    )
    assert not done.open
    assert done.points == []
    assert done.headline == f'Complete since {ago(12).isoformat()}. On time.'
    late = describe(purchase('complete', target=ago(10), completed=ago(7)), TODAY)
    assert late.headline.endswith('That was 3 days after the target date.')
    assert describe(purchase('cancelled'), TODAY).headline.startswith('Cancelled.')
    assert describe(purchase('lost'), TODAY).headline == 'Marked as lost.'


def test_the_figures_are_for_the_page():
    state = describe(
        purchase(target=ago(4), lines=[Line(1, 'A', quantity=2, done=2), Line(2, 'B', quantity=1)]),
        TODAY,
    )
    assert state.figures == [
        ('Status', 'Placed'),
        ('Target', f'{ago(4).isoformat()} (4 days ago)'),
        ('Lines', '2'),
        ('Received', '1'),
    ]


# --- sales orders ----------------------------------------------------------------


def test_a_sales_line_that_stock_cannot_cover_is_short():
    state = describe(
        sales(lines=[Line(1, 'Chair', part_id=7, quantity=20, done=5, allocated=3, free=4)]),
        TODAY,
    )
    short = point(state, 'line_short')
    assert short.level == HIGH
    assert short.reason == (
        '5 of 20 shipped. 12 still to set aside, but only 4 are free in stock: short by 8.'
    )
    assert short.figures == {
        'ordered': 20,
        'shipped': 5,
        'still_to_ship': 15,
        'set_aside': 3,
        'free_in_stock': 4,
        'short_by': 8,
    }
    assert short.part_id == 7
    assert state.headline == 'In progress. 0 of 1 lines are shipped in full.'


def test_a_sales_line_with_stock_that_is_not_set_aside():
    state = describe(sales(lines=[Line(1, 'Chair', quantity=10, free=25)]), TODAY)
    loose = point(state, 'line_unallocated')
    assert loose.level == MEDIUM
    assert loose.reason == '0 of 10 shipped. 10 still to set aside. 25 are free in stock.'


def test_a_sales_line_that_is_set_aside_waits_for_its_shipment():
    state = describe(
        sales(lines=[Line(1, 'Chair', quantity=10, allocated=10)], pending_shipments=1),
        TODAY,
    )
    assert codes(state) == ['no_date', 'shipment_waiting', 'line_ready']
    assert point(state, 'line_ready').reason == (
        '0 of 10 shipped. 10 set aside, waiting to be shipped.'
    )
    assert point(state, 'shipment_waiting').reason == '1 shipment is prepared and can leave.'


def test_a_waiting_shipment_is_not_good_news_while_a_line_is_short():
    state = describe(
        sales(
            lines=[
                Line(1, 'Chair', quantity=10, allocated=10),
                Line(2, 'Table', quantity=5, free=0),
            ],
            pending_shipments=1,
        ),
        TODAY,
    )
    assert 'shipment_waiting' not in codes(state)
    assert state.points[0].code == 'line_short'


def test_without_the_right_to_view_stock_nothing_is_called_short():
    state = describe(
        sales(lines=[Line(1, 'Chair', quantity=10, allocated=2, free=0)], stock_known=False),
        TODAY,
    )
    loose = point(state, 'line_unallocated')
    assert loose.reason == '0 of 10 shipped. 8 still to set aside.'
    assert 'free_in_stock' not in loose.figures
    assert 'line_short' not in codes(state)


def test_a_shipped_sales_order_waits_to_be_completed():
    state = describe(sales('shipped', lines=[Line(1, 'Chair', quantity=3, done=3)]), TODAY)
    assert state.headline == ('Shipped, not marked complete yet. 1 of 1 lines are shipped in full.')
    assert codes(state) == ['ready_to_complete']
    assert state.points[0].reason == 'Every line is shipped. The order can be completed.'


def test_a_sales_draft_is_called_not_issued():
    state = describe(sales('pending', created=ago(1), lines=[Line(1, 'A', quantity=1)]), TODAY)
    assert state.headline.startswith('Draft, not issued yet.')


# --- return orders ---------------------------------------------------------------


def test_return_lines_are_awaited_then_wait_for_an_outcome():
    state = describe(
        returned(
            issued=ago(3),
            lines=[
                Line(1, 'Widget (serial 25)', quantity=1, done=1),
                Line(2, 'Widget (serial 33)', quantity=1),
                Line(3, 'Widget (serial 40)', quantity=1, done=1, outcome='repair'),
                Line(4, 'Widget (serial 41)', quantity=1, outcome='refund'),
            ],
        ),
        TODAY,
    )
    assert state.headline == (
        'In progress, issued 3 days ago. 2 of 4 items are back, 2 of 4 have an outcome.'
    )
    assert state.lines_done == 1
    open_ = point(state, 'outcome_open')
    assert (open_.title, open_.level) == ('Widget (serial 25)', MEDIUM)
    assert open_.reason == 'Received back, but what happens with it is not decided.'
    awaited = [p for p in state.points if p.code == 'item_awaited']
    assert [p.reason for p in awaited] == [
        'Not received back yet, and no outcome is decided.',
        'Not received back yet. The outcome is set to "refund".',
    ]
    assert state.figures[-2:] == [('Lines', '4'), ('Dealt with', '1')]


def test_a_return_with_every_item_back_and_decided_can_be_completed():
    state = describe(
        returned(lines=[Line(1, 'Widget', quantity=1, done=1, outcome='replace')]), TODAY
    )
    assert codes(state) == ['ready_to_complete']
    assert state.points[0].reason == 'Every line is back and decided. The order can be completed.'


# --- order of the points -----------------------------------------------------------


def test_points_are_sorted_most_serious_first_and_the_order_before_its_lines():
    state = describe(
        purchase(
            'on_hold',
            target=ago(2),
            lines=[Line(1, 'A', quantity=1), Line(2, 'B', quantity=5, due=ahead(5))],
        ),
        TODAY,
    )
    assert [(p.level, p.code) for p in state.points] == [
        (HIGH, 'overdue'),
        (HIGH, 'line_late'),
        (MEDIUM, 'on_hold'),
        (LOW, 'line_open'),
    ]
    assert len({p.key for p in state.points}) == len(state.points)
