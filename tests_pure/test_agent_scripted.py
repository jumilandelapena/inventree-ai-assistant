"""The chat's answers on the mock backend, written from what the tools return."""

from inventree_ai.agent import scripted

ALL = set(scripted.CAN_DO) | {'part_details', 'look_up', 'count_records'}
READ_ONLY = ALL - {'propose_purchase_order', 'propose_part_change'}

WIDGET = {'part_id': 7, 'name': 'Widget', 'description': 'A small widget'}
WIDGET_XL = {'part_id': 8, 'name': 'Widget XL', 'description': 'A large widget'}
ACME = {'supplier_id': 3, 'supplier': 'Acme', 'sku': 'A-1'}
BOLTS = {'supplier_id': 4, 'supplier': 'Bolts Inc', 'sku': 'B-9'}


class Tools:
    """Stands in for the tools: gives canned results and notes what was called."""

    def __init__(self, **results):
        self.results = results
        self.calls = []

    def __call__(self, name, **given):
        self.calls.append((name, given))
        result = self.results[name]
        if callable(result):
            result = result(**given)
        return 'error' not in result, result

    def names(self):
        return [name for name, _given in self.calls]


def details(**more):
    return {'part_id': 7, 'name': 'Widget', 'in_stock': 8, 'free': 8, **more}


def ask(message, tools, available=ALL, understand=None):
    return scripted.answer(message, tools, set(available), understand)


# --- help ------------------------------------------------------------------------


def test_help_lists_only_what_this_person_may_do():
    tools = Tools()
    said = ask('hello', tools, {'find_parts', 'order_status'})
    assert 'find a part' in said
    assert 'where an order stands' in said
    assert 'purchase order (' not in said
    assert 'change to a part' not in said
    assert tools.calls == []


def test_help_without_any_rights_says_so():
    assert 'do not have permission' in ask('hello', Tools(), set())


# --- stock -----------------------------------------------------------------------


def test_stock_is_read_from_the_part_and_not_made_up():
    tools = Tools(
        find_parts={'parts': [WIDGET, WIDGET_XL]},
        part_details=details(
            in_stock=8,
            units='pcs',
            set_aside_for_orders=3,
            free=5,
            minimum_stock=10,
            on_order=20,
            next_delivery_due='2026-12-20',
            stock_by_location=[
                {'location': 'Shelf A', 'quantity': 6},
                {'location': 'Shelf B', 'quantity': 2},
            ],
            more_locations=4,
        ),
    )
    said = ask('How many Widget do we have?', tools)
    assert tools.calls == [
        ('find_parts', {'query': 'Widget', 'limit': 5}),
        ('part_details', {'part_id': 7}),
    ]
    assert said.startswith('Widget has 8 pcs in stock.')
    assert '3 of that is set aside for orders, so 5 is free.' in said
    assert 'The minimum stock is 10. The stock is below it.' in said
    assert '20 more are on order, due 2026-12-20.' in said
    assert '- Shelf A: 6\n- Shelf B: 2\n- and 4 more' in said
    assert said.endswith('Other parts that match: Widget XL.')


def test_stock_without_the_right_to_view_stock():
    tools = Tools(find_parts={'parts': [WIDGET]}, part_details={'part_id': 7, 'name': 'Widget'})
    said = ask('How many Widget do we have?', tools)
    assert said == 'I found Widget, but you do not have permission to view stock levels.'


def test_a_part_that_does_not_exist_is_said_plainly():
    tools = Tools(find_parts={'parts': []})
    assert ask('Where is the Zebra?', tools) == 'I could not find a part like "Zebra".'
    assert tools.names() == ['find_parts']


def test_a_failed_lookup_gives_the_reason_of_the_tool():
    tools = Tools(find_parts={'error': 'The search is switched off.'})
    assert ask('Where is the Widget?', tools) == 'The search is switched off.'


# --- suggestions -----------------------------------------------------------------


def test_an_order_becomes_a_suggestion_for_the_first_supplier():
    tools = Tools(
        find_parts={'parts': [WIDGET]},
        part_details=details(suppliers=[ACME, BOLTS]),
        propose_purchase_order={'proposal_id': 55, 'summary': 'Prepared.'},
    )
    said = ask('Order 200 of Widget', tools)
    assert tools.calls[-1] == (
        'propose_purchase_order',
        {'supplier_id': 3, 'lines': [{'part_id': 7, 'quantity': 200.0}]},
    )
    assert 'I prepared a draft purchase order for Acme: 200 x Widget.' in said
    assert 'Nothing is ordered until you approve it' in said
    assert 'This part is also sold by: Bolts Inc.' in said


