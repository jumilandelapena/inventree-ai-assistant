"""The rules that check a bill of materials."""

import pytest

from inventree_ai.bomrules import Line, check_bom, designators, tally


def line(line_id=1, part_id=None, **values):
    values = {'name': f'Part {line_id}', 'quantity': 1, 'suppliers': 1, **values}
    return Line(line_id=line_id, part_id=part_id or line_id, **values)


def codes(lines):
    return [issue.code for issue in check_bom(lines)]


@pytest.mark.parametrize(
    ('reference', 'places'),
    [
        ('R1', 1),
        ('R1, R2, R5', 3),
        ('R1 R2;R3', 3),
        ('C1-C4', 4),
        ('C1 - C4, C9', 5),
        ('R1-4', 4),
        ('U3A, U3B', 2),
        ('', None),
        ('   ', None),
        ('left side', None),
        ('R', None),
        ('R1-C4', None),
        ('R4-R1', None),
        ('R1-R9999', None),
        ('R1, see note', None),
    ],
)
def test_reference_designators_are_counted(reference, places):
    assert designators(reference) == places


def test_a_clean_bom_has_no_findings():
    lines = [line(1, quantity=2, reference='R1, R2'), line(2, quantity=0.5, units='m')]
    assert check_bom(lines) == []


def test_an_empty_bom():
    found = check_bom([])
    assert [issue.code for issue in found] == ['empty']
    assert found[0].level == 'high'
    assert found[0].key == 'empty-0'
    assert found[0].part_id is None


def test_an_inactive_component():
    found = check_bom([line(7, active=False)])
    assert [issue.code for issue in found] == ['inactive']
    assert found[0].level == 'high'
    assert found[0].key == 'inactive-7'
    assert found[0].title == 'Part 7'


def test_a_quantity_of_zero():
    found = check_bom([line(quantity=0)])
    assert [issue.code for issue in found] == ['zero_quantity']
    assert found[0].reason == 'The quantity is 0.'


def test_a_fraction_of_a_piece():
    found = check_bom([line(quantity=2.5)])
    assert [issue.code for issue in found] == ['fraction']
    assert found[0].reason == 'The quantity is 2.5, but this component is counted in pieces.'
    # Glue by the gram and a consumable are fine.
    assert codes([line(quantity=2.5, units='g')]) == []
    assert codes([line(quantity=0.1, consumable=True)]) == []


def test_reference_and_quantity_disagree():
    found = check_bom([line(quantity=2, reference='R1, R2, R3')])
    assert [issue.code for issue in found] == ['references']
    assert found[0].level == 'medium'
    assert found[0].reason == 'The reference names 3 places, but the quantity is 2.'
    assert codes([line(quantity=3, reference='R1')]) == ['references']
    # Free text is not a list of places.
    assert codes([line(quantity=3, reference='R')]) == []
    assert codes([line(quantity=1, reference='R7')]) == []


def test_a_template_without_variants():
    assert codes([line(is_template=True)]) == ['template']
    assert codes([line(is_template=True, allow_variants=True)]) == []


def test_a_component_with_no_source():
    assert codes([line(purchaseable=False)]) == ['no_source']
    assert check_bom([line(purchaseable=False)])[0].level == 'low'
    assert codes([line(purchaseable=False, assembly=True)]) == []
    assert codes([line(suppliers=0)]) == ['no_supplier']
    assert codes([line(suppliers=0, assembly=True)]) == []
    # An inactive part is reported once, as inactive.
    assert codes([line(active=False, suppliers=0)]) == ['inactive']


def test_the_same_component_twice():
    found = check_bom([line(1, part_id=9, quantity=2), line(2, part_id=9, quantity=3)])
    assert [issue.code for issue in found] == ['duplicate']
    assert found[0].line_ids == (1, 2)
    assert found[0].reason == 'This component is on 2 lines, 5 in total.'


def test_lines_that_are_not_validated_are_one_finding():
    lines = [line(1, validated=False), line(2, validated=False), line(3)]
    found = check_bom(lines)
    assert [issue.code for issue in found] == ['unvalidated']
    assert found[0].reason == '2 of 3 lines have not been validated.'
    assert found[0].line_ids == (1, 2)


def test_the_most_serious_first_then_in_line_order():
    lines = [
        line(1, suppliers=0),
        line(2, quantity=2.5),
        line(3, active=False),
        line(4, quantity=0),
    ]
    found = check_bom(lines)
    assert [(issue.level, issue.code) for issue in found] == [
        ('high', 'inactive'),
        ('high', 'zero_quantity'),
        ('medium', 'fraction'),
        ('low', 'no_supplier'),
    ]
    assert tally(found) == {'high': 2, 'medium': 1, 'low': 1}
