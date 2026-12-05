"""What is left to do before a build order can be completed. Pure Python, no Django.

Feature 25 shows a build order as a checklist. InvenTree has rules for when an
output and when the whole order can be completed. They are spread over several
screens, and its "complete" button only says no. The same rules are written
down here as steps, each with its state and the numbers behind it. The model
only gets these steps and says what to do next.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .forecast import n, rounded
from .orderstate import when

# InvenTree's names of the build order statuses, in lower case.
PENDING = 'pending'
PRODUCTION = 'production'
ON_HOLD = 'on_hold'
CANCELLED = 'cancelled'
COMPLETE = 'complete'
CLOSED = (CANCELLED, COMPLETE)

STATUS_LABELS = {
    PENDING: 'Pending',
    PRODUCTION: 'In production',
    ON_HOLD: 'On hold',
    CANCELLED: 'Cancelled',
    COMPLETE: 'Complete',
}

# The state of a step.
DONE = 'done'
TODO = 'todo'  # a person can do it, now or once an earlier step is done
BLOCKED = 'blocked'  # something is in the way that the step itself does not solve

# Lines or outputs named under one step.
MAX_ITEMS = 8


@dataclass(frozen=True)
class Component:
    """One line of the build: a part that goes into it."""

    line_id: int
    name: str
    part_id: int | None = None
    # What the build still has to take: the quantity of the line minus what
    # was consumed already.
    required: float = 0
    allocated: float = 0
    # A tracked part is installed into one output, not set aside for the order.
    tracked: bool = False
    # Stock of the part that nothing has claimed. ``None`` when it is not known.
    free: float | None = None

    @property
    def missing(self) -> float:
        """What is still to be set aside."""
        return max(self.required - self.allocated, 0)


@dataclass(frozen=True)
class Output:
    """One build output: the item, or the batch of items, that is being made."""

    output_id: int
    name: str
    quantity: float = 1
    complete: bool = False
    # Required tests of the part, and how many of them this output has passed
    # or failed.
    tests: int = 0
    passed: int = 0
    failed: int = 0
    # False when a tracked part is not installed into it yet.
    fitted: bool = True


@dataclass(frozen=True)
class Build:
    """A build order as the rules need it."""

    reference: str
    status: str
    quantity: float = 0
    completed: float = 0
    target: date | None = None
    components: tuple[Component, ...] = ()
    outputs: tuple[Output, ...] = ()
    # References of the child build orders that are still open.
    open_children: tuple[str, ...] = ()
    # InvenTree's settings: must child orders be closed first, and must an
    # output pass its required tests before it can be completed?
    children_must_close: bool = False
    tests_must_pass: bool = False


@dataclass(frozen=True)
class Item:
    """One line or output that a step names."""

    label: str
    text: str
    serious: bool = False
    part_id: int | None = None
    output_id: int | None = None


@dataclass(frozen=True)
class Step:
    """One thing that has to be true before the order can be completed."""

    code: str
    state: str
    title: str
    reason: str
    # The numbers behind it, by name. They are sent to the model as they are.
    figures: dict[str, Any] = field(default_factory=dict)
    items: tuple[Item, ...] = ()
    # How many items there are in all, when not all of them are named.
    item_count: int = 0


@dataclass(frozen=True)
class Checklist:
    """A build order as a list of steps."""

    headline: str
    # False once nothing more happens with the order.
    open: bool
    steps: list[Step]
    # Label and value pairs for the page.
    figures: list[tuple[str, str]]

    @property
    def done(self) -> int:
        """How many steps are done."""
        return sum(1 for step in self.steps if step.state == DONE)

    @property
    def next(self) -> Step | None:
        """The first step that is not done."""
        return next((step for step in self.steps if step.state != DONE), None)


def _count(number: int, one: str, many: str) -> str:
    return f'1 {one}' if number == 1 else f'{number} {many}'


def _issue(build: Build) -> Step:
    if build.status == PENDING:
        return Step(
            'issue',
            TODO,
            'Issue the build order',
            'The order is still pending. Outputs can be completed once it is issued.',
        )
    if build.status == ON_HOLD:
        return Step(
            'issue',
            BLOCKED,
            'The order is on hold',
            'Nothing can be completed while the order is on hold. Issue it again when '
            'the reason is settled.',
        )
    return Step('issue', DONE, 'Issued', 'The order is in production.')


def _allocate(build: Build) -> Step | None:
    lines = [line for line in build.components if not line.tracked]
    if not lines:
        return None
    short = sorted(
        (line for line in lines if line.missing > 0), key=lambda line: (-line.missing, line.name)
    )
    figures = {'lines': len(lines), 'lines_not_set_aside': len(short)}
    if not short:
        return Step(
            'allocate',
            DONE,
            'Stock is set aside',
            f'{_count(len(lines), "line has", "lines have")} the stock set aside in full.',
            figures,
        )
    lacking = [line for line in short if line.free is not None and line.free < line.missing]
    figures['lines_without_stock'] = len(lacking)
    items = tuple(
        Item(
            label=line.name,
            text=(
                f'{n(line.missing)} still to set aside'
                + ('' if line.free is None else f', {n(max(line.free, 0))} free in stock')
            ),
            serious=line in lacking,
            part_id=line.part_id,
        )
        for line in short[:MAX_ITEMS]
    )
    start = f'{len(short)} of {_count(len(lines), "line is", "lines are")} not set aside in full'
    if lacking:
        return Step(
            'allocate',
            BLOCKED,
            'Stock is missing',
            f'{start}, and for {len(lacking)} of them there is not enough free stock.',
            figures,
            items,
            len(short),
        )
    known = all(line.free is not None for line in short)
    return Step(
        'allocate',
        TODO,
        'Set the stock aside',
        f'{start}.' + (' The stock is there.' if known else ''),
        figures,
        items,
        len(short),
    )


def _outputs(build: Build, making: list[Output]) -> Step:
    remaining = max(build.quantity - build.completed, 0)
    in_work = sum(output.quantity for output in making)
    figures = {
        'to_build': rounded(build.quantity),
        'completed': rounded(build.completed),
        'in_production': rounded(in_work),
    }
    if remaining <= 0:
        return Step(
            'outputs',
            DONE,
            'Outputs are created',
            f'{n(build.completed)} of {n(build.quantity)} are completed.',
            figures,
        )
    if in_work >= remaining:
        return Step(
            'outputs',
            DONE,
            'Outputs are created',
            f'{n(in_work)} in production cover the {n(remaining)} that are still to complete.',
            figures,
        )
    figures['outputs_to_create'] = rounded(remaining - in_work)
    return Step(
        'outputs',
        TODO,
        'Create build outputs',
        f'{n(remaining - in_work)} more {"is" if remaining - in_work == 1 else "are"} '
        f'needed: {n(build.completed)} of '
        f'{n(build.quantity)} are completed and {n(in_work)} are in production.',
        figures,
    )


def _fit(build: Build, making: list[Output]) -> Step | None:
    if not making or not any(line.tracked for line in build.components):
        return None
    bare = [output for output in making if not output.fitted]
    figures = {'outputs_in_production': len(making), 'outputs_without_tracked_parts': len(bare)}
    if not bare:
        return Step(
            'fit',
            DONE,
            'Tracked parts are installed',
            f'{_count(len(making), "output", "outputs")} in production: each has its '
            'tracked parts.',
            figures,
        )
    return Step(
        'fit',
        TODO,
        'Install the tracked parts',
        f'{len(bare)} of {_count(len(making), "output", "outputs")} in production '
        f'{"does" if len(bare) == 1 else "do"} not have all tracked parts allocated.',
        figures,
        tuple(
            Item(label=output.name, text='tracked parts missing', output_id=output.output_id)
            for output in bare[:MAX_ITEMS]
        ),
        len(bare),
    )


def _tests(build: Build, making: list[Output]) -> Step | None:
    tested = [output for output in making if output.tests > 0]
    if not tested:
        return None
    waiting = [output for output in tested if output.passed < output.tests]
    failed = [output for output in waiting if output.failed > 0]
    figures = {
        'outputs_with_required_tests': len(tested),
        'outputs_not_passed': len(waiting),
        'outputs_with_a_failed_test': len(failed),
    }
    if not waiting:
        return Step(
            'tests',
            DONE,
            'Required tests are passed',
            f'{_count(len(tested), "output", "outputs")} in production passed every required test.',
            figures,
        )
    rule = (
        ' InvenTree will not complete an output before it passed them.'
        if build.tests_must_pass
        else ' InvenTree does not insist on it here, so check before you complete them.'
    )
    items = tuple(
        Item(
            label=output.name,
            text=(
                f'{output.passed} of {output.tests} required tests passed'
                + (f', {output.failed} failed' if output.failed else '')
            ),
            serious=output.failed > 0,
            output_id=output.output_id,
        )
        for output in sorted(waiting, key=lambda output: -output.failed)[:MAX_ITEMS]
    )
    start = f'{len(waiting)} of {_count(len(tested), "output", "outputs")} in production'
    if failed:
        return Step(
            'tests',
            BLOCKED,
            'A required test failed',
            f'{start} did not pass the required tests, {len(failed)} with a failed result.{rule}',
            figures,
            items,
            len(waiting),
        )
    return Step(
        'tests',
        TODO,
        'Run the required tests',
        f'{start} still {"has" if len(waiting) == 1 else "have"} required tests without '
        f'a passed result.{rule}',
        figures,
        items,
        len(waiting),
    )


def _complete_outputs(build: Build, making: list[Output]) -> Step:
    remaining = max(build.quantity - build.completed, 0)
    in_work = sum(output.quantity for output in making)
    figures = {'outputs_in_production': len(making), 'units_in_production': rounded(in_work)}
    if not making and remaining <= 0:
        return Step(
            'complete_outputs',
            DONE,
            'Outputs are completed',
            'No output is in production.',
            figures,
        )
    if not making:
        return Step(
            'complete_outputs',
            TODO,
            'Complete the outputs',
            'No output is in production yet. This follows once outputs are created.',
            figures,
        )
    units = '' if in_work == len(making) else f' ({n(in_work)} units)'
    verb = 'is' if len(making) == 1 else 'are'
    reason = (
        f'{_count(len(making), "output", "outputs")}{units} {verb} in production and not completed.'
    )
    if build.status != PRODUCTION:
        reason += ' This can be done once the order is issued.'
    return Step('complete_outputs', TODO, 'Complete the outputs', reason, figures)


def _children(build: Build) -> Step | None:
    if not build.open_children:
        return None
    count = len(build.open_children)
    names = ', '.join(build.open_children[:MAX_ITEMS])
    if count > MAX_ITEMS:
        names += f' and {count - MAX_ITEMS} more'
    reason = (
        f'{_count(count, "child build order is", "child build orders are")} still open: {names}.'
    )
    figures = {'open_child_orders': count}
    if build.children_must_close:
        return Step(
            'children',
            BLOCKED,
            'Child build orders are open',
            f'{reason} InvenTree will not complete this order before they are closed.',
            figures,
        )
    return Step(
        'children',
        TODO,
        'Finish the child build orders',
        f'{reason} InvenTree does not insist on it here.',
        figures,
    )


def _finish(build: Build, before: list[Step], making: list[Output]) -> Step:
    """The last step. InvenTree's own conditions for "complete" decide whether it is ready."""
    remaining = max(build.quantity - build.completed, 0)
    states = {step.code: step.state for step in before}
    ready = (
        build.status == PRODUCTION
        and not making
        and remaining <= 0
        and states.get('allocate', DONE) == DONE
        and not (build.open_children and build.children_must_close)
    )
    if ready:
        return Step(
            'complete',
            TODO,
            'Complete the build order',
            'Everything InvenTree asks for is in place. The order can be completed.',
            {'steps_before_it': 0},
        )
    waits = sum(1 for step in before if step.state != DONE)
    return Step(
        'complete',
        TODO,
        'Complete the build order',
        f'This comes last. It waits for {_count(waits, "step", "steps")} above.',
        {'steps_before_it': waits},
    )


