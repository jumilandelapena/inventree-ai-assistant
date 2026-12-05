"""Where an order stands, in plain facts. Pure Python, no Django.

Feature 19 explains a purchase order, a sales order or a return order in a
few sentences. What is true about the order is worked out here: how many
lines are done, what is late, what is still missing. The model only gets
these facts and puts them into a paragraph.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .forecast import HIGH, LOW, MEDIUM, days, n, rounded

PURCHASE = 'purchase'
SALES = 'sales'
RETURN = 'return'

# InvenTree's names of the order statuses, in lower case.
PENDING = 'pending'
PLACED = 'placed'
IN_PROGRESS = 'in_progress'
SHIPPED = 'shipped'
ON_HOLD = 'on_hold'
COMPLETE = 'complete'
CANCELLED = 'cancelled'
LOST = 'lost'
RETURNED = 'returned'
# Nothing more happens with an order in one of these.
CLOSED = (COMPLETE, CANCELLED, LOST, RETURNED)

_RANK = {HIGH: 0, MEDIUM: 1, LOW: 2}

# How a status is called on the page.
STATUS_LABELS = {
    PENDING: 'Draft',
    PLACED: 'Placed',
    IN_PROGRESS: 'In progress',
    SHIPPED: 'Shipped',
    ON_HOLD: 'On hold',
    COMPLETE: 'Complete',
    CANCELLED: 'Cancelled',
    LOST: 'Lost',
    RETURNED: 'Returned',
}


@dataclass(frozen=True)
class Line:
    """One line of an order."""

    line_id: int
    name: str
    part_id: int | None = None
    quantity: float = 0
    # Received (purchase order), shipped (sales order), or 1 once the item has
    # come back (return order).
    done: float = 0
    due: date | None = None
    # Sales order: set aside for a shipment that has not left yet.
    allocated: float = 0
    # Sales order: stock of the part that nothing has claimed.
    free: float = 0
    # Return order: what was decided for the item. Empty while undecided.
    outcome: str = ''

    @property
    def left(self) -> float:
        """What is still to be received or shipped."""
        return max(self.quantity - self.done, 0)


@dataclass(frozen=True)
class Order:
    """An order as the rules need it."""

    kind: str
    reference: str
    status: str
    # The supplier or the customer.
    partner: str = ''
    created: date | None = None
    issued: date | None = None
    target: date | None = None
    completed: date | None = None
    lines: tuple[Line, ...] = ()
    # Sales order: shipments that are prepared and have not left.
    pending_shipments: int = 0
    # False when the person may not view stock: a sales order line is then not
    # checked against what is free.
    stock_known: bool = True


@dataclass(frozen=True)
class Point:
    """One thing that is true about the order and worth saying."""

    code: str
    level: str
    title: str
    reason: str
    part_id: int | None = None
    line_id: int = 0
    # The numbers behind it, by name. They are sent to the model as they are.
    figures: dict[str, Any] = field(default_factory=dict)
    # How much it matters among points of the same level.
    size: float = 0

    @property
    def key(self) -> str:
        """How the model points at this."""
        return f'{self.code}-{self.line_id}'


@dataclass(frozen=True)
class State:
    """Where the order stands."""

    headline: str
    # False once nothing more happens with the order.
    open: bool
    points: list[Point]
    # Label and value pairs for the page.
    figures: list[tuple[str, str]]
    lines: int = 0
    # Lines that are received, shipped, or back and decided.
    lines_done: int = 0

    @property
    def level(self) -> str:
        """The most serious level among the points, or low when there is none."""
        return min((point.level for point in self.points), key=_RANK.__getitem__, default=LOW)


def when(day: date, today: date) -> str:
    """A day seen from today: "3 days ago", "today", "in 1 day"."""
    gap = (today - day).days
    if gap == 0:
        return 'today'
    return f'{days(gap)} ago' if gap > 0 else f'in {days(-gap)}'


def _late(day: date | None, today: date) -> int:
    """Days a date lies in the past, or 0."""
    return max((today - day).days, 0) if day else 0


# --- lines -------------------------------------------------------------------------


def _purchase_line(line: Line, order: Order, today: date) -> Point | None:
    if line.left <= 0:
        return None
    due = line.due or order.target
    late = _late(due, today) if order.status != PENDING else 0
    reason = f'{n(line.done)} of {n(line.quantity)} received.'
    if late:
        reason += f' It was due {days(late)} ago.'
    return Point(
        code='line_late' if late else 'line_open',
        level=HIGH if late else LOW,
        title=line.name,
        reason=reason,
        part_id=line.part_id,
        line_id=line.line_id,
        figures={
            'ordered': rounded(line.quantity),
            'received': rounded(line.done),
            'still_to_come': rounded(line.left),
            'days_late': late,
        },
        size=late * 1000 + line.left,
    )


def _sales_line(line: Line, order: Order, today: date) -> Point | None:
    if line.left <= 0:
        return None
    loose = max(line.left - line.allocated, 0)
    figures = {
        'ordered': rounded(line.quantity),
        'shipped': rounded(line.done),
        'still_to_ship': rounded(line.left),
        'set_aside': rounded(line.allocated),
    }
    start = f'{n(line.done)} of {n(line.quantity)} shipped.'
    if loose > 0 and not order.stock_known:
        return Point(
            code='line_unallocated',
            level=MEDIUM,
            title=line.name,
            reason=f'{start} {n(loose)} still to set aside.',
            part_id=line.part_id,
            line_id=line.line_id,
            figures=figures,
            size=loose,
        )
    missing = max(loose - max(line.free, 0), 0)
    figures['free_in_stock'] = rounded(max(line.free, 0))
    if missing > 0:
        return Point(
            code='line_short',
            level=HIGH,
            title=line.name,
            reason=(
                f'{start} {n(loose)} still to set aside, but '
                + ('none is' if line.free <= 0 else f'only {n(line.free)} are')
                + f' free in stock: short by {n(missing)}.'
            ),
            part_id=line.part_id,
            line_id=line.line_id,
            figures={**figures, 'short_by': rounded(missing)},
            size=missing,
        )
    if loose > 0:
        return Point(
            code='line_unallocated',
            level=MEDIUM,
            title=line.name,
            reason=(f'{start} {n(loose)} still to set aside. {n(line.free)} are free in stock.'),
            part_id=line.part_id,
            line_id=line.line_id,
            figures=figures,
            size=loose,
        )
    return Point(
        code='line_ready',
        level=LOW,
        title=line.name,
        reason=f'{start} {n(line.left)} set aside, waiting to be shipped.',
        part_id=line.part_id,
        line_id=line.line_id,
        figures=figures,
        size=line.left,
    )


def _return_line(line: Line, order: Order, today: date) -> Point | None:
    back = line.done >= 1
    if back and line.outcome:
        return None
    if not back and not line.outcome:
        code, level = 'item_awaited', LOW
        reason = 'Not received back yet, and no outcome is decided.'
    elif not back:
        code, level = 'item_awaited', LOW
        reason = f'Not received back yet. The outcome is set to "{line.outcome}".'
    else:
        code, level = 'outcome_open', MEDIUM
        reason = 'Received back, but what happens with it is not decided.'
    if order.status == PENDING:
        level = LOW
    return Point(
        code=code,
        level=level,
        title=line.name,
        reason=reason,
        part_id=line.part_id,
        line_id=line.line_id,
        size=1 if back else 0,
    )


_LINE_RULES = {PURCHASE: _purchase_line, SALES: _sales_line, RETURN: _return_line}


def _done(line: Line, kind: str) -> bool:
    if kind == RETURN:
        return line.done >= 1 and bool(line.outcome)
    return line.quantity > 0 and line.left <= 0


# --- the order as a whole ------------------------------------------------------------


def _draft_words(kind: str) -> str:
    return 'Draft, not placed yet' if kind == PURCHASE else 'Draft, not issued yet'


def _status_phrase(order: Order, today: date) -> str:
    if order.status == PENDING:
        return _draft_words(order.kind)
    if order.status == ON_HOLD:
        return 'On hold'
    if order.status == SHIPPED:
        return 'Shipped, not marked complete yet'
    start = 'Placed' if order.kind == PURCHASE else 'In progress'
    if order.issued is None:
        return start
    stamp = when(order.issued, today)
    return f'{start} {stamp}' if order.kind == PURCHASE else f'{start}, issued {stamp}'


def _progress(order: Order, done: int) -> str:
    total = len(order.lines)
    if not total:
        return ''
    if order.kind == PURCHASE:
        return f'{done} of {total} lines are received in full.'
    if order.kind == SALES:
        return f'{done} of {total} lines are shipped in full.'
    back = sum(1 for line in order.lines if line.done >= 1)
    decided = sum(1 for line in order.lines if line.outcome)
    return f'{back} of {total} items are back, {decided} of {total} have an outcome.'


def _closed_headline(order: Order) -> str:
    if order.status == CANCELLED:
        return 'Cancelled. Nothing more happens with it.'
    if order.status == LOST:
        return 'Marked as lost.'
    if order.status == RETURNED:
        return 'Marked as returned.'
    if order.completed is None:
        return 'Complete.'
    text = f'Complete since {order.completed.isoformat()}.'
    if order.target is not None:
        late = (order.completed - order.target).days
        text += f' That was {days(late)} after the target date.' if late > 0 else ' On time.'
    return text


def _order_points(
    order: Order, today: date, done: int, stale_days: int, soon_days: int
) -> list[Point]:
    found: list[Point] = []

    def add(code: str, level: str, reason: str, size: float = 0, **figures: Any) -> None:
        found.append(
            Point(
                code=code,
                level=level,
                title='The order',
                reason=reason,
                figures=figures,
                size=size,
            )
        )

    total = len(order.lines)
    everything = total > 0 and done == total
    if not total:
        add('empty', MEDIUM, 'The order has no lines.')
    if order.status == ON_HOLD:
        add('on_hold', MEDIUM, 'The order is on hold.')
    if order.status == PENDING and order.created is not None:
        age = _late(order.created, today)
        if age >= stale_days:
            add(
                'draft_old',
                MEDIUM,
                f'It was created {days(age)} ago and is still a draft.',
                days_as_draft=age,
            )
    if everything and order.status != PENDING:
        words = 'shipped' if order.kind == SALES else 'received'
        if order.kind == RETURN:
            words = 'back and decided'
        add('ready_to_complete', LOW, f'Every line is {words}. The order can be completed.')
        return found
    if order.target is None:
        if order.status != PENDING and total:
            add('no_date', LOW, 'No target date is set.')
        return found
    late = _late(order.target, today)
    ahead = (order.target - today).days
    if late:
        add(
            'overdue',
            HIGH,
            f'The target date {order.target.isoformat()} passed {days(late)} ago.',
            size=late,
            days_late=late,
        )
    elif ahead <= soon_days and total:
        soon = 'today' if ahead == 0 else f'in {days(ahead)}'
        add(
            'due_soon',
            MEDIUM,
            f'The target date {order.target.isoformat()} is {soon}.',
            days_left=ahead,
        )
    return found


def _figures(order: Order, today: date, done: int) -> list[tuple[str, str]]:
    target = 'not set'
    if order.target is not None:
        target = order.target.isoformat()
        if order.status not in CLOSED:
            target += f' ({when(order.target, today)})'
    figures = [('Status', STATUS_LABELS.get(order.status, order.status)), ('Target', target)]
    if order.lines:
        word = {PURCHASE: 'Received', SALES: 'Shipped', RETURN: 'Dealt with'}[order.kind]
        figures += [('Lines', str(len(order.lines))), (word, str(done))]
    if order.kind == SALES and order.pending_shipments:
        figures.append(('Shipments waiting', str(order.pending_shipments)))
    return figures


def describe(order: Order, today: date, *, stale_days: int = 7, soon_days: int = 3) -> State:
    """Where an order stands today, and every point worth saying about it.

    The points are sorted: the most serious first, the order as a whole before
    its lines, and the larger problem before the smaller one.
    """
    done = sum(1 for line in order.lines if _done(line, order.kind))
    figures = _figures(order, today, done)
    if order.status in CLOSED:
        return State(
            headline=_closed_headline(order),
            open=False,
            points=[],
            figures=figures,
            lines=len(order.lines),
            lines_done=done,
        )
    points = _order_points(order, today, done, stale_days, soon_days)
    rule = _LINE_RULES[order.kind]
    for line in order.lines:
        point = rule(line, order, today)
        if point is not None:
            points.append(point)
    if (
        order.kind == SALES
        and order.pending_shipments
        and not any(point.code in ('line_short', 'line_unallocated') for point in points)
        and any(point.code == 'line_ready' for point in points)
    ):
        count = order.pending_shipments
        words = '1 shipment is' if count == 1 else f'{count} shipments are'
        points.append(
            Point(
                code='shipment_waiting',
                level=LOW,
                title='The order',
                reason=f'{words} prepared and can leave.',
                figures={'shipments_waiting': count},
            )
        )
    points.sort(key=lambda point: (_RANK[point.level], point.line_id != 0, -point.size))
    headline = ' '.join(
        part for part in (f'{_status_phrase(order, today)}.', _progress(order, done)) if part
    )
    return State(
        headline=headline,
        open=True,
        points=points,
        figures=figures,
        lines=len(order.lines),
        lines_done=done,
    )
