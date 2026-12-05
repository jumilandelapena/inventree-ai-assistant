"""Matching the lines of a quote or an order to the catalogue."""

from inventree_ai import matching
from inventree_ai.matching import (
    AMBIGUOUS,
    KNOWN,
    LISTED,
    MATCHED,
    NEW,
    UNKNOWN,
    Item,
    Source,
    match_order_line,
    match_quote_line,
)

SOURCES = [
    Source(supplier_part=11, sku='ACM-M3', part_id=1, part_name='Screw M3', mpn='SCR-0003'),
    Source(supplier_part=12, sku='ACM-N3', part_id=2, part_name='Nut M3'),
]
ITEMS = [
    Item(part_id=1, name='Screw M3', ipn='HW-001', mpns=('SCR-0003',)),
    Item(part_id=2, name='Nut M3', ipn='HW-002'),
    Item(part_id=3, name='Washer M3', ipn='HW-003', mpns=('WSH-3A', 'W3-ALT')),
    Item(part_id=4, name='MCP2561SN'),
    Item(part_id=5, name='Bracket', ipn='BR-1'),
    Item(part_id=6, name='Bracket', ipn='BR-2'),
]


def quote(sku='', mpn='', description=''):
    return match_quote_line(sku, mpn, description, SOURCES, ITEMS)


# --- how codes and names are compared ----------------------------------------------


def test_codes_ignore_case_and_punctuation():
    assert matching.code(' acm-m3 ') == 'ACMM3'
    assert matching.code('ACM M3') == matching.code('acm.m3')
    assert matching.code(None) == ''
    assert matching.code('--') == ''


def test_names_ignore_case_and_punctuation():
    assert matching.words('  Screw,  M3 ') == 'screw m3'
    assert matching.words('Blue-Widget') == matching.words('blue widget')


# --- supplier quotes ---------------------------------------------------------------


def test_a_line_is_found_by_the_order_code_of_the_supplier():
    match = quote(sku='acm m3', description='machine screw')
    assert (match.state, match.how) == (LISTED, 'order code')
    assert (match.supplier_part, match.part_id, match.part_name) == (11, 1, 'Screw M3')


def test_a_line_is_found_by_the_manufacturer_number_of_a_supplier_part():
    match = quote(sku='OTHER-1', mpn='scr-0003')
    assert (match.state, match.how, match.supplier_part) == (
        LISTED,
        'manufacturer part number',
        11,
    )
    # A lone code may be the maker's number.
    assert quote(sku='SCR-0003').state == LISTED


def test_a_part_we_have_but_do_not_buy_there_is_known():
    by_mpn = quote(sku='ACM-W3', mpn='WSH-3A')
    assert (by_mpn.state, by_mpn.how, by_mpn.part_id) == (KNOWN, 'manufacturer part number', 3)
    assert by_mpn.supplier_part == 0
    assert quote(sku='ACM-W3', mpn='w3 alt').part_id == 3
    by_ipn = quote(sku='HW-003')
    assert (by_ipn.state, by_ipn.how) == (KNOWN, 'internal part number')
    by_name = quote(sku='ACM-W3', description='washer m3')
    assert (by_name.state, by_name.how, by_name.part_name) == (KNOWN, 'name', 'Washer M3')


def test_a_part_named_by_its_maker_number_is_found():
    match = quote(sku='NFC-CAN-2561', mpn='MCP2561SN', description='CAN transceiver')
    assert (match.state, match.how, match.part_id) == (KNOWN, 'name', 4)


def test_a_supplier_part_wins_over_the_catalogue():
    # Screw M3 is both sold by the supplier and in the catalogue.
    assert quote(sku='ACM-M3', description='Washer M3').state == LISTED


def test_nothing_alike_is_new():
    match = quote(sku='ACM-ZZ9', mpn='ZZ-9', description='Something else')
    assert match.state == NEW
    assert match.part_id == 0
    assert quote().state == NEW


def test_a_description_that_only_looks_alike_is_not_a_match():
    assert quote(sku='ACM-W4', description='Washer M3 zinc plated').state == NEW


def test_two_parts_with_the_same_name_cannot_be_told_apart():
    match = quote(sku='ACM-B1', description='Bracket')
    assert (match.state, match.how) == (AMBIGUOUS, 'name')
    assert match.rivals == ('Bracket',)
    assert match.part_id == 0


def test_two_supplier_parts_of_one_part_are_not_a_tie():
    sources = [*SOURCES, Source(supplier_part=13, sku='ACM-M3', part_id=1, part_name='Screw M3')]
    match = match_quote_line('ACM-M3', '', '', sources, ITEMS)
    assert (match.state, match.supplier_part) == (LISTED, 11)


