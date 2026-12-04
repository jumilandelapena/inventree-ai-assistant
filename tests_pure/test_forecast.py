"""The arithmetic of the advice features: reorder, build risk, stock anomalies."""

from datetime import date, timedelta

import pytest

from inventree_ai import forecast
from inventree_ai.forecast import (
    BuildJob,
    Count,
    Incoming,
    Move,
    Need,
    Policy,
    Rules,
    Supply,
    assess_builds,
    find_anomalies,
    plan_reorder,
)

POLICY = Policy(window_days=90, lead_days=14, safety_days=7, cover_days=30)
TODAY = date(2026, 6, 15)


def ago(days):
    return TODAY - timedelta(days=days)


# --- numbers -----------------------------------------------------------------


@pytest.mark.parametrize(
    ('value', 'text'),
    [
        (12, '12'),
        (12.0, '12'),
        (3.5, '3.5'),
        (0.25, '0.25'),
        (0.333, '0.33'),
        (12.34, '12.3'),
        (1250.0, '1250'),
        (-0.001, '0'),
        (None, ''),
    ],
)
def test_numbers_are_written_short(value, text):
    assert forecast.n(value) == text


def test_rounded_is_the_number_that_is_written():
    assert forecast.rounded(0.333) == 0.33
    assert forecast.rounded(40.0) == 40
    assert isinstance(forecast.rounded(40.0), int)
    assert forecast.rounded(None) is None


def test_days_word():
    assert forecast.days(1) == '1 day'
    assert forecast.days(14) == '14 days'
    assert forecast.days(2.5) == '2.5 days'


# --- reorder -----------------------------------------------------------------


def supply(**values):
    return Supply(part_id=1, name='Widget', **{'on_hand': 0, **values})


def test_enough_stock_needs_no_order():
    # One a day: 14 days of delivery plus 7 of reserve is 21.
    assert plan_reorder(supply(on_hand=100, used=90), POLICY) is None
    assert plan_reorder(supply(on_hand=21, used=90), POLICY) is None


def test_a_part_nobody_uses_is_left_alone():
    assert plan_reorder(supply(on_hand=0), POLICY) is None


def test_below_the_reorder_point():
    advice = plan_reorder(supply(on_hand=15, used=90), POLICY)
    assert advice.level == 'medium'
    assert advice.codes == ('below_point',)
    assert advice.rate == 1
    assert advice.lasts == 15
    assert advice.reorder_point == 21
    # Up to 14 + 30 days of use plus the reserve of 7, minus the 15 there are.
    assert advice.quantity == 36
    assert advice.packs == 36
    assert advice.key == 'part-1'


def test_running_out_before_a_delivery_is_urgent():
    advice = plan_reorder(supply(on_hand=10, used=90), POLICY)
    assert advice.level == 'high'
    assert advice.codes == ('runs_out',)
    assert advice.reason == (
        'At 1 a day the free stock of 10 lasts 10 days. A delivery takes about 14 days.'
    )


def test_what_is_on_order_counts():
    # Ten in stock would run out, but 30 more are coming.
    assert plan_reorder(supply(on_hand=10, on_order=30, used=90), POLICY) is None
    advice = plan_reorder(supply(on_hand=10, on_order=6, used=90), POLICY)
    assert advice.level == 'medium'
    assert advice.codes == ('below_point',)
    assert advice.quantity == 51 - 16


def test_out_of_stock():
    advice = plan_reorder(supply(on_hand=0, used=45), POLICY)
    assert advice.level == 'high'
    assert advice.codes[0] == 'out'
    assert advice.reason == 'Out of stock. Nothing is on order.'
    assert advice.lasts == 0


def test_open_orders_that_need_more_than_there_is():
    advice = plan_reorder(supply(on_hand=30, needed=50, on_order=10), POLICY)
    assert advice.level == 'high'
    assert advice.codes == ('short',)
    assert advice.free == -20
    assert advice.lasts is None
    assert advice.quantity == 10
    assert advice.reason == 'Open orders need 50. There is 30 in stock and 10 on order.'


