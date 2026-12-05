import pytest

from inventree_ai.llm import fixtures, gateway, mock
from inventree_ai.llm import mock_catalogue as catalogue
from inventree_ai.llm.tasks import TASKS

RESISTORS = 'Electronics/Passives/Resistors'
CAPACITORS = 'Electronics/Passives/Capacitors'
FASTENERS = 'Mechanical/Fasteners'

CATEGORIES = [
    {'id': 5, 'path': RESISTORS, 'keywords': '', 'usual_parameters': ['Resistance', 'Tolerance']},
    {'id': 6, 'path': CAPACITORS, 'keywords': 'mlcc', 'usual_parameters': ['Capacitance']},
    {'id': 3, 'path': FASTENERS, 'keywords': 'screw bolt nut', 'usual_parameters': ['Thread']},
]

RESISTOR = {
    'id': 44,
    'name': 'R_100K_0603_1%',
    'description': '100K resistor in 0603 SMD package',
    'category': RESISTORS,
    'parameters': {'Resistance': '100kohm', 'Package': '0603', 'Tolerance': '1'},
}


def candidate(part_id, name, **extra):
    return {
        'id': part_id,
        'name': name,
        'description': '',
        'category': RESISTORS,
        'parameters': {},
        **extra,
    }


# --- category ---------------------------------------------------------------


def test_category_is_picked_from_the_words_of_the_part():
    part = {'name': 'R_47K_0805_5%', 'description': '47K resistor in 0805 SMD package'}
    answer = catalogue.category_pick({'part': part, 'candidates': CATEGORIES})
    assert answer['category_id'] == 5
    assert answer['confidence'] == 'high'
    assert 'resistors' in answer['reasoning']


def test_category_keywords_and_usual_parameters_count():
    part = {'name': 'M3x10', 'description': 'Socket head screw', 'parameters': {'Thread': '3'}}
    answer = catalogue.category_pick({'part': part, 'candidates': CATEGORIES})
    assert answer['category_id'] == 3
    assert 'Thread' in answer['reasoning']


def test_no_matching_category_answers_zero():
    part = {'name': 'Widget', 'description': 'A thing'}
    answer = catalogue.category_pick({'part': part, 'candidates': CATEGORIES})
    assert answer['category_id'] == 0
    assert answer['confidence'] == 'low'
    assert catalogue.category_pick({'part': part, 'candidates': []})['category_id'] == 0


# --- parameters -------------------------------------------------------------

TEMPLATES = [
    {'id': 233, 'name': 'Resistance', 'units': 'ohms'},
    {'id': 232, 'name': 'Package', 'units': ''},
    {'id': 234, 'name': 'Tolerance', 'units': 'percent'},
]


def values(answer):
    return {entry['template_id']: entry['value'] for entry in answer['parameters']}


def test_parameters_are_read_from_the_name():
    part = {'name': 'R_33K_0603_1%', 'description': '33K resistor in 0603 SMD package'}
    answer = catalogue.parameter_values({'part': part, 'templates': TEMPLATES})
    assert values(answer) == {233: '33kohm', 232: '0603', 234: '1'}
    assert answer['confidence'] == 'high'
    evidence = {entry['template_id']: entry['evidence'] for entry in answer['parameters']}
    # The evidence quotes the piece of text, not the value made from it.
    assert '"33K"' in evidence[233]


def test_a_decimal_marker_inside_the_value_is_understood():
    part = {'name': 'R_4K7_0805', 'description': 'Resistor 4K7'}
    answer = catalogue.parameter_values({'part': part, 'templates': TEMPLATES[:1]})
    assert values(answer) == {233: '4.7kohm'}


def test_a_value_code_is_not_a_resistance_without_the_word():
    part = {'name': 'Bracket 10R', 'description': 'Steel bracket, revision 10R'}
    answer = catalogue.parameter_values({'part': part, 'templates': TEMPLATES[:1]})
    assert answer['parameters'] == []
    assert answer['confidence'] == 'low'


def test_the_category_default_fills_an_empty_template_only():
    part = {'name': 'R_33K', 'description': '33K resistor'}
    empty = {'id': 248, 'name': 'Power', 'units': 'W', 'category_default': '0.1'}
    answer = catalogue.parameter_values({'part': part, 'templates': [empty]})
    assert values(answer) == {248: '0.1'}
    assert answer['parameters'][0]['evidence'] == 'Default value of the category.'

    # The default is already there: nothing to suggest.
    held = {**empty, 'current_value': '0.1'}
    assert catalogue.parameter_values({'part': part, 'templates': [held]})['parameters'] == []