# --- customer orders ---------------------------------------------------------------


def test_a_customer_line_is_found_by_our_part_number():
    match = match_order_line('the m3 washers', 'hw-003', ITEMS)
    assert (match.state, match.how, match.part_id) == (MATCHED, 'internal part number', 3)
    # They may write our number where the name should be.
    assert match_order_line('HW-003', '', ITEMS).part_id == 3


def test_a_customer_line_is_found_by_the_exact_name():
    match = match_order_line('nut m3', '', ITEMS)
    assert (match.state, match.how, match.part_name) == (MATCHED, 'name', 'Nut M3')


def test_a_customer_line_is_found_by_a_manufacturer_number():
    assert match_order_line('washers', 'WSH-3A', ITEMS).how == 'manufacturer part number'


def test_a_loose_name_is_unknown_and_a_shared_name_is_a_tie():
    assert match_order_line('some nuts, M3', '', ITEMS).state == UNKNOWN
    assert match_order_line('', '', ITEMS).state == UNKNOWN
    assert match_order_line('bracket', '', ITEMS).state == AMBIGUOUS


# --- is it really in the text? -------------------------------------------------------

TEXT = """Quote Q-17
ACM-M3   Screw M3   1,250   0.0042
ACM-N3   Nut M3     500     12.50
"""


def test_a_number_must_stand_in_the_text_on_its_own():
    assert matching.number_stated(1250, TEXT)
    assert matching.number_stated(0.0042, TEXT)
    assert matching.number_stated(12.5, TEXT)
    assert not matching.number_stated(125, TEXT)
    # The 3 of "M3" is part of a name, not a quantity.
    assert not matching.number_stated(3, TEXT)


def test_a_code_is_found_whatever_its_punctuation():
    assert matching.code_stated('acm m3', TEXT)
    assert not matching.code_stated('ACM-X9', TEXT)
    assert not matching.code_stated('', TEXT)


def test_doubts_name_what_the_text_does_not_say():
    assert matching.doubts(TEXT, quantity=1250, price=0.0042, codes=['ACM-M3', '']) == []
    doubts = matching.doubts(TEXT, quantity=1300, price=0.005, codes=['ACM-M9'])
    assert doubts == [
        'the quantity is not in the text as a number',
        'the price is not in the text as a number',
        '"ACM-M9" is not in the text',
    ]
    # No price was read: nothing to doubt about it.
    assert matching.doubts(TEXT, quantity=500) == []


ORDERED = [
    matching.Ordered(1, 'ACM-M3', 1, 'Screw M3', mpn='SCR-0003', ipn='HW-001', quantity=100),
    matching.Ordered(2, 'ACM-N3', 2, 'Nut M3', ipn='HW-002', quantity=50, received=50),
    matching.Ordered(3, 'ACM-W3', 3, 'Washer M3', quantity=20, received=5),
]


def test_a_slip_line_is_found_by_code_number_or_exact_name():
    by_code = matching.match_slip_line('acm m3', '', '', ORDERED)
    assert (by_code.state, by_code.how, by_code.line.line_id) == (
        matching.ON_ORDER,
        'order code',
        1,
    )
    assert matching.match_slip_line('', 'SCR-0003', '', ORDERED).how == 'manufacturer part number'
    assert matching.match_slip_line('HW-001', '', '', ORDERED).how == 'internal part number'
    by_name = matching.match_slip_line('', '', 'washer  m3', ORDERED)
    assert (by_name.how, by_name.line.open) == ('name', 15)
    assert matching.match_slip_line('ZZ-9', '', 'Screw', ORDERED).state == matching.NOT_ON_ORDER


def test_a_line_that_is_received_in_full_is_still_found():
    found = matching.match_slip_line('ACM-N3', '', '', ORDERED)
    assert found.state == matching.ON_ORDER
    assert found.line.open == 0


def test_the_open_line_is_meant_when_an_item_is_on_the_order_twice():
    twice = [
        matching.Ordered(1, 'ACM-M3', 1, 'Screw M3', quantity=10, received=10),
        matching.Ordered(2, 'ACM-M3', 1, 'Screw M3', quantity=10),
    ]
    assert matching.match_slip_line('ACM-M3', '', '', twice).line.line_id == 2
    both_open = [twice[1], matching.Ordered(3, 'ACM-M3', 1, 'Screw M3', quantity=5)]
    tie = matching.match_slip_line('ACM-M3', '', '', both_open)
    assert tie.state == AMBIGUOUS
    assert tie.rivals == ('line 2 (Screw M3)', 'line 3 (Screw M3)')
