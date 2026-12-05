"""The history of a record, counted from its audit log."""

from datetime import date, datetime

from inventree_ai import history
from inventree_ai.forecast import HIGH, LOW, MEDIUM
from inventree_ai.history import CREATE, DELETE, UPDATE, Change, Entry, story
from inventree_ai.llm import mock_operations, numbers

TODAY = date(2026, 6, 15)


def at(day, hour=12):
    return datetime(2026, *day, hour)


def own(day, who='sam', action=UPDATE, **changes):
    return Entry(
        at=at(day),
        action=action,
        kind='purchaseorder',
        who=who,
        name='PO-1',
        changes={
            name: value if isinstance(value, Change) else Change(*value)
            for name, value in changes.items()
        },
    )


def child(day, who='sam', action=UPDATE, kind='purchaseorderlineitem', name='5 x Screw', **more):
    event = more.pop('event', '')
    return Entry(
        at=at(day),
        action=action,
        kind=kind,
        own=False,
        who=who,
        name=name,
        event=event,
        changes={name: Change(*value) for name, value in more.items()},
    )


def point(told, key):
    return next(point for point in told.points if point.key == key)


def keys(told):
    return [point.key for point in told.points]


CREATED = own((5, 1), 'ana', CREATE)


def test_an_empty_log_says_so():
    told = story([], TODAY, 'part')
    assert told.headline == 'The audit log has no entry for this part.'
    assert (told.points, told.figures, told.entries) == ([], [], 0)


def test_the_headline_counts_entries_people_and_the_last_change():
    told = story([CREATED, own((6, 12), status=('Pending', 'Placed'))], TODAY, 'purchase order')
    assert (
        told.headline == '2 entries since 2026-05-01, by 2 people. The last one is from 3 days ago.'
    )
    assert told.figures == [
        ('Entries', '2'),
        ('First', '2026-05-01'),
        ('Last', '2026-06-12 (3 days ago)'),
        ('People', '2'),
    ]
    one = story([own((6, 15), '', CREATE)], TODAY)
    assert one.headline == '1 entry on 2026-06-15. The last one is from today.'


def test_when_it_was_made_and_by_whom():
    made = point(story([CREATED], TODAY, 'purchase order'), 'created')
    assert made.reason == 'Made on 2026-05-01 by ana, 45 days ago.'
    assert made.figures == {'created': '2026-05-01', 'created_by': 'ana'}
    # A record that is older than the log.
    old = point(story([own((6, 1), status=('Pending', 'Placed'))], TODAY, 'part'), 'created')
    assert old.title == 'Before the log'
    assert old.reason == (
        'The log does not show when this part was made. Its first entry is from 2026-06-01.'
    )


def test_the_status_is_followed_step_by_step():
    told = story(
        [
            CREATED,
            own((5, 3), 'ben', status=('Pending', 'Placed')),
            own((6, 1), 'ana', status=('Placed', 'On hold')),
        ],
        TODAY,
    )
    status = point(told, 'status')
    assert (status.level, status.title) == (MEDIUM, 'Status changed twice')
    assert status.reason == 'The status is On hold since 2026-06-01, set by ana.'
    assert status.items == (
        ('2026-05-03', 'Pending → Placed by ben'),
        ('2026-06-01', 'Placed → On hold by ana'),
    )
    assert status.figures['status_changes'] == 2


def test_a_date_that_keeps_moving_stands_out():
    once = story([CREATED, own((5, 9), target_date=('2026-06-01', '2026-06-20'))], TODAY)
    assert point(once, 'dates').level == MEDIUM
    told = story(
        [
            CREATED,
            own((5, 9), target_date=('2026-06-01', '2026-06-20')),
            own(
                (5, 20),
                'ben',
                target_date=('2026-06-20', '2026-07-04'),
                start_date=('', '2026-06-01'),
            ),
        ],
        TODAY,
    )
    dates = point(told, 'dates')
    assert dates.level == HIGH
    assert dates.reason == (
        'The target date was changed twice, last on 2026-05-20 by ben: 2026-06-20 → 2026-07-04.'
    )
    assert dates.figures == {'date_changes': 3, 'most_moved': 'target date', 'times_moved': 2}
    assert dates.items[-1] == ('2026-05-20', 'target date: 2026-06-20 → 2026-07-04 by ben')
    assert ('2026-05-20', 'start date: empty → 2026-06-01 by ben') in dates.items


