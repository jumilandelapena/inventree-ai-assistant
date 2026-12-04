"""The mock's answers for the advice tasks."""

import pytest

from inventree_ai.llm import mock_advice, numbers, schemas


def finding(key, level, codes, **more):
    return {'key': key, 'title': f'Thing {key}', 'level': level, 'codes': codes, **more}


REORDER = {
    'findings': [
        finding('part-1', 'high', ['out', 'runs_out'], supplier='Acme', lead_time_from='orders'),
        finding('part-2', 'medium', ['below_minimum'], supplier='', lead_time_from='default'),
    ]
}
BUILDS = {
    'findings': [
        finding('build-1', 'high', ['short', 'overdue']),
        finding('build-2', 'medium', ['late_delivery', 'waiting']),
        finding('build-3', 'low', ['unallocated']),
    ]
}
ANOMALIES = {
    'findings': [
        finding('repeat_loss-1', 'high', ['repeat_loss'], kind='repeat_loss'),
        finding('count_gap-2', 'medium', ['count_gap'], kind='count_gap', difference=-20),
        finding('count_gap-3', 'medium', ['count_gap'], kind='count_gap', difference=4),
        finding('usage_up-4', 'low', ['usage_up'], kind='usage_up'),
    ]
}
BOM = {
    'findings': [
        finding('inactive-1', 'high', ['inactive']),
        finding('references-2', 'medium', ['references']),
        finding('unvalidated-0', 'low', ['unvalidated']),
    ]
}

CASES = [
    (mock_advice.reorder_notes, REORDER),
    (mock_advice.build_risk_notes, BUILDS),
    (mock_advice.anomaly_notes, ANOMALIES),
    (mock_advice.bom_notes, BOM),
]


@pytest.mark.parametrize(('task', 'facts'), CASES)
def test_every_finding_gets_a_note_in_the_right_shape(task, facts):
    answer = schemas.AdviceNotes.model_validate(task(facts))
    assert [note.key for note in answer.notes] == [item['key'] for item in facts['findings']]
    assert all(note.note for note in answer.notes)
    assert answer.summary


@pytest.mark.parametrize(('task', 'facts'), CASES)
def test_the_mock_states_no_number_of_its_own(task, facts):
    answer = task(facts)
    counts = {'listed': len(facts['findings']), 'levels': [1, 2, 3]}
    assert numbers.backed(answer['summary'], facts, counts)
    for note in answer['notes']:
        assert numbers.unbacked(note['note'], set()) == []


@pytest.mark.parametrize(('task', 'facts'), CASES)
def test_nothing_found_is_said_plainly(task, facts):
    answer = schemas.AdviceNotes.model_validate(task({'findings': []}))
    assert answer.notes == []
    assert answer.summary


def test_reorder_notes_follow_the_first_reason():
    notes = {note['key']: note['note'] for note in mock_advice.reorder_notes(REORDER)['notes']}
    assert notes['part-1'] == 'Order now: there is none left.'
    assert notes['part-2'].startswith('Order with the next purchase')
    assert 'check it with the supplier' in notes['part-2']
    assert notes['part-2'].endswith('No supplier is set for this part.')
    summary = mock_advice.reorder_notes(REORDER)['summary']
    assert summary.startswith('1 of the 2 parts listed cannot wait. Start with Thing part-1.')


def test_build_notes_name_the_first_cause():
    notes = {note['key']: note['note'] for note in mock_advice.build_risk_notes(BUILDS)['notes']}
    assert notes['build-1'].startswith('Buy or free up the missing parts')
    assert notes['build-2'].startswith('Ask the supplier to deliver sooner')
    assert notes['build-3'].startswith('Allocate the stock')


def test_a_count_that_found_more_gets_its_own_advice():
    notes = {note['key']: note['note'] for note in mock_advice.anomaly_notes(ANOMALIES)['notes']}
    assert 'moved or used without a record' in notes['count_gap-2']
    assert 'never booked in' in notes['count_gap-3']


def test_bom_summary_counts_what_stops_a_build():
    assert mock_advice.bom_notes(BOM)['summary'].startswith(
        '1 of the 3 findings would stop a build.'
    )
    minor = {'findings': [finding('unvalidated-0', 'low', ['unvalidated'])]}
    assert mock_advice.bom_notes(minor)['summary'].startswith(
        'None of the 1 findings would stop a build.'
    )


PART = {
    'name': 'C_100nF_0603',
    'description': 'Ceramic capacitor',
    'category': 'Electronics/Capacitors',
}


def place(location_id, path, **more):
    return {'id': location_id, 'path': path, **more}


def test_location_that_already_holds_the_part_wins():
    answer = mock_advice.location_pick(
        {
            'part': PART,
            'candidates': [
                place(1, 'Factory/Shelf A', same_category_parts=2),
                place(2, 'Factory/Shelf B', holds_this_part=400, same_category_parts=1),
            ],
        }
    )
    schemas.LocationPick.model_validate(answer)
    assert answer['location_id'] == 2
    assert 'it already holds this part' in answer['reasoning']
    assert answer['confidence'] == 'high'


def test_location_by_category_and_by_name():
    by_category = mock_advice.location_pick(
        {
            'part': PART,
            'candidates': [
                place(1, 'Factory/Shelf A'),
                place(2, 'Factory/Shelf B', same_category_parts=6),
                place(3, 'Factory/Shelf C', same_category_parts=1),
            ],
        }
    )
    assert by_category['location_id'] == 2
    assert 'it holds 6 other parts of the same category' in by_category['reasoning']
    by_name = mock_advice.location_pick(
        {
            'part': PART,
            'candidates': [place(1, 'Factory/Mechanical'), place(2, 'Factory/Capacitor drawer')],
        }
    )
    assert by_name['location_id'] == 2
    assert 'its name mentions "capacitor"' in by_name['reasoning']


def test_no_location_stands_out():
    answer = mock_advice.location_pick(
        {
            'part': PART,
            'candidates': [place(1, 'Factory/Shelf A'), place(2, 'Factory/Shelf B')],
        }
    )
    assert answer['location_id'] == 0
    assert answer['confidence'] == 'low'
    assert mock_advice.location_pick({'part': PART, 'candidates': []})['location_id'] == 0
