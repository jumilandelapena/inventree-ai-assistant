"""The rules that read a chat message on the mock backend."""

import pytest

from inventree_ai.agent import planner
from inventree_ai.agent.planner import (
    DESCRIBE,
    HELP,
    HISTORY,
    MOVE,
    ORDER,
    QUESTION,
    REORDER,
    STATUS,
    STOCK,
    WEEK,
    plan,
)


@pytest.mark.parametrize(
    ('message', 'intent'),
    [
        ('', HELP),
        ('   ', HELP),
        ('hello', HELP),
        ('Hi there', HELP),
        ('What can you do?', HELP),
        ('thanks', HELP),
        ('ok', HELP),
        ('How many M3x25 SHS-ALL do we have?', STOCK),
        ('Where is the Red Chair?', STOCK),
        ('Is there any R_100K_0603_1% in stock?', STOCK),
        ('Where does PO0020 stand?', STATUS),
        ('status of po-20', STATUS),
        ('Is BO0026 ready to complete?', STATUS),
        ('RMA-0002', STATUS),
        ('What happened to PO0020?', HISTORY),
        ('who changed SO0004', HISTORY),
        ('history of BO0026', HISTORY),
        ('What should we order?', REORDER),
        ('Which parts are running low?', REORDER),
        ('what needs reordering', REORDER),
        ('What is late this week?', WEEK),
        ('anything overdue?', WEEK),
        ('give me the digest', WEEK),
        ('Order 200 of M3x25 SHS-ALL', ORDER),
        ('please buy 50 pcs Red Chair from Acme', ORDER),
        ('Change the description of Red Chair to: A red chair.', DESCRIBE),
        ('Move Red Chair to the category Furniture/Tables', MOVE),
        ('How many parts per category?', QUESTION),
        ('Overdue purchase orders', QUESTION),
        ('capacitors with less than 5000 in stock', QUESTION),
        ('parts without stock', QUESTION),
        ('stock value by location', QUESTION),
        ('tell me a joke about zebras', QUESTION),
    ],
)
def test_the_first_rule_that_fits_decides(message, intent):
    assert plan(message).intent == intent


def test_a_stock_question_keeps_only_the_words_that_name_the_part():
    assert plan('How many M3x25 SHS-ALL do we have?').subject == 'M3x25 SHS-ALL'
    assert plan('Where is the Red Chair?').subject == 'Red Chair'
    assert plan('Is there any R_100K_0603_1% in stock?').subject == 'R_100K_0603_1%'
    assert plan('do we still have "Widget Board" left?').subject == 'Widget Board'


def test_an_order_needs_a_quantity_and_reads_the_supplier():
    asked = plan('Order 200 of M3x25 SHS-ALL')
    assert (asked.subject, asked.quantity, asked.partner) == ('M3x25 SHS-ALL', 200, '')

    named = plan('please buy 50 pcs Red Chair from Acme Corp.')
    assert (named.subject, named.quantity, named.partner) == ('Red Chair', 50, 'Acme Corp')

    assert plan('order 2,5 of the Blue Paint').quantity == 2.5
    # No quantity, or none above zero: nothing is ordered on a guess.
    assert plan('order some screws').intent != ORDER
    assert plan('order 0 of M3x25 SHS-ALL').intent != ORDER


def test_an_order_number_is_read_as_it_was_typed():
    assert plan('Where does PO0020 stand?').reference == 'PO0020'
    assert plan('status of po-20').reference == 'po-20'
    assert plan('what happened to rma 2 last week').reference == 'rma 2'
    # A word that only starts like one is not an order number.
    assert plan('where is the pot').reference == ''


def test_a_new_description_keeps_its_own_punctuation():
    asked = plan('Change the description of Red Chair to: A red chair with four legs.')
    assert asked.subject == 'Red Chair'
    assert asked.value == 'A red chair with four legs.'

    quoted = plan('Set the description for "Red Chair" to "Seats one. Painted red."')
    assert quoted.subject == 'Red Chair'
    assert quoted.value == 'Seats one. Painted red.'


def test_a_description_wins_over_the_words_inside_it():
    """The new text may hold "order 5" or an order number: it stays a description."""
    asked = plan('Change the description of Red Chair to: Order 5 at a time, see PO0020.')
    assert asked.intent == DESCRIBE
    assert asked.value == 'Order 5 at a time, see PO0020.'


def test_a_move_names_the_part_and_the_category():
    asked = plan('Move Red Chair to the category Furniture/Tables')
    assert (asked.subject, asked.value) == ('Red Chair', 'Furniture/Tables')
    assert plan('put M3x25 SHS-ALL under Mechanical/Fasteners.').value == 'Mechanical/Fasteners'


def test_counting_is_told_apart_from_listing():
    assert plan('How many parts per category?').counting is True
    assert plan('number of purchase orders by supplier').counting is True
    assert plan('Overdue purchase orders').counting is False
    assert plan('capacitors with less than 5000 in stock').counting is False


def test_a_comparison_is_a_question_about_many_records_not_about_one_part():
    for message in (
        'capacitors with less than 5000 in stock',
        'parts with more than 100 in stock',
        'which parts are out of stock',
        'how many parts by category are in stock',
    ):
        assert plan(message).intent != STOCK, message


def test_clean_drops_quotes_and_closing_punctuation():
    assert planner.clean('  "Red   Chair"?! ') == 'Red Chair'
    assert planner.clean(None) == ''
    assert planner.subject_of('how many of the Red Chair are left') == 'Red Chair'