def test_an_order_from_a_named_supplier():
    tools = Tools(
        find_parts={'parts': [WIDGET]},
        part_details=details(suppliers=[ACME, BOLTS]),
        propose_purchase_order={'proposal_id': 55, 'summary': 'Prepared.'},
    )
    said = ask('buy 12 Widget from bolts', tools)
    assert tools.calls[-1][1]['supplier_id'] == 4
    assert 'for Bolts Inc: 12 x Widget' in said
    assert 'also sold by' not in said


def test_an_order_from_a_supplier_that_does_not_sell_it_is_not_prepared():
    tools = Tools(find_parts={'parts': [WIDGET]}, part_details=details(suppliers=[ACME, BOLTS]))
    said = ask('buy 12 Widget from Zenith', tools)
    assert said == 'Widget is not sold by "Zenith". It is sold by: Acme, Bolts Inc.'
    assert 'propose_purchase_order' not in tools.names()


def test_an_order_for_a_part_without_a_supplier_is_not_prepared():
    tools = Tools(find_parts={'parts': [WIDGET]}, part_details=details(suppliers=[]))
    assert 'has no supplier' in ask('Order 5 of Widget', tools)
    assert 'propose_purchase_order' not in tools.names()


def test_without_the_tool_no_order_is_prepared_and_nothing_is_looked_up():
    tools = Tools()
    said = ask('Order 200 of Widget', tools, READ_ONLY)
    assert said.startswith('I cannot prepare a purchase order for you')
    assert tools.calls == []


def test_a_refused_suggestion_is_not_announced_as_prepared():
    tools = Tools(
        find_parts={'parts': [WIDGET]},
        part_details=details(suppliers=[ACME]),
        propose_purchase_order={'error': '3 suggestions were already prepared for this answer.'},
    )
    said = ask('Order 200 of Widget', tools)
    assert said == '3 suggestions were already prepared for this answer.'


def test_a_new_description_becomes_a_suggestion():
    tools = Tools(
        find_parts={'parts': [WIDGET, WIDGET_XL]},
        propose_part_change={'proposal_id': 56, 'summary': 'Prepared.'},
    )
    said = ask('Change the description of Widget to: A tiny widget.', tools)
    assert tools.calls[-1] == (
        'propose_part_change',
        {'part_id': 7, 'description': 'A tiny widget.'},
    )
    assert said.startswith('I prepared a new description for Widget.')
    assert 'not changed until you approve it' in said


def test_a_move_picks_the_category_itself_and_not_one_below_it():
    tools = Tools(
        find_parts={'parts': [WIDGET]},
        look_up={
            'categories': [
                {'id': 21, 'path': 'Furniture/Tables/Round'},
                {'id': 20, 'path': 'Furniture/Tables'},
            ]
        },
        propose_part_change={'proposal_id': 57, 'summary': 'Prepared.'},
    )
    said = ask('Move Widget to the category Furniture/Tables', tools)
    assert ('look_up', {'kind': 'category', 'search': 'Furniture/Tables'}) in tools.calls
    assert tools.calls[-1] == ('propose_part_change', {'part_id': 7, 'category_id': 20})
    assert 'a move of Widget to the category Furniture/Tables.' in said


def test_a_move_to_a_category_that_does_not_exist():
    tools = Tools(find_parts={'parts': [WIDGET]}, look_up={'categories': []})
    assert ask('Move Widget to Nowhere', tools) == 'I could not find a category like "Nowhere".'
    assert 'propose_part_change' not in tools.names()


def test_without_the_tool_no_change_is_prepared():
    tools = Tools()
    for message in ('Change the description of Widget to: New.', 'Move Widget to Tables'):
        assert ask(message, tools, READ_ONLY).startswith('I cannot prepare a change to a part')
    assert tools.calls == []


# --- orders ----------------------------------------------------------------------