def checklist(build: Build, today: date) -> Checklist:
    """The steps that lead to a completed build order, in the order they are done."""
    status = STATUS_LABELS.get(build.status, build.status or 'Unknown')
    figures = [
        ('Status', status),
        ('Completed', f'{n(build.completed)} of {n(build.quantity)}'),
    ]
    if build.status in CLOSED:
        word = 'complete' if build.status == COMPLETE else 'cancelled'
        return Checklist(
            headline=f'This build order is {word}. Nothing is left to do.',
            open=False,
            steps=[],
            figures=figures,
        )
    making = [output for output in build.outputs if not output.complete]
    in_work = sum(output.quantity for output in making)
    if in_work:
        figures.append(('In production', n(in_work)))
    if build.target:
        figures.append(('Target', f'{build.target.isoformat()} ({when(build.target, today)})'))

    steps = [
        step
        for step in (
            _issue(build),
            _allocate(build),
            _outputs(build, making),
            _fit(build, making),
            _tests(build, making),
            _complete_outputs(build, making),
            _children(build),
        )
        if step is not None
    ]
    steps.append(_finish(build, steps, making))
    done = sum(1 for step in steps if step.state == DONE)
    first = next(step for step in steps if step.state != DONE)
    lead = 'Held up' if first.state == BLOCKED else 'Next'
    title = first.title[0].lower() + first.title[1:]
    return Checklist(
        headline=(
            f'{done} of {len(steps)} steps {"is" if done == 1 else "are"} done. {lead}: {title}.'
        ),
        open=True,
        steps=steps,
        figures=figures,
    )