def test_minimum_stock_is_the_reserve():
    advice = plan_reorder(supply(on_hand=50, minimum=100), POLICY)
    assert advice.level == 'medium'
    assert advice.codes == ('below_minimum',)
    assert advice.quantity == 50
    assert advice.reason == '50 in stock. The minimum is 100.'
    # An order that is already placed is enough.
    assert plan_reorder(supply(on_hand=50, minimum=100, on_order=500), POLICY) is None


def test_orders_come_in_packs():
    advice = plan_reorder(supply(on_hand=15, used=90, pack=25, multiple=2), POLICY)
    # 36 are wanted: two packs of 25, and packs are ordered in twos.
    assert advice.packs == 2
    assert advice.quantity == 50
    assert plan_reorder(supply(on_hand=15, used=90, pack=100), POLICY).packs == 1
    assert plan_reorder(supply(on_hand=15, used=90, pack=0), POLICY).packs == 36


def test_lead_time_from_past_orders_is_used():
    slow = plan_reorder(supply(on_hand=30, used=90, lead_days=40), POLICY)
    assert slow.lead_days == 40
    assert slow.lead_known is True
    assert slow.codes == ('runs_out',)
    quick = plan_reorder(supply(on_hand=15, used=90), POLICY)
    assert quick.lead_days == 14
    assert quick.lead_known is False


def test_most_urgent_first():
    items = [
        plan_reorder(Supply(part_id=1, name='B', on_hand=15, used=90), POLICY),
        plan_reorder(Supply(part_id=2, name='A', on_hand=5, used=90), POLICY),
        plan_reorder(Supply(part_id=3, name='C', on_hand=0, used=90), POLICY),
    ]
    items.append(plan_reorder(Supply(part_id=4, name='D', on_hand=30, needed=50), POLICY))
    items.sort(key=forecast.reorder_order)
    assert [item.part_id for item in items] == [4, 3, 2, 1]


def test_typical_lead_is_the_median():
    assert forecast.typical_lead([10, 12, 400]) == 12
    assert forecast.typical_lead([0, 0]) == 1
    assert forecast.typical_lead([9]) is None
    assert forecast.typical_lead([-3, None, 9]) is None


# --- build orders ------------------------------------------------------------


def job(build_id, target=None, needs=(), priority=0):
    return BuildJob(
        build_id=build_id,
        reference=f'BO{build_id:04d}',
        title='Table',
        target=target,
        priority=priority,
        needs=tuple(needs),
    )


def test_a_build_with_everything_set_aside_is_not_listed():
    ready = job(1, needs=[Need(part_id=7, name='Leg', required=40, allocated=40)])
    assert assess_builds([ready], {7: 0}, {}, TODAY) == []


def test_stock_goes_to_the_build_that_is_due_first():
    later = job(1, target=ago(-30), needs=[Need(part_id=7, name='Leg', required=60)])
    sooner = job(2, target=ago(-5), needs=[Need(part_id=7, name='Leg', required=60)])
    risks = assess_builds([later, sooner], {7: 80}, {}, TODAY)
    assert [risk.build_id for risk in risks] == [1, 2]
    short, loose = risks
    assert short.level == 'high'
    assert short.codes == ('short',)
    assert short.held[0].from_stock == 20
    assert short.held[0].short == 40
    assert short.reason == '1 of 1 lines cannot be covered: Leg. Leg is short by 40.'
    assert loose.level == 'low'
    assert loose.codes == ('unallocated',)
    assert loose.reason == 'Stock is there for all lines, but 1 of 1 are not set aside.'


