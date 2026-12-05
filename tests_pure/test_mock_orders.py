"""The mock answers of the order tasks (features 17 to 21)."""

from pathlib import Path

import pytest

from inventree_ai.llm import fixtures, gateway, numbers
from inventree_ai.llm import mock_orders as orders
from inventree_ai.llm.mock import MOCK_NOTE
from inventree_ai.llm.mock_documents import UNKNOWN_FILE
from inventree_ai.llm.schemas import AdviceNotes, OrderRead, QuoteRead, ReturnTriage

DEMO = Path(__file__).resolve().parent.parent / 'demo'


def demo(name: str) -> str:
    return (DEMO / name).read_text(encoding='utf-8')


# --- numbers as people write them ---------------------------------------------------


@pytest.mark.parametrize(
    ('written', 'value'),
    [
        ('10', 10),
        ('0.12', 0.12),
        ('1,250', 1250),
        ('12,5', 12.5),
        ('0,125', 0.125),
        ('1,250.50', 1250.5),
        ('1.250,50', 1250.5),
        ('10 000', 10000),
    ],
)
def test_numbers_are_read_as_written(written, value):
    assert orders.number(written) == value


def test_what_is_not_a_number_is_none():
    assert orders.number('abc') is None
    assert orders.number('') is None
    assert orders.number('-5') is None


# --- lines ----------------------------------------------------------------------------


def one(text):
    lines = orders.read_lines(text)
    assert len(lines) == 1, lines
    return lines[0]


def test_a_counted_line_gives_code_words_and_price():
    line = one('10 x ABC-123 Blue widget @ 0.12')
    assert line == {
        'sku': 'ABC-123',
        'mpn': '',
        'description': 'Blue widget',
        'quantity': 10,
        'unit_price': 0.12,
    }
    assert one('- 5 pcs of red paint')['description'] == 'red paint'
    assert one('* 3 Blue widget')['quantity'] == 3
    assert one('2 x Thing at $4.50 each')['unit_price'] == 4.5


def test_a_code_in_brackets_is_the_part_number():
    line = one('- 20 pcs Test Board 2 (TB2)')
    assert (line['sku'], line['description'], line['quantity']) == ('TB2', 'Test Board 2', 20)
    # Words in brackets stay words.
    assert one('4 x Table (round)')['description'] == 'Table (round)'


def test_a_table_row_gives_its_cells():
    line = one('ACM-M3   Screw M3 zinc   1,250   0.0042   5.25')
    assert line == {
        'sku': 'ACM-M3',
        'mpn': '',
        'description': 'Screw M3 zinc',
        'quantity': 1250,
        'unit_price': 0.0042,
    }
    barred = one('3 | X-1 | Thing | 12 | 0,5 | 6,00')
    assert (barred['sku'], barred['quantity'], barred['unit_price']) == ('X-1', 12, 0.5)
    two_codes = one('ACM-1\tMPN-77\tBlue widget\t5\t1.00')
    assert (two_codes['sku'], two_codes['mpn']) == ('ACM-1', 'MPN-77')


def test_a_quantity_in_front_of_a_short_row_is_not_a_position():
    line = one('10   Blue widget   0.12')
    assert (line['quantity'], line['unit_price'], line['description']) == (10, 0.12, 'Blue widget')


def test_a_labelled_line_gives_its_numbers():
    line = one('ABC-9 - Blue widget - Qty: 10 - Price: 1,250.50')
    assert line == {
        'sku': 'ABC-9',
        'mpn': '',
        'description': 'Blue widget',
        'quantity': 10,
        'unit_price': 1250.5,
    }


@pytest.mark.parametrize(
    'text',
    [
        'Total 12.00',
        'Subtotal   114.60',
        'Shipping 12.00',
        'Date: 2026-11-28    Valid until: 2026-12-28',
        'Pos  Order code  Description  Qty  Unit price  Total',
        'Hello, please send us your best price.',
        '',
    ],
)
def test_lines_that_are_not_items_are_skipped(text):
    assert orders.read_lines(text) == []


# --- feature 17: quotes -----------------------------------------------------------------