def test_other_edits_are_counted_per_field_and_links_show_no_values():
    told = story(
        [
            CREATED,
            own((5, 2), description=('Bags', 'Bags of connectors')),
            own(
                (5, 4),
                'ben',
                description=('Bags of connectors', 'Connectors'),
                supplier=Change(shown=False),
            ),
            own((5, 5), reference_int=('1', '2'), status_custom_key=('0', '')),
        ],
        TODAY,
    )
    fields = point(told, 'fields')
    assert (
        fields.reason
        == '2 fields were edited, 3 changes in all. Most often: description, supplier.'
    )
    assert fields.items == (
        (
            'description',
            'changed twice, last on 2026-05-04 by ben: Bags of connectors → Connectors',
        ),
        ('supplier', 'changed once, last on 2026-05-04 by ben'),
    )
    # Bookkeeping of InvenTree is not an edit.
    assert fields.figures == {'fields_edited': 2, 'field_changes': 3}


def test_lines_are_told_apart_from_the_order_itself():
    told = story(
        [
            CREATED,
            child((5, 1), 'ana', CREATE),
            child((5, 1), 'ana', CREATE, name='40 x Nut'),
            child((5, 8), 'ben', quantity=('34', '17'), notes=('x', '')),
            child((5, 9), 'ben', purchase_price=('18', '20')),
            child((5, 12), 'cy', DELETE, name='40 x Nut'),
        ],
        TODAY,
    )
    lines = point(told, 'children-purchaseorderlineitem')
    assert (lines.level, lines.title) == (MEDIUM, 'Lines')
    assert lines.reason == (
        'Lines: 2 added, 2 changes, 1 removed. A quantity or a price was changed twice.'
    )
    assert lines.items == (
        ('2026-05-08', 'quantity of "5 x Screw": 34 → 17 by ben'),
        ('2026-05-09', 'purchase price of "5 x Screw": 18 → 20 by ben'),
        ('2026-05-12', '"40 x Nut" was removed by cy'),
    )
    assert lines.figures == {
        'added': 2,
        'changed': 2,
        'removed': 1,
        'quantity_or_price_changes': 2,
    }
    # Lines that were only added are nothing to look into.
    added = story([CREATED, child((5, 1), action=CREATE)], TODAY)
    assert point(added, 'children-purchaseorderlineitem').level == LOW


def test_each_kind_of_child_gets_its_own_point_and_a_label():
    told = story(
        [
            child((5, 1), action=CREATE, kind='partparameter', name='Resistance'),
            child((5, 2), action=CREATE, kind='bomitem', name='Leg'),
            child((5, 3), kind='bomitem', name='Leg', quantity=('4', '6')),
            child((5, 4), action=CREATE, kind='somethingnew', name='x'),
        ],
        TODAY,
    )
    assert keys(told)[1:4] == [
        'children-bomitem',
        'children-partparameter',
        'children-somethingnew',
    ]
    assert point(told, 'children-bomitem').title == 'BOM lines'
    assert point(told, 'children-somethingnew').title == 'Somethingnew'


def test_named_events_are_counted_by_their_label():
    item = [
        Entry(at(day), UPDATE, 'stockitem', who=who, event=label)
        for day, who, label in (
            ((5, 1), 'ana', 'Stock counted'),
            ((5, 9), 'ben', 'Stock removed'),
            ((6, 2), 'ben', 'Stock removed'),
        )
    ]
    events = point(story(item, TODAY, 'stock item'), 'events-own')
    assert events.title == 'What was done'
    assert events.reason == (
        '3 events are logged on this record. The most common is "Stock removed", twice.'
    )
    assert events.items == (
        ('Stock removed', 'twice, last on 2026-06-02 by ben'),
        ('Stock counted', 'once, last on 2026-05-01 by ana'),
    )
    # For a part, the events of its stock items are one point, not one per item.
    part = story(
        [
            child((5, 1), kind='stockitem', action=CREATE, event='Stock item created', name='#1'),
            child((5, 2), kind='stockitem', event='Stock removed', name='#1'),
        ],
        TODAY,
        'part',
    )
    assert point(part, 'events-stock').title == 'What was done with its stock'
    assert 'children-stockitem' not in keys(part)