def test_the_status_of_an_order_lists_its_points():
    tools = Tools(
        order_status={
            'reference': 'PO0020',
            'headline': 'Placed 10 days ago.',
            'points': [{'point': 'The order', 'what': 'It is late.'}],
            'more_points': 2,
        }
    )
    said = ask('Where does po-20 stand?', tools)
    assert tools.calls == [('order_status', {'reference': 'po-20'})]
    assert said == 'PO0020: Placed 10 days ago.\n- The order: It is late.\n- and 2 more'


def test_the_status_of_a_build_order_lists_every_step():
    steps = [
        {'state': 'done', 'step': 'Issued', 'what': 'In production.'},
        {'state': 'blocked', 'step': 'Stock is missing', 'what': '2 lines are short.'},
    ]
    tools = Tools(order_status={'reference': 'BO0026', 'headline': '1 of 2 done.', 'steps': steps})
    said = ask('Is BO0026 ready?', tools)
    assert said == (
        'BO0026: 1 of 2 done.\n'
        '- done: Issued. In production.\n'
        '- blocked: Stock is missing. 2 lines are short.'
    )


def test_an_order_that_is_not_found_gives_the_reason():
    tools = Tools(order_status={'error': 'There is no order "PO9999".'})
    assert ask('Where does PO9999 stand?', tools) == 'There is no order "PO9999".'


def test_the_history_of_an_order():
    tools = Tools(
        record_history={
            'record': 'PO0020',
            'headline': '16 entries.',
            'points': [{'point': 'Created', 'what': 'By admin.'}],
        }
    )
    said = ask('What happened to PO0020?', tools)
    assert tools.calls == [('record_history', {'reference': 'PO0020'})]
    assert said == 'PO0020: 16 entries.\n- Created: By admin.'


def test_orders_need_the_right_to_view_them():
    tools = Tools()
    for message in ('Where does PO0020 stand?', 'What happened to PO0020?', 'What is late?'):
        assert 'do not have permission to view orders' in ask(message, tools, {'find_parts'})
    assert tools.calls == []


# --- advice ----------------------------------------------------------------------


def reorder_result():
    return {
        'headline': '2 of 9 parts that are bought need ordering.',
        'parts': [
            {'part': 'Widget', 'why': 'Stock is 1.', 'suggested_quantity': 40, 'supplier': 'Acme'},
            {'part': 'Bolt', 'why': 'Stock is 0.', 'suggested_quantity': 12.5, 'supplier': ''},
        ],
        'more_parts': 3,
        'note': 'Stock you may not view was left out.',
    }


def test_what_to_order_names_quantity_and_supplier():
    tools = Tools(what_to_order=reorder_result())
    said = ask('What should we order?', tools)
    assert tools.calls == [('what_to_order', {'limit': scripted.MAX_LINES})]
    assert said.startswith('2 of 9 parts that are bought need ordering.')
    assert '- Widget: Stock is 1. Order 40 from Acme.' in said
    assert '- Bolt: Stock is 0. Order 12.5.' in said
    assert '- and 3 more' in said
    assert 'I prepare a draft purchase order' in said
    assert said.endswith('Stock you may not view was left out.')


def test_what_to_order_does_not_offer_an_order_to_a_reader():
    said = ask('What should we order?', Tools(what_to_order=reorder_result()), READ_ONLY)
    assert '- Widget: Stock is 1.' in said
    assert 'I prepare a draft purchase order' not in said


def test_the_week_leaves_out_what_does_not_matter():
    tools = Tools(
        week_summary={
            'headline': 'This week: 2 open orders are late.',
            'points': [
                {'point': 'Late purchase orders', 'what': '2 are late.', 'level': 'high'},
                {'point': 'Stock', 'what': 'Nothing is low.', 'level': 'low'},
            ],
        }
    )
    said = ask('What is late this week?', tools)
    assert said == 'This week: 2 open orders are late.\n- Late purchase orders: 2 are late.'


# --- questions that become a form ------------------------------------------------