def test_the_sample_quote_text_is_read():
    answer = orders.quote_read(
        {'supplier': {'name': 'Northfield Components'}, 'text': demo('quote-northfield.txt')}
    )
    QuoteRead.model_validate(answer)
    assert answer['is_quote'] is True
    assert answer['supplier_name'] == 'Northfield Components'
    assert answer['quote_number'] == 'NQ-48377'
    assert (answer['quote_date'], answer['valid_until']) == ('2026-11-28', '2026-12-28')
    assert answer['currency'] == 'USD'
    assert [(line['sku'], line['quantity'], line['unit_price']) for line in answer['lines']] == [
        ('NFC-R100-0402', 10000, 0.0031),
        ('NFC-C100P-0402', 4000, 0.0095),
        ('NFC-PH2-254', 300, 0.082),
        ('NFC-LED-R0603', 1000, 0.021),
    ]
    assert answer['lines'][0]['description'] == 'Resistor 100R 0402 1%'
    # A name that looks like a code is still the name, not a maker's number.
    assert answer['lines'][2]['description'] == 'PinHeader_1x02x2.54mm'
    assert answer['lines'][2]['mpn'] == ''
    assert answer['confidence'] == 'high'
    assert MOCK_NOTE in answer['reasoning']


def test_every_number_the_mock_reads_is_in_the_text():
    text = demo('quote-northfield.txt')
    known = numbers.known_numbers(text)
    for line in orders.quote_read({'text': text})['lines']:
        assert line['quantity'] in known
        assert line['unit_price'] in known


def test_the_sample_quote_pdf_is_known_by_its_hash():
    answer = orders.quote_read({'_files': [{'sha256': fixtures.QUOTE_NORTHFIELD}]})
    QuoteRead.model_validate(answer)
    assert answer['quote_number'] == 'NQ-48213'
    assert len(answer['lines']) == 5
    assert answer['lines'][3]['mpn'] == 'MCP2561SN'
    assert answer['reasoning'].endswith(MOCK_NOTE)
    # The fixture itself is not changed by answering.
    assert MOCK_NOTE not in fixtures.QUOTES[fixtures.QUOTE_NORTHFIELD]['reasoning']


def test_another_pdf_is_not_read():
    answer = orders.quote_read({'_files': [{'sha256': 'f' * 64}], 'text': '10 x A-1 Thing'})
    assert answer['is_quote'] is False
    assert answer['lines'] == []
    assert answer['reasoning'] == UNKNOWN_FILE


def test_text_without_items_is_not_a_quote():
    answer = orders.quote_read({'text': 'Thank you for your enquiry. We will come back to you.'})
    assert answer['is_quote'] is False
    assert 'No line with an item' in answer['reasoning']


def test_the_number_of_a_quote_is_not_taken_from_the_next_line():
    answer = orders.quote_read({'text': 'Quotation\n2026-11-28\n10 x A-1 Thing'})
    assert answer['quote_number'] == ''
    assert answer['quote_date'] == '2026-11-28'


def test_a_currency_sign_names_the_currency():
    assert orders.quote_read({'text': '10 x A-1 Thing @ €0.50'})['currency'] == 'EUR'
    assert orders.quote_read({'text': '10 x A-1 Thing'})['currency'] == ''


def test_the_sender_is_a_from_line_or_the_expected_name():
    named = orders.quote_read({'text': 'From: Bolt Bros <sales@bolt.example>\n10 x A-1 Thing'})
    assert named['supplier_name'] == 'Bolt Bros'
    expected = orders.quote_read(
        {'supplier': {'name': 'Acme'}, 'text': 'ACME quote\n10 x A-1 Thing'}
    )
    assert expected['supplier_name'] == 'Acme'
    assert (
        orders.quote_read({'supplier': {'name': 'Acme'}, 'text': '10 x A-1 T'})['supplier_name']
        == ''
    )


# --- feature 18: customer orders ----------------------------------------------------------