def test_a_copied_default_is_replaced_only_when_the_text_says_otherwise():
    package = {'id': 232, 'name': 'Package', 'current_value': '0805', 'category_default': '0805'}
    clash = {'name': 'R_33K_0603_1%', 'description': '33K resistor in 0603 SMD package'}
    assert values(catalogue.parameter_values({'part': clash, 'templates': [package]})) == {
        232: '0603'
    }
    agree = {'name': 'R_33K_0805_1%', 'description': '33K resistor in 0805 SMD package'}
    assert catalogue.parameter_values({'part': agree, 'templates': [package]})['parameters'] == []
    silent = {'name': 'R_33K', 'description': '33K resistor'}
    assert catalogue.parameter_values({'part': silent, 'templates': [package]})['parameters'] == []


def test_choices_are_answered_as_they_are_spelled():
    part = {'name': 'Paint', 'description': 'blue paint, 1 litre'}
    colour = {'id': 9, 'name': 'Colour', 'choices': ['Red', 'Blue']}
    assert values(catalogue.parameter_values({'part': part, 'templates': [colour]})) == {9: 'Blue'}
    # A value that is not one of the choices is never suggested.
    other = {'id': 9, 'name': 'Colour', 'choices': ['Red', 'Green']}
    assert catalogue.parameter_values({'part': part, 'templates': [other]})['parameters'] == []


def test_mechanical_values_come_from_the_size_code():
    part = {'name': 'M3x10 screw', 'description': 'Stainless steel socket head cap screw'}
    templates = [
        {'id': 1, 'name': 'Thread'},
        {'id': 2, 'name': 'Length', 'units': 'mm'},
        {'id': 3, 'name': 'Material'},
    ]
    answer = catalogue.parameter_values({'part': part, 'templates': templates})
    assert values(answer) == {1: '3', 2: '10', 3: 'Stainless Steel'}


# --- duplicates ---------------------------------------------------------------


def verdicts(answer):
    return {match['part_id']: match['verdict'] for match in answer['matches']}


def test_a_twin_with_other_separators_is_a_duplicate():
    twin = candidate(900, 'R 100K 0603 1%', description='100K resistor 0603')
    answer = catalogue.duplicate_check({'part': RESISTOR, 'candidates': [twin]})
    assert verdicts(answer) == {900: 'duplicate'}
    assert answer['summary'].startswith('1 of 1')


def test_a_twin_with_matching_parameters_says_so():
    twin = candidate(900, 'r-100k-0603-1%', parameters={'Resistance': '100 kOhm'})
    answer = catalogue.duplicate_check({'part': RESISTOR, 'candidates': [twin]})
    assert verdicts(answer) == {900: 'duplicate'}
    assert 'resistance' in answer['matches'][0]['reasoning']


def test_another_value_is_a_variant():
    other = candidate(45, 'R_10K_0603_1%', parameters={'Resistance': '10kohm', 'Package': '0603'})
    answer = catalogue.duplicate_check({'part': RESISTOR, 'candidates': [other]})
    assert verdicts(answer) == {45: 'variant'}
    assert 'resistance (100kohm vs 10kohm)' in answer['matches'][0]['reasoning']
    assert answer['summary'].startswith('None of the 1')


def test_the_same_name_with_a_differing_parameter_is_not_a_duplicate():
    other = candidate(46, 'R 100K 0603 1%', parameters={'Package': '0805'})
    assert verdicts(catalogue.duplicate_check({'part': RESISTOR, 'candidates': [other]})) == {
        46: 'variant'
    }


def test_blank_parameters_are_not_a_difference():
    twin = candidate(900, 'R 100K 0603 1%', parameters={'Package': '', 'Resistance': ''})
    assert verdicts(catalogue.duplicate_check({'part': RESISTOR, 'candidates': [twin]})) == {
        900: 'duplicate'
    }


def test_the_same_ipn_is_a_duplicate():
    part = {**RESISTOR, 'ipn': 'RES-0044'}
    twin = candidate(901, 'Resistor 100K', ipn='RES-0044')
    assert verdicts(catalogue.duplicate_check({'part': part, 'candidates': [twin]})) == {
        901: 'duplicate'
    }