def test_who_made_the_entries():
    told = story(
        [
            CREATED,
            own((5, 2), 'ben', a=('1', '2')),
            own((5, 3), 'ben', a=('2', '3')),
            own((5, 4), ''),
        ],
        TODAY,
    )
    people = point(told, 'people')
    assert people.reason == '2 people made 3 entries: ben (2), ana (1). 1 entry has no name.'
    assert people.figures == {
        'people': 2,
        'entries_with_a_name': 3,
        'entries_without_a_name': 1,
    }
    assert 'people' not in keys(story([own((5, 4), '', CREATE)], TODAY))


def test_a_day_with_most_of_the_entries_is_named():
    burst = [own((5, 20), a=(str(index), str(index + 1))) for index in range(6)]
    told = story([CREATED, *burst], TODAY)
    assert point(told, 'busiest').reason == '6 of the 7 entries are from 2026-05-20.'
    # A few entries on a day are nothing special, and one day cannot stand out.
    assert 'busiest' not in keys(story([CREATED, *burst[:3]], TODAY))
    assert 'busiest' not in keys(story(burst, TODAY))


def test_a_long_pause_is_named():
    since = story([own((3, 1), action=CREATE), own((3, 10), a=('1', '2'))], TODAY)
    assert point(since, 'quiet').reason == 'Nothing was changed for 97 days, since 2026-03-10.'
    between = story([own((1, 5), action=CREATE), own((6, 10), a=('1', '2'))], TODAY)
    assert point(between, 'quiet').reason == (
        'The longest pause was 156 days, from 2026-01-05 to 2026-06-10.'
    )
    assert 'quiet' not in keys(story([own((6, 1), action=CREATE)], TODAY))


def test_entries_are_put_in_the_order_they_happened():
    told = story(
        [
            own((6, 1), 'ana', status=('Placed', 'Complete')),
            own((5, 3), 'ben', status=('Pending', 'Placed')),
        ],
        TODAY,
    )
    assert point(told, 'status').figures['status_now'] == 'Complete'


# --- the mock's words ------------------------------------------------------------


def as_facts(told):
    return {
        'record': {'headline': told.headline},
        'findings': [
            {
                'key': item.key,
                'title': item.title,
                'level': item.level,
                'codes': [item.code],
                'statement': item.reason,
                'details': [f'{label}: {words}' for label, words in item.items],
                **item.figures,
            }
            for item in told.points
        ],
    }


def test_the_mock_tells_the_story_from_the_statements():
    told = story(
        [
            CREATED,
            own((5, 9), target_date=('2026-06-01', '2026-06-20')),
            own((5, 20), 'ben', target_date=('2026-06-20', '2026-07-04')),
            child((5, 8), 'ben', quantity=('34', '17')),
        ],
        TODAY,
        'purchase order',
    )
    facts = as_facts(told)
    answer = mock_operations.history_notes(facts)
    assert answer['summary'].startswith(told.headline)
    # What stands out is told first.
    assert answer['summary'].index('The target date was changed twice') < answer['summary'].index(
        'Made on 2026-05-01'
    )
    assert numbers.backed(answer['summary'], facts)
    assert {note['key'] for note in answer['notes']} == {
        'dates',
        'children-purchaseorderlineitem',
    }
    assert len(answer['summary']) < 700


def test_the_mock_has_nothing_to_tell_without_points():
    assert mock_operations.history_notes({})['notes'] == []


def test_the_field_label_is_plain_words():
    assert history.field_label('target_date') == 'target date'