def test_the_sample_email_is_read():
    answer = orders.order_read(
        {'customer': {'name': 'Customer A'}, 'text': demo('order-email.txt')}
    )
    OrderRead.model_validate(answer)
    assert answer['is_order'] is True
    assert answer['customer_name'] == 'Dana Whitfield'
    assert answer['customer_reference'] == '4500018823'
    assert answer['wanted_by'] == '2027-01-15'
    assert [(line['item'], line['part_number'], line['quantity']) for line in answer['lines']] == [
        ('Red Chair', '', 12),
        ('Blue Round Table', '', 4),
        ('Test Board 2', 'TB2', 20),
        ('standing desk frame', '', 2),
    ]


def test_a_message_without_items_is_not_an_order():
    answer = orders.order_read({'text': 'Could you tell me when my chairs will arrive?'})
    assert answer['is_order'] is False
    assert answer['lines'] == []


def test_an_order_as_a_pdf_is_not_read_by_the_mock():
    answer = orders.order_read({'_files': [{'sha256': 'a' * 64}]})
    assert (answer['is_order'], answer['reasoning']) == (False, UNKNOWN_FILE)


# --- feature 19: where an order stands ------------------------------------------------------


def status_facts(kind, *findings):
    return {
        'today': '2026-06-15',
        'order': {
            'kind': kind,
            'headline': 'Placed 5 days ago. 1 of 3 lines are received in full.',
        },
        'findings': list(findings),
    }


OVERDUE = {
    'key': 'overdue-0',
    'title': 'The order',
    'level': 'high',
    'codes': ['overdue'],
    'statement': 'The target date 2026-06-11 passed 4 days ago.',
    'days_late': 4,
}
LATE_LINE = {
    'key': 'line_late-7',
    'title': 'Nut M3',
    'level': 'high',
    'codes': ['line_late'],
    'statement': '0 of 50 received. It was due 4 days ago.',
}


def test_the_next_step_depends_on_the_kind_of_order():
    def step(kind):
        return orders.order_status_notes(status_facts(kind, OVERDUE))['notes'][0]['note']

    assert step('purchase') == 'Ask the supplier for a new delivery date.'
    assert 'customer about the delay' in step('sales')
    assert 'still coming' in step('return')


def test_every_point_gets_a_note_and_the_summary_tells_the_main_one():
    facts = status_facts('purchase', OVERDUE, LATE_LINE)
    answer = orders.order_status_notes(facts)
    AdviceNotes.model_validate(answer)
    assert [note['key'] for note in answer['notes']] == ['overdue-0', 'line_late-7']
    assert answer['notes'][1]['note'] == 'Chase this line with the supplier.'
    assert answer['summary'] == (
        'Placed 5 days ago. 1 of 3 lines are received in full. '
        'The target date 2026-06-11 passed 4 days ago. '
        f'Ask the supplier for a new delivery date. {MOCK_NOTE}'
    )


def test_the_mock_states_no_number_that_is_not_in_the_facts():
    facts = status_facts('purchase', OVERDUE, LATE_LINE)
    answer = orders.order_status_notes(facts)
    assert numbers.backed(answer['summary'], facts)
    for note in answer['notes']:
        assert numbers.backed(note['note'], facts)


def test_every_code_of_the_rules_has_a_next_step():
    from inventree_ai import orderstate

    source = Path(orderstate.__file__).read_text(encoding='utf-8')
    for code in (*orders._STATUS, *orders._BY_KIND):
        assert f"'{code}'" in source, code
    for code in (
        'overdue',
        'due_soon',
        'on_hold',
        'draft_old',
        'empty',
        'no_date',
        'ready_to_complete',
        'line_late',
        'line_open',
        'line_short',
        'line_unallocated',
        'line_ready',
        'shipment_waiting',
        'item_awaited',
        'outcome_open',
    ):
        for kind in ('purchase', 'sales', 'return'):
            assert orders._step(code, kind), (code, kind)


def test_no_points_means_nothing_to_do():
    answer = orders.order_status_notes(status_facts('sales'))
    assert answer['notes'] == []
    assert 'Nothing about this order needs attention' in answer['summary']


# --- feature 20: return triage ----------------------------------------------------------------


def triage(*lines, description=''):
    answer = orders.return_triage({'order': {'description': description}, 'lines': list(lines)})
    ReturnTriage.model_validate(answer)
    return answer


def line(key, notes='', serial=''):
    return {'key': key, 'item': 'Widget', 'serial': serial, 'notes': notes}