def test_another_category_is_a_different_part():
    screw = candidate(70, 'M3x10 screw', category=FASTENERS)
    assert verdicts(catalogue.duplicate_check({'part': RESISTOR, 'candidates': [screw]})) == {
        70: 'different'
    }


def test_every_candidate_gets_an_entry():
    candidates = [candidate(number, f'R_{number}K_0603_1%') for number in (1, 2, 3)]
    answer = catalogue.duplicate_check({'part': RESISTOR, 'candidates': candidates})
    assert [match['part_id'] for match in answer['matches']] == [1, 2, 3]


# --- alternatives -------------------------------------------------------------


def fits(answer):
    return {entry['part_id']: entry['fit'] for entry in answer['alternatives']}


def test_alternatives_are_graded_by_their_parameters():
    candidates = [
        candidate(1, 'R_100K_0603_1%_B', parameters=dict(RESISTOR['parameters'])),
        candidate(2, 'R_100K_0603', parameters={'Resistance': '100kohm', 'Package': '0603'}),
        candidate(3, 'R_100K_0805_1%', parameters={**RESISTOR['parameters'], 'Package': '0805'}),
        candidate(4, 'R_10K_0603_1%', parameters={**RESISTOR['parameters'], 'Resistance': '10k'}),
    ]
    answer = catalogue.alternatives({'part': RESISTOR, 'candidates': candidates})
    assert fits(answer) == {1: 'drop-in', 2: 'close', 3: 'partial', 4: 'none'}
    # Best replacement first.
    assert [entry['part_id'] for entry in answer['alternatives']] == [1, 2, 3, 4]
    assert answer['summary'].startswith('1 drop-in and 1 close alternative(s) among 4')
    reasons = {entry['part_id']: entry['reasoning'] for entry in answer['alternatives']}
    assert 'Not stated: tolerance' in reasons[2]
    assert 'package (0603 vs 0805)' in reasons[3]


def test_another_category_is_never_an_alternative():
    same = candidate(8, 'Thing', category=FASTENERS, parameters=dict(RESISTOR['parameters']))
    answer = catalogue.alternatives({'part': RESISTOR, 'candidates': [same]})
    assert fits(answer) == {8: 'none'}
    assert 'Another category' in answer['alternatives'][0]['reasoning']


def test_stock_breaks_a_tie_between_equal_fits():
    parameters = dict(RESISTOR['parameters'])
    candidates = [
        candidate(1, 'A', parameters=parameters, in_stock=0, similarity=0.9),
        candidate(2, 'B', parameters=parameters, in_stock=250, similarity=0.4),
    ]
    answer = catalogue.alternatives({'part': RESISTOR, 'candidates': candidates})
    assert [entry['part_id'] for entry in answer['alternatives']] == [2, 1]


def test_without_parameters_the_text_similarity_decides():
    bare = {'id': 1, 'name': 'Blue paint', 'category': 'Paint', 'parameters': {}}
    candidates = [
        candidate(2, 'Blue paint 1L', category='Paint', similarity=0.85),
        candidate(3, 'Paint', category='Paint', similarity=0.6),
        candidate(4, 'Brush', category='Paint', similarity=0.2),
    ]
    answer = catalogue.alternatives({'part': bare, 'candidates': candidates})
    assert fits(answer) == {2: 'close', 3: 'partial', 4: 'none'}
    assert 'No parameters to compare' in answer['alternatives'][0]['reasoning']


# --- search -------------------------------------------------------------------

SHELF = [
    {
        'id': 55,
        'name': 'C_100nF_0603',
        'description': '100nF capacitor in 0603 SMD package',
        'category': CAPACITORS,
        'score': 0.55,
    },
    {
        'id': 44,
        'name': 'R_100K_0603_1%',
        'description': '100K resistor in 0603 SMD package',
        'category': RESISTORS,
        'score': 0.26,
    },
    {
        'id': 70,
        'name': 'M3x10 screw',
        'description': 'Stainless steel socket head cap screw',
        'category': FASTENERS,
        'score': 0.26,
    },
]


def test_search_keeps_the_parts_that_hold_most_of_the_words():
    answer = catalogue.search_ranking({'query': '100 nF caps in 0603', 'candidates': SHELF})
    assert [hit['part_id'] for hit in answer['results']] == [55]
    assert answer['results'][0]['reason'] == 'Matches: 100nf, capacitor, 0603.'
    assert '100nf, capacitor, 0603' in answer['interpretation']