def test_a_question_that_fits_a_form_is_listed():
    form = {'entity': 'purchase_order', 'conditions': [], 'sort': [], 'limit': 25}
    seen = []

    def understand(counting, question):
        seen.append((counting, question))
        return None if counting else form

    tools = Tools(
        list_records={
            'ran': 'Purchase orders where Overdue.',
            'total': 9,
            'columns': ['reference', 'supplier', 'status', 'target_date', 'total'],
            'rows': [
                {
                    'reference': 'PO0001',
                    'supplier': 'DigiKey',
                    'status': 'On hold',
                    'target_date': '2021-12-10',
                    'total': '12.00',
                },
                {'reference': 'PO0013', 'supplier': 'LCSC', 'status': '', 'target_date': None},
            ],
        }
    )
    said = ask('Overdue purchase orders', tools, understand=understand)
    assert seen == [(False, 'Overdue purchase orders')]
    assert tools.calls == [('list_records', form)]
    assert said == (
        '9 found. Purchase orders where Overdue.\n'
        # At most four cells of a line, and empty ones are skipped.
        '- PO0001, DigiKey, On hold, 2021-12-10\n'
        '- PO0013, LCSC\n'
        '- and 7 more'
    )


def test_a_list_with_no_match_says_what_ran():
    tools = Tools(list_records={'ran': 'Parts where Name is "x".', 'total': 0, 'rows': []})
    said = ask('parts named x', tools, understand=lambda counting, question: {'entity': 'part'})
    assert said == 'Nothing matches. Parts where Name is "x".'


def test_a_counting_question_is_tried_as_a_report_first():
    seen = []

    def understand(counting, question):
        seen.append(counting)
        return {'entity': 'part', 'group_by': 'category'}

    tools = Tools(
        count_records={
            'ran': 'Number of parts, by category.',
            'groups': 17,
            'rows': [{'group': 'Fasteners', 'value': 246}, {'group': '', 'value': 3}],
            'caution': 'Parts without a category are counted as (none).',
        }
    )
    said = ask('How many parts per category?', tools, understand=understand)
    assert seen == [True]
    assert said == (
        'Number of parts, by category.\n'
        '- Fasteners: 246\n'
        '- (none): 3\n'
        '- and 15 more\n'
        'Parts without a category are counted as (none).'
    )


def test_one_number_is_given_as_one_number():
    tools = Tools(
        count_records={'ran': 'Number of parts.', 'rows': [{'group': 'All', 'value': 438}]}
    )
    said = ask(
        'How many parts are there in total?', tools, understand=lambda *_: {'entity': 'part'}
    )
    assert said == '438. Number of parts.'


def test_a_form_that_does_not_run_falls_back_to_the_other_kind():
    """A counting question the report cannot run is still tried as a list."""
    tools = Tools(
        count_records={'error': 'This cannot be counted.'},
        list_records={
            'ran': 'Parts.',
            'total': 1,
            'columns': ['name'],
            'rows': [{'name': 'Widget'}],
        },
    )
    said = ask('number of widgets', tools, understand=lambda *_: {'entity': 'part'})
    assert tools.names() == ['count_records', 'list_records']
    assert said == '1 found. Parts.\n- Widget'


def test_a_question_nobody_understands_becomes_a_part_search_then_help():
    tools = Tools(find_parts={'parts': []})
    said = ask('tell me a joke about zebras', tools, understand=lambda *_: None)
    assert said.startswith('I did not understand that. I can:')
    assert tools.names() == ['find_parts']

    found = Tools(find_parts={'parts': [WIDGET, WIDGET_XL]})
    said = ask('widget things', found, understand=lambda *_: None)
    assert said.startswith('I am not sure what you are asking. These parts match your words:')
    assert '- Widget: A small widget' in said
    assert '- Widget XL: A large widget' in said


def test_questions_are_not_turned_into_forms_without_the_right_to_list():
    def understand(counting, question):
        raise AssertionError('must not be asked')

    tools = Tools(find_parts={'parts': []})
    said = ask('overdue purchase orders', tools, {'find_parts'}, understand)
    assert said.startswith('I did not understand that.')


# --- small pieces ----------------------------------------------------------------


def test_long_lists_are_cut_with_a_count_of_the_rest():
    rows = [f'row {index}' for index in range(9)]
    shown = scripted._lines(rows, more=2).split('\n')
    assert len(shown) == scripted.MAX_LINES + 1
    assert shown[-1] == '- and 5 more'
    assert scripted._lines(['one']) == '- one'


def test_numbers_are_written_without_needless_decimals():
    assert scripted._number(200.0) == '200'
    assert scripted._number('12.50') == '12.5'
    assert scripted._number(0.333) == '0.33'
    assert scripted._number(None) == '0'