def test_a_shortfall_that_is_on_order_waits():
    build = job(1, target=ago(-10), needs=[Need(part_id=7, name='Leg', required=50, allocated=10)])
    on_time = assess_builds([build], {7: 10}, {7: Incoming(100, ago(-3))}, TODAY)[0]
    assert on_time.level == 'medium'
    assert on_time.codes == ('waiting',)
    assert on_time.held[0].missing == 40
    assert on_time.held[0].short == 30
    assert on_time.held[0].on_order == 30
    late = assess_builds([build], {7: 10}, {7: Incoming(100, ago(-20))}, TODAY)[0]
    assert late.codes == ('late_delivery', 'waiting')
    assert 'due after the target date' in late.reason
    undated = assess_builds([build], {7: 10}, {7: Incoming(100)}, TODAY)[0]
    assert undated.codes == ('no_date', 'waiting')


def test_an_order_that_is_too_small_does_not_cover():
    build = job(1, needs=[Need(part_id=7, name='Leg', required=50)])
    risk = assess_builds([build], {}, {7: Incoming(20, ago(-3))}, TODAY)[0]
    assert risk.level == 'high'
    assert risk.held[0].state == 'short'
    assert 'Leg is short by 30.' in risk.reason


def test_orders_are_not_counted_twice():
    first = job(1, target=ago(-5), needs=[Need(part_id=7, name='Leg', required=30)])
    second = job(2, target=ago(-9), needs=[Need(part_id=7, name='Leg', required=30)])
    risks = assess_builds([first, second], {}, {7: Incoming(30, ago(-2))}, TODAY)
    states = {risk.build_id: risk.held[0].state for risk in risks}
    assert states == {1: 'waiting', 2: 'short'}


def test_an_overdue_build():
    build = job(1, target=ago(12), needs=[Need(part_id=7, name='Leg', required=5, allocated=5)])
    risk = assess_builds([build], {}, {}, TODAY)[0]
    assert risk.level == 'medium'
    assert risk.codes == ('overdue',)
    assert risk.days_late == 12
    assert risk.reason == 'The target date passed 12 days ago.'


def test_the_worst_build_is_first_and_lines_are_ordered():
    mixed = job(
        1,
        needs=[
            Need(part_id=1, name='Top', required=4),
            Need(part_id=2, name='Leg', required=16),
            Need(part_id=3, name='Screw', required=64),
        ],
    )
    fine = job(2, needs=[Need(part_id=1, name='Top', required=1)])
    risks = assess_builds([fine, mixed], {1: 10, 3: 4}, {3: Incoming(100, ago(-1))}, TODAY)
    assert [risk.build_id for risk in risks] == [1, 2]
    worst = risks[0]
    assert [line.state for line in worst.held] == ['short', 'waiting', 'unallocated']
    assert worst.count('short') == 1
    assert worst.lines == 3


# --- stock anomalies ---------------------------------------------------------


def count(before, after, days_ago=10, part_id=1, name='Widget', location=''):
    return Count(
        part_id=part_id, name=name, day=ago(days_ago), before=before, after=after, location=location
    )


def move(amount, days_ago, manual=False, part_id=1, name='Widget'):
    return Move(part_id=part_id, name=name, day=ago(days_ago), amount=amount, manual=manual)


def test_a_small_correction_is_not_an_anomaly():
    assert find_anomalies([count(100, 95)], [], TODAY) == []
    # Half a unit out of two is a large share but not a real difference.
    assert find_anomalies([count(2, 1.5)], [], TODAY) == []


def test_a_count_that_is_off():
    found = find_anomalies([count(100, 80, location='Shelf A')], [], TODAY)
    assert len(found) == 1
    gap = found[0]
    assert gap.kind == 'count_gap'
    assert gap.level == 'medium'
    assert gap.key == 'count_gap-1'
    assert gap.figures['difference'] == -20
    assert gap.figures['percent'] == 20
    assert gap.reason == ('A count in Shelf A found 80 where 100 was on record: 20 fewer (20%).')
    assert find_anomalies([count(100, 60)], [], TODAY)[0].level == 'high'
    assert 'more' in find_anomalies([count(10, 14)], [], TODAY)[0].reason
    assert find_anomalies([count(0, 6)], [], TODAY)[0].figures['percent'] == 100


