"""What is left before a build order can be completed: the rules behind the checklist."""

from datetime import date

from inventree_ai import buildstate
from inventree_ai.buildstate import (
    BLOCKED,
    DONE,
    TODO,
    Build,
    Component,
    Output,
    checklist,
)
from inventree_ai.llm import mock_operations, numbers

TODAY = date(2026, 6, 15)


def build(status='production', **more):
    values = {'reference': 'BO-1', 'status': status, 'quantity': 10, **more}
    return Build(**values)


def line(name='Screw', required=20, allocated=20, **more):
    return Component(
        line_id=more.pop('line_id', 1), name=name, required=required, allocated=allocated, **more
    )


def states(listed):
    return {step.code: step.state for step in listed.steps}


def step(listed, code):
    return next(step for step in listed.steps if step.code == code)


# --- the order itself ------------------------------------------------------------


def test_a_closed_order_has_no_steps():
    done = checklist(build('complete', completed=10), TODAY)
    assert (done.open, done.steps) == (False, [])
    assert done.headline == 'This build order is complete. Nothing is left to do.'
    assert checklist(build('cancelled'), TODAY).headline.startswith(
        'This build order is cancelled.'
    )


def test_a_pending_order_starts_with_issuing_it():
    listed = checklist(build('pending'), TODAY)
    assert states(listed) == {
        'issue': TODO,
        'outputs': TODO,
        'complete_outputs': TODO,
        'complete': TODO,
    }
    assert listed.headline == '0 of 4 steps are done. Next: issue the build order.'
    assert listed.next.code == 'issue'


def test_an_order_on_hold_is_held_up():
    listed = checklist(build('on_hold'), TODAY)
    assert step(listed, 'issue').state == BLOCKED
    assert listed.headline == '0 of 4 steps are done. Held up: the order is on hold.'


def test_the_figures_name_status_progress_and_target():
    listed = checklist(
        build(completed=4, target=date(2026, 6, 11), outputs=(Output(1, 'Serial 7', 3),)), TODAY
    )
    assert listed.figures == [
        ('Status', 'In production'),
        ('Completed', '4 of 10'),
        ('In production', '3'),
        ('Target', '2026-06-11 (4 days ago)'),
    ]


# --- setting stock aside ---------------------------------------------------------


def test_lines_that_are_set_aside_are_done():
    listed = checklist(build(components=(line(), line('Nut', line_id=2))), TODAY)
    found = step(listed, 'allocate')
    assert (found.state, found.title) == (DONE, 'Stock is set aside')
    assert found.reason == '2 lines have the stock set aside in full.'


def test_stock_that_is_there_only_has_to_be_set_aside():
    listed = checklist(
        build(components=(line(allocated=5, free=40, part_id=3), line('Nut', line_id=2))), TODAY
    )
    found = step(listed, 'allocate')
    assert (found.state, found.title) == (TODO, 'Set the stock aside')
    assert found.reason == '1 of 2 lines are not set aside in full. The stock is there.'
    (item,) = found.items
    assert (item.label, item.text, item.serious, item.part_id) == (
        'Screw',
        '15 still to set aside, 40 free in stock',
        False,
        3,
    )
    assert found.figures == {'lines': 2, 'lines_not_set_aside': 1, 'lines_without_stock': 0}


def test_missing_stock_blocks_the_step():
    listed = checklist(
        build(components=(line(allocated=5, free=4), line('Nut', 8, 0, line_id=2, free=100))),
        TODAY,
    )
    found = step(listed, 'allocate')
    assert (found.state, found.title) == (BLOCKED, 'Stock is missing')
    assert found.reason == (
        '2 of 2 lines are not set aside in full, and for 1 of them there is not enough free stock.'
    )
    assert [(item.label, item.serious) for item in found.items] == [
        ('Screw', True),
        ('Nut', False),
    ]


def test_without_stock_levels_nothing_is_called_missing():
    listed = checklist(build(components=(line(allocated=5, free=None),)), TODAY)
    found = step(listed, 'allocate')
    assert found.state == TODO
    assert found.reason == '1 of 1 line is not set aside in full.'
    assert found.items[0].text == '15 still to set aside'


def test_tracked_lines_are_not_counted_for_the_order():
    listed = checklist(build(components=(line('Board', 10, 0, tracked=True),)), TODAY)
    assert 'allocate' not in states(listed)


def test_only_the_first_lines_are_named():
    lines = tuple(line(f'Part {index}', 5, 0, line_id=index, free=9) for index in range(12))
    found = step(checklist(build(components=lines), TODAY), 'allocate')
    assert (len(found.items), found.item_count) == (buildstate.MAX_ITEMS, 12)


# --- outputs ---------------------------------------------------------------------


def test_outputs_are_needed_for_what_is_still_to_build():
    none = step(checklist(build(completed=4), TODAY), 'outputs')
    assert none.state == TODO
    assert none.reason == '6 more are needed: 4 of 10 are completed and 0 are in production.'
    some = checklist(build(completed=4, outputs=(Output(1, 'Batch A', 6),)), TODAY)
    assert step(some, 'outputs').state == DONE
    assert step(some, 'outputs').reason == '6 in production cover the 6 that are still to complete.'
    assert step(checklist(build(completed=10), TODAY), 'outputs').reason == (
        '10 of 10 are completed.'
    )


def test_outputs_in_production_have_to_be_completed():
    listed = checklist(build(outputs=(Output(1, 'Batch A', 6), Output(2, 'Batch B', 4))), TODAY)
    found = step(listed, 'complete_outputs')
    assert found.state == TODO
    assert found.reason == '2 outputs (10 units) are in production and not completed.'
    pending = checklist(build('pending', outputs=(Output(1, 'Serial 1'),)), TODAY)
    assert step(pending, 'complete_outputs').reason == (
        '1 output is in production and not completed. This can be done once the order is issued.'
    )