def test_a_partial_match_says_what_is_missing():
    answer = catalogue.search_ranking({'query': 'resistor 0603 5%', 'candidates': SHELF})
    assert [hit['part_id'] for hit in answer['results']] == [44]
    assert answer['results'][0]['reason'] == 'Matches: resistor, 0603. Not found: 5%.'


def test_a_search_nothing_matches_gives_an_empty_list():
    answer = catalogue.search_ranking({'query': 'zzzqqq xyzzy', 'candidates': SHELF})
    assert answer['results'] == []


def test_search_returns_at_most_ten_results_best_first():
    shelf = [
        {'id': number, 'name': f'Blue paint {number}', 'score': number / 100}
        for number in range(1, 16)
    ]
    answer = catalogue.search_ranking({'query': 'blue paint', 'candidates': shelf})
    ids = [hit['part_id'] for hit in answer['results']]
    assert len(ids) == 10
    assert ids[0] == 15


# --- every mock answers in the shape of its task ------------------------------

FACTS = {
    'part_copy': {'name': 'Widget'},
    'category_pick': {'part': RESISTOR, 'candidates': CATEGORIES},
    'parameter_values': {'part': RESISTOR, 'templates': TEMPLATES},
    'duplicate_check': {'part': RESISTOR, 'candidates': [candidate(900, 'R 100K 0603 1%')]},
    'alternatives': {'part': RESISTOR, 'candidates': [candidate(45, 'R_10K_0603_1%')]},
    'search_ranking': {'query': 'resistor 0603', 'candidates': SHELF},
    'datasheet_values': {
        'part': {'name': 'C_10uF_0805', 'description': 'Ceramic capacitor'},
        'templates': TEMPLATES,
        '_files': [{'sha256': fixtures.DATASHEET_CAPACITOR}],
    },
    'label_reading': {'_files': [{'sha256': fixtures.LABEL_CAPACITOR}]},
    'bom_mapping': {
        'rows': [['Part Number', 'Qty'], ['R_10K_0603_1%', '2']],
        'fields': [
            {'field': 'sub_part', 'label': 'Component', 'lookup_fields': ['pk', 'name']},
            {'field': 'raw_amount', 'label': 'Amount'},
        ],
    },
    'question_spec': {
        'question': 'resistors with less than 100 in stock',
        'today': '2026-12-05',
        'may_see': ['part', 'stock'],
        'categories': ['Electronics', 'Electronics/Passives/Resistors'],
    },
    'report_spec': {
        'question': 'how many parts per category',
        'today': '2026-12-05',
        'may_see': ['part', 'stock'],
        'categories': ['Electronics', 'Electronics/Passives/Resistors'],
    },
    'reorder_notes': {
        'findings': [
            {'key': 'part-1', 'title': 'Widget', 'level': 'high', 'codes': ['out']},
        ]
    },
    'build_risk_notes': {
        'findings': [
            {'key': 'build-1', 'title': 'BO0001', 'level': 'high', 'codes': ['short']},
        ]
    },
    'anomaly_notes': {
        'findings': [
            {
                'key': 'count_gap-1',
                'title': 'Widget',
                'level': 'medium',
                'codes': ['count_gap'],
                'kind': 'count_gap',
                'difference': -20,
            },
        ]
    },
    'bom_notes': {
        'findings': [
            {'key': 'inactive-1', 'title': 'Widget', 'level': 'high', 'codes': ['inactive']},
        ]
    },
    'location_pick': {
        'part': RESISTOR,
        'candidates': [{'id': 3, 'path': 'Factory/Shelf A', 'holds_this_part': 40}],
    },
    'quote_read': {
        'supplier': {'name': 'Acme'},
        'text': 'Quote no: Q-17 from Acme\n10 x ACM-1 Blue widget @ 0.12',
    },
    'order_read': {
        'customer': {'name': 'Zeta Labs'},
        'text': 'Our PO 4411\n- 5 x Blue widget\n- 2 pcs Red widget (RW-2)',
    },
    'order_status_notes': {
        'order': {'kind': 'purchase', 'headline': 'Placed 5 days ago.'},
        'findings': [
            {
                'key': 'overdue-0',
                'title': 'The order',
                'level': 'high',
                'codes': ['overdue'],
                'statement': 'The target date 2026-06-01 passed 14 days ago.',
            },
        ],
    },
    'return_triage': {
        'order': {'description': 'Some units failed in the field'},
        'lines': [{'key': 'line-1', 'item': 'Widget', 'serial': '25', 'notes': 'Smoke came out'}],
    },
    'build_checklist_notes': {
        'build': {
            'reference': 'BO0007',
            'headline': '1 of 5 steps are done. Next: set the stock aside.',
        },
        'findings': [
            {
                'key': 'allocate',
                'title': 'Set the stock aside',
                'level': 'medium',
                'codes': ['allocate_todo'],
                'statement': '2 of 5 lines are not set aside in full. The stock is there.',
            },
        ],
    },
    'history_notes': {
        'record': {
            'kind': 'purchase order',
            'headline': '3 entries since 2026-06-01, by 1 person.',
        },
        'findings': [
            {
                'key': 'dates',
                'title': 'Dates were moved',
                'level': 'high',
                'codes': ['dates'],
                'statement': 'The target date was changed twice, last on 2026-06-10 by sam.',
            },
        ],
    },
    'digest_notes': {
        'week': {'headline': 'This week: 2 open orders are late.', 'days': 7},
        'findings': [
            {
                'key': 'late-purchase',
                'title': 'Late purchase orders',
                'level': 'high',
                'codes': ['late'],
                'area': 'purchase',
                'statement': '2 of 5 open purchase orders are past the target date.',
            },
        ],
    },
    'template_draft': {
        'kind': 'label',
        'record_type': 'part',
        'record_label': 'Part',
        'request': 'QR code with the name and the IPN',
        'size': {'width_mm': 50.0, 'height_mm': 20.0},
        'variables': [{'name': 'part', 'about': 'the part'}, {'name': 'qr_data', 'about': ''}],
    },
    'slip_read': {
        'order': {'reference': 'PO0020', 'supplier': 'Acme'},
        'text': 'Packing slip PS-9 from Acme\nYour order: PO0020\n10 x ACM-1 Blue widget (lot L7)',
    },
}


