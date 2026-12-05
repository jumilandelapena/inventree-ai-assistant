"""The week in operations, as a short list of points. Pure Python, no Django.

Feature 22 is a weekly digest: what is late, what is due, what waits for a
decision, and how much came and went. Everything in it is counted here, from
plain numbers that :mod:`inventree_ai.operations` reads. The model only gets
these points and says what to deal with first.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .forecast import HIGH, LOW, MEDIUM, days, n

PURCHASE = 'purchase'
SALES = 'sales'
BUILD = 'build'
RETURN = 'return'

# How an area is called (one, many), and the record type its orders link to.
AREAS = {
    PURCHASE: ('purchase order', 'purchase orders', 'purchaseorder'),
    SALES: ('sales order', 'sales orders', 'salesorder'),
    BUILD: ('build order', 'build orders', 'build'),
    RETURN: ('return order', 'return orders', 'returnorder'),
}
# Orders or parts named under one point.
MAX_ITEMS = 5


@dataclass(frozen=True)
class Late:
    """An open order whose target date has passed."""

    reference: str
    record_id: int
    # The supplier, the customer, or the part that is built.
    name: str
    target: date


@dataclass(frozen=True)
class Area:
    """One kind of order, as it stands today and as it moved in the period."""

    key: str
    open: int = 0
    created: int = 0
    completed: int = 0
    # The most overdue first. May hold only the first few of ``late_count``.
    late: tuple[Late, ...] = ()
    late_count: int = 0
    due_soon: int = 0


@dataclass(frozen=True)
class Low:
    """A part with less in stock than its minimum."""

    part_id: int
    name: str
    stock: float
    minimum: float


@dataclass(frozen=True)
class Week:
    """Everything the digest is made from. What a person may not view is left empty."""

    today: date
    days: int = 7
    areas: tuple[Area, ...] = ()
    # Returned items that are back and have no outcome, and the orders they are on.
    returns_waiting: int = 0
    return_orders: int = 0
    # Suggestions of the assistant that this person can decide.
    proposals_waiting: int = 0
    oldest_proposal: date | None = None
    low: tuple[Low, ...] = ()
    low_count: int = 0


@dataclass(frozen=True)
class Item:
    """One order or part that a point names."""

    label: str
    text: str
    model: str
    record_id: int


@dataclass(frozen=True)
class Point:
    """One thing about the week that is worth saying."""

    code: str
    level: str
    title: str
    reason: str
    # The area it is about, or '' for a point that covers no single one.
    area: str = ''
    # The numbers behind it, by name. They are sent to the model as they are.
    figures: dict[str, Any] = field(default_factory=dict)
    items: tuple[Item, ...] = ()

    @property
    def key(self) -> str:
        """How the model points at this."""
        return f'{self.code}-{self.area}' if self.area else self.code


@dataclass(frozen=True)
class Digest:
    """The week, the most pressing first."""

    headline: str
    points: list[Point]
    # Label and value pairs for the page.
    figures: list[tuple[str, str]]

    @property
    def attention(self) -> int:
        """How many points ask a person to do something."""
        return sum(1 for point in self.points if point.level != LOW)


def _count(number: int, one: str, many: str) -> str:
    return f'1 {one}' if number == 1 else f'{number} {many}'


def _late(area: Area, today: date) -> Point | None:
    if not area.late_count or not area.late:
        return None
    one, many, model = AREAS[area.key]
    worst = area.late[0]
    behind = (today - worst.target).days
    is_are = 'is' if area.late_count == 1 else 'are'
    who = f' ({worst.name})' if worst.name else ''
    return Point(
        'late',
        HIGH,
        f'Late {many}',
        f'{area.late_count} of {_count(area.open, f"open {one}", f"open {many}")} {is_are} '
        f'past the target date. The oldest is {worst.reference}{who}, {days(behind)} late.',
        area.key,
        {'late': area.late_count, 'open': area.open, 'most_days_late': behind},
        tuple(
            Item(
                label=order.reference,
                text=(
                    (f'{order.name}, ' if order.name else '')
                    + f'due {order.target.isoformat()}, {days((today - order.target).days)} late'
                ),
                model=model,
                record_id=order.record_id,
            )
            for order in area.late[:MAX_ITEMS]
        ),
    )


def _due(area: Area, period: int) -> Point | None:
    if not area.due_soon:
        return None
    one, many, _model = AREAS[area.key]
    return Point(
        'due',
        MEDIUM,
        f'{many.capitalize()} due soon',
        f'{_count(area.due_soon, f"open {one} is", f"open {many} are")} due in the next '
        f'{days(period)}.',
        area.key,
        {'due_soon': area.due_soon, 'days_ahead': period},
    )


def _flow(area: Area, period: int) -> Point | None:
    if not (area.open or area.created or area.completed):
        return None
    _one, many, _model = AREAS[area.key]
    return Point(
        'flow',
        LOW,
        many.capitalize(),
        f'{area.created} created and {area.completed} completed in the last {days(period)}. '
        f'{_count(area.open, "is", "are")} open.',
        area.key,
        {'created': area.created, 'completed': area.completed, 'open': area.open},
    )


def _returns(week: Week) -> Point | None:
    if not week.returns_waiting:
        return None
    return Point(
        'returns',
        MEDIUM,
        'Returned items without a decision',
        f'{_count(week.returns_waiting, "returned item is", "returned items are")} back and '
        f'{"waits" if week.returns_waiting == 1 else "wait"} for a decision, on '
        f'{_count(week.return_orders, "return order", "return orders")}.',
        figures={'items_waiting': week.returns_waiting, 'return_orders': week.return_orders},
    )


def _proposals(week: Week) -> Point | None:
    if not week.proposals_waiting:
        return None
    waits = _count(
        week.proposals_waiting,
        'suggestion of the assistant waits',
        'suggestions of the assistant wait',
    )
    reason = f'{waits} for your decision.'
    figures: dict[str, Any] = {'suggestions_waiting': week.proposals_waiting}
    if week.oldest_proposal:
        age = (week.today - week.oldest_proposal).days
        reason += f' The oldest is from {week.oldest_proposal.isoformat()}.'
        figures['oldest_days'] = age
    return Point('proposals', MEDIUM, 'Suggestions to decide', reason, figures=figures)


def _low(week: Week) -> Point | None:
    if not week.low_count or not week.low:
        return None
    return Point(
        'low',
        MEDIUM,
        'Below minimum stock',
        f'{_count(week.low_count, "part is", "parts are")} below the minimum stock.',
        figures={'parts_below_minimum': week.low_count},
        items=tuple(
            Item(
                label=part.name,
                text=f'{n(part.stock)} in stock, minimum {n(part.minimum)}',
                model='part',
                record_id=part.part_id,
            )
            for part in week.low[:MAX_ITEMS]
        ),
    )


def digest(week: Week) -> Digest:
    """The points of the week: what is late first, then what waits, then what moved."""
    found = [
        *(_late(area, week.today) for area in week.areas),
        _returns(week),
        _proposals(week),
        _low(week),
        *(_due(area, week.days) for area in week.areas),
        *(_flow(area, week.days) for area in week.areas),
    ]
    points = [point for point in found if point is not None]
    late = sum(area.late_count for area in week.areas)
    due = sum(area.due_soon for area in week.areas)
    waiting = week.returns_waiting + week.proposals_waiting
    pieces = []
    if late:
        pieces.append(f'{_count(late, "open order is", "open orders are")} late')
    if waiting:
        pieces.append(f'{_count(waiting, "thing waits", "things wait")} for a decision')
    if week.low_count:
        pieces.append(f'{_count(week.low_count, "part is", "parts are")} below minimum stock')
    if not pieces:
        pieces.append('nothing is late and nothing waits for a decision')
    start = week.today - timedelta(days=week.days)
    return Digest(
        headline=f'This week: {", ".join(pieces)}.',
        points=points,
        figures=[
            ('Week', f'{start.isoformat()} to {week.today.isoformat()}'),
            ('Late orders', str(late)),
            ('Due soon', str(due)),
            ('Waiting for a decision', str(waiting)),
        ],
    )