def test_tracked_parts_are_checked_per_output():
    board = line('Board', 10, 0, tracked=True)
    outputs = (Output(1, 'Serial 1', fitted=False), Output(2, 'Serial 2'))
    found = step(checklist(build(components=(board,), outputs=outputs), TODAY), 'fit')
    assert (found.state, found.title) == (TODO, 'Install the tracked parts')
    assert found.reason == (
        '1 of 2 outputs in production does not have all tracked parts allocated.'
    )
    assert [(item.label, item.output_id) for item in found.items] == [('Serial 1', 1)]
    fitted = checklist(build(components=(board,), outputs=(Output(2, 'Serial 2'),)), TODAY)
    assert step(fitted, 'fit').state == DONE
    # No output in production: nothing to install into yet.
    assert 'fit' not in states(checklist(build(components=(board,)), TODAY))


# --- tests -----------------------------------------------------------------------


def test_required_tests_without_a_result_are_to_do():
    outputs = (Output(1, 'Serial 1', tests=3, passed=1), Output(2, 'Serial 2', tests=3, passed=3))
    found = step(checklist(build(outputs=outputs, tests_must_pass=True), TODAY), 'tests')
    assert (found.state, found.title) == (TODO, 'Run the required tests')
    assert found.reason == (
        '1 of 2 outputs in production still has required tests without a passed result. '
        'InvenTree will not complete an output before it passed them.'
    )
    assert found.items[0].text == '1 of 3 required tests passed'


def test_a_failed_test_blocks_and_says_whether_inventree_insists():
    outputs = (Output(1, 'Serial 1', tests=2, passed=1, failed=1),)
    found = step(checklist(build(outputs=outputs), TODAY), 'tests')
    assert (found.state, found.title) == (BLOCKED, 'A required test failed')
    assert 'InvenTree does not insist on it here' in found.reason
    assert (found.items[0].text, found.items[0].serious) == (
        '1 of 2 required tests passed, 1 failed',
        True,
    )


def test_passed_tests_are_done_and_no_tests_means_no_step():
    passed = checklist(build(outputs=(Output(1, 'Serial 1', tests=2, passed=2),)), TODAY)
    assert step(passed, 'tests').state == DONE
    assert 'tests' not in states(checklist(build(outputs=(Output(1, 'Serial 1'),)), TODAY))


# --- child orders and the end ----------------------------------------------------


def test_open_child_orders_block_only_when_inventree_insists():
    loose = step(checklist(build(open_children=('BO-2', 'BO-3')), TODAY), 'children')
    assert loose.state == TODO
    assert loose.reason == (
        '2 child build orders are still open: BO-2, BO-3. InvenTree does not insist on it here.'
    )
    strict = checklist(build(open_children=('BO-2',), children_must_close=True), TODAY)
    assert step(strict, 'children').state == BLOCKED
    assert 'children' not in states(checklist(build(), TODAY))


def test_the_order_is_ready_when_inventrees_own_conditions_hold():
    ready = checklist(build(completed=10, components=(line(),)), TODAY)
    last = step(ready, 'complete')
    assert last.reason == 'Everything InvenTree asks for is in place. The order can be completed.'
    assert ready.headline == '4 of 5 steps are done. Next: complete the build order.'
    assert last.figures == {'steps_before_it': 0}
    # Child orders that need not be closed do not hold it back.
    assert step(
        checklist(build(completed=10, open_children=('BO-2',)), TODAY), 'complete'
    ).figures == {'steps_before_it': 0}


def test_the_last_step_waits_for_the_ones_before_it():
    waiting = checklist(
        build(completed=4, components=(line(allocated=0, free=50),), outputs=(Output(1, 'A', 6),)),
        TODAY,
    )
    last = step(waiting, 'complete')
    assert last.reason == 'This comes last. It waits for 2 steps above.'
    strict = checklist(
        build(completed=10, open_children=('BO-2',), children_must_close=True), TODAY
    )
    assert step(strict, 'complete').figures == {'steps_before_it': 1}
    assert checklist(build('pending', completed=10), TODAY).next.code == 'issue'


# --- the mock's words ------------------------------------------------------------


def as_facts(listed):
    todo = [step for step in listed.steps if step.state != DONE]
    return {
        'build': {'headline': listed.headline},
        'findings': [
            {
                'key': step.code,
                'title': step.title,
                'codes': [f'{step.code}_{step.state}'],
                'statement': step.reason,
                **step.figures,
            }
            for step in todo
        ],
    }


def test_the_mock_names_a_next_step_for_every_open_step():
    listed = checklist(
        build(
            'on_hold',
            completed=2,
            components=(line(allocated=0, free=1), line('Board', 8, 0, line_id=2, tracked=True)),
            outputs=(Output(1, 'Serial 1', tests=2, failed=1, fitted=False),),
            open_children=('BO-2',),
            children_must_close=True,
        ),
        TODAY,
    )
    facts = as_facts(listed)
    answer = mock_operations.build_checklist_notes(facts)
    assert {note['key'] for note in answer['notes']} == {step['key'] for step in facts['findings']}
    assert answer['summary'].startswith(listed.headline)
    assert numbers.backed(answer['summary'], facts)


def test_the_mock_says_complete_only_when_the_order_is_ready():
    ready = as_facts(checklist(build(completed=10), TODAY))
    assert 'Complete the order now.' in mock_operations.build_checklist_notes(ready)['summary']
    waiting = as_facts(checklist(build(completed=4), TODAY))
    assert (
        'Complete the order now.' not in mock_operations.build_checklist_notes(waiting)['summary']
    )
    assert mock_operations.build_checklist_notes({})['notes'] == []