def test_only_the_worst_count_of_a_part_is_reported():
    found = find_anomalies([count(100, 80, 40), count(100, 50, 20)], [], TODAY)
    assert len(found) == 1
    assert found[0].figures['counted'] == 50


def test_counts_that_keep_coming_up_short():
    counts = [count(100, 97, 100), count(97, 95, 60), count(95, 90, 5)]
    found = find_anomalies(counts, [], TODAY)
    assert [item.kind for item in found] == ['repeat_loss']
    assert found[0].level == 'high'
    assert found[0].figures['counts_short'] == 3
    assert found[0].figures['units_missing'] == 10
    assert found[0].reason == 'Counted short 3 times in 180 days, 10 missing in total.'


def test_old_history_is_ignored():
    counts = [count(100, 50, 400)]
    assert find_anomalies(counts, [], TODAY) == []
    assert find_anomalies(counts, [], TODAY, Rules(window_days=500))[0].kind == 'count_gap'


def test_a_removal_far_above_the_usual():
    usual = [move(5, days_ago, manual=True) for days_ago in (170, 150, 130, 110)]
    found = find_anomalies([], [*usual, move(25, 100, manual=True)], TODAY)
    odd = [item for item in found if item.kind == 'odd_removal']
    assert len(odd) == 1
    assert odd[0].level == 'medium'
    assert odd[0].figures['removed'] == 25
    assert odd[0].figures['usual_removal'] == 5
    assert odd[0].figures['times_the_usual'] == 5
    # With too little history there is nothing to compare with.
    few = [*usual[:2], move(25, 100, manual=True)]
    assert [item for item in find_anomalies([], few, TODAY) if item.kind == 'odd_removal'] == []
    # Stock taken by a build order is not a removal by hand.
    built = [*usual, move(25, 100)]
    assert [item for item in find_anomalies([], built, TODAY) if item.kind == 'odd_removal'] == []


def test_use_that_jumps():
    earlier = [move(10, days_ago) for days_ago in (150, 110, 70)]
    recent = [move(20, days_ago) for days_ago in (20, 10, 2)]
    found = find_anomalies([], [*earlier, *recent], TODAY)
    assert [item.kind for item in found] == ['usage_up']
    assert found[0].level == 'low'
    assert found[0].figures['use_per_day_now'] == 2
    assert found[0].figures['use_per_day_before'] == 0.2
    assert found[0].figures['times_as_much'] == 10
    assert found[0].reason == (
        'Use went up to 2 a day in the last 30 days. Before, it was 0.2 a day.'
    )


def test_a_large_removal_is_not_odd_when_use_went_up():
    earlier = [move(6, days_ago, manual=True) for days_ago in (160, 120, 80)]
    recent = [move(30, days_ago, manual=True) for days_ago in (25, 18, 11, 4)]
    found = find_anomalies([], [*earlier, *recent], TODAY)
    assert [item.kind for item in found] == ['usage_up']


def test_use_that_stops():
    earlier = [move(10, days_ago) for days_ago in (150, 110, 70)]
    found = find_anomalies([], earlier, TODAY)
    assert [item.kind for item in found] == ['usage_down']
    assert found[0].figures['last_use'] == ago(70).isoformat()
    # Steady use is not reported.
    steady = [*earlier, move(10, 20)]
    assert find_anomalies([], steady, TODAY) == []


def test_findings_are_sorted_by_level_then_strength():
    counts = [
        count(100, 80, part_id=1, name='Medium'),
        count(100, 40, part_id=2, name='High'),
        count(100, 10, part_id=3, name='Higher'),
    ]
    found = find_anomalies(counts, [], TODAY)
    assert [item.name for item in found] == ['Higher', 'High', 'Medium']