def test_there_are_facts_for_every_task():
    assert set(FACTS) == set(TASKS)


@pytest.mark.parametrize('key', sorted(TASKS))
def test_the_mock_answer_passes_the_schema_of_its_task(key):
    result = gateway.run(gateway.Request(key, FACTS[key]), gateway.Config(backend='mock'))
    assert isinstance(result.data, TASKS[key].schema)
    assert result.backend == 'mock'


@pytest.mark.parametrize('key', sorted(TASKS))
def test_empty_facts_do_not_break_a_mock(key):
    TASKS[key].schema.model_validate(mock.mocks()[key]({}))


@pytest.mark.parametrize('key', sorted(TASKS))
def test_mocks_are_deterministic(key):
    assert mock.mocks()[key](FACTS[key]) == mock.mocks()[key](FACTS[key])


# --- comparing values -----------------------------------------------------------


@pytest.mark.parametrize(
    ('left', 'right'),
    [
        ('100kohm', '100k'),
        ('100 kOhm', '100000'),
        ('10R', '10 ohms'),
        ('0.1 W', '1/10W'),
        ('100nF', '0.1uF'),
        ('1', '1%'),
        ('0603', '0603'),
        ('Stainless Steel', 'stainless-steel'),
    ],
)
def test_values_that_say_the_same_thing(left, right):
    assert catalogue._same(left, right)
    assert catalogue._same(right, left)


@pytest.mark.parametrize(
    ('left', 'right'),
    [
        ('100kohm', '100 ohms'),
        ('100mohm', '100Mohm'),
        ('5V', '5A'),
        ('0603', '0805'),
        ('1/0 W', '1 W'),
        ('Steel', 'Brass'),
    ],
)
def test_values_that_differ(left, right):
    assert not catalogue._same(left, right)


def test_another_spelling_of_a_value_is_not_a_difference():
    other = candidate(47, 'R_100K_0402_1%', parameters={'Resistance': '100k', 'Package': '0402'})
    answer = catalogue.alternatives({'part': RESISTOR, 'candidates': [other]})
    assert fits(answer) == {47: 'partial'}
    assert 'Matches on resistance' in answer['alternatives'][0]['reasoning']