def test_the_notes_decide_reason_and_outcome():
    answer = triage(
        line('line-1', 'Apparently let out the magic smoke', serial='25'),
        line('line-2', 'Wrong color'),
        line('line-3', 'Box was crushed in transit'),
        line('line-4', 'Customer ordered too many'),
        line('line-5', 'Stopped working after a week'),
    )
    assert [(v['key'], v['reason'], v['outcome']) for v in answer['lines']] == [
        ('line-1', 'defective', 'repair'),
        ('line-2', 'wrong_item', 'replace'),
        ('line-3', 'damaged', 'replace'),
        ('line-4', 'not_needed', 'refund'),
        # No serial number: there is nothing to track through a repair.
        ('line-5', 'defective', 'replace'),
    ]
    assert answer['lines'][0]['reasoning'] == 'The notes on the line say "smoke".'
    assert answer['confidence'] == 'high'


def test_a_claim_outside_the_warranty_is_rejected():
    verdict = triage(line('line-1', 'Dead, but the warranty expired in 2024'))['lines'][0]
    assert (verdict['reason'], verdict['outcome']) == ('defective', 'reject')


def test_empty_notes_fall_back_on_the_order_and_then_give_up():
    from_order = triage(line('line-1'), description='Some units failed in the field')
    assert from_order['lines'][0]['outcome'] == 'replace'
    assert from_order['lines'][0]['reasoning'] == 'The description of the order says "fail".'
    unclear = triage(line('line-1'), line('line-2', 'see email'))
    assert [v['outcome'] for v in unclear['lines']] == ['undecided', 'undecided']
    assert [v['reason'] for v in unclear['lines']] == ['unclear', 'unclear']
    assert unclear['confidence'] == 'low'
    mixed = triage(line('line-1', 'wrong size'), line('line-2'))
    assert mixed['confidence'] == 'medium'


# --- through the gateway ------------------------------------------------------------------------


def test_a_pdf_reaches_the_mock_as_a_hash():
    part = gateway.FilePart(
        gateway.FILE_PDF, 'application/pdf', b'%PDF', 'q.pdf', sha256=fixtures.QUOTE_NORTHFIELD
    )
    result = gateway.run(
        gateway.Request('quote_read', {'supplier': {'name': 'x'}}, files=(part,)),
        gateway.Config(backend='mock'),
    )
    assert isinstance(result.data, QuoteRead)
    assert result.data.quote_number == 'NQ-48213'


# --- feature 21: packing slip --------------------------------------------------------

SLIP = """Northfield Components - Packing slip PS-20931
Date: 2026-12-04
Your order: PO0020

NFC-R100-0402 | Thick film resistor 100R | 5000 | Lot 2611A
NFC-CAN-2561  | CAN transceiver | 250 | backordered
10 x ABC-123 Blue widget (batch B77)
3 pcs Table leg
Total weight 2.4 kg
"""


def test_a_packing_slip_gives_its_lines_batches_and_numbers():
    read = orders.slip_read({'text': SLIP, 'order': {'supplier': 'Northfield Components'}})
    assert read['is_delivery'] is True
    assert (read['order_reference'], read['document_number'], read['document_date']) == (
        'PO0020',
        'PS-20931',
        '2026-12-04',
    )
    assert read['supplier_name'] == 'Northfield Components'
    assert [(line['sku'], line['quantity'], line['batch']) for line in read['lines']] == [
        ('NFC-R100-0402', 5000, '2611A'),
        ('ABC-123', 10, 'B77'),
        ('', 3, ''),
    ]
    assert read['lines'][1]['description'] == 'Blue widget'
    # The line that did not ship is named, and is not among the lines.
    assert 'not shipped: 1' in read['reasoning']
    assert read['confidence'] == 'medium'


def test_text_without_items_is_not_a_delivery():
    read = orders.slip_read({'text': 'Hello, when can we expect the goods?'})
    assert read['is_delivery'] is False
    assert read['lines'] == []


def test_an_unknown_pdf_is_not_read_as_a_slip():
    read = orders.slip_read({'_files': [{'sha256': 'a' * 64, 'name': 'slip.pdf'}]})
    assert read['is_delivery'] is False
