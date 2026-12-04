"""The arithmetic behind the advice features. Pure Python, no Django.

Every number an advice feature shows is worked out here, from counts the
database gives. The model never does this arithmetic. It gets the finished
numbers and only puts into words what they mean.

Three questions are answered:

- :func:`plan_reorder`: does a part need to be ordered, and how much?
- :func:`assess_builds`: which build orders cannot be finished, and why?
- :func:`find_anomalies`: which stock counts and removals do not fit the
  history of their part?
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median
from typing import Any

HIGH = 'high'
MEDIUM = 'medium'
LOW = 'low'
LEVELS = (HIGH, MEDIUM, LOW)
_RANK = {HIGH: 0, MEDIUM: 1, LOW: 2}


def n(value: Any) -> str:
    """A number as it is shown and as it is told to the model: 12, 3.5, 0.25."""
    if value is None:
        return ''
    number = float(value)
    if number == int(number):
        return str(int(number))
    digits = 1 if abs(number) >= 10 else 2
    text = f'{number:.{digits}f}'.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


def rounded(value: float | None) -> float | int | None:
    """The same rounding as :func:`n`, kept as a number."""
    if value is None:
        return None
    text = n(value)
    return int(text) if text.lstrip('-').isdigit() else float(text)


def days(count: Any) -> str:
    """Write a number of days: "1 day", "14 days"."""
    text = n(count)
    return f'{text} day' if text == '1' else f'{text} days'


# --- Reorder -----------------------------------------------------------------


@dataclass(frozen=True)
class Policy:
    """How careful the reorder advice is. Set in the plugin settings."""

    # Use is counted over this many days.
    window_days: int = 90
    # Delivery time when past orders say nothing.
    lead_days: int = 14
    # Stock kept as a reserve, in days of use.
    safety_days: int = 7
    # How long an order should last once it has arrived.
    cover_days: int = 30


@dataclass(frozen=True)
class Supply:
    """What is known about one part."""

    part_id: int
    name: str
    on_hand: float
    # What open build orders and sales orders still need.
    needed: float = 0
    # Ordered from suppliers and not yet received.
    on_order: float = 0
    minimum: float = 0
    # Taken out of stock within the window: built in, shipped, removed.
    used: float = 0
    # Days a delivery took in past orders. ``None``: not known.
    lead_days: int | None = None
    # Units in one pack of the supplier, and how many packs go in one order step.
    pack: float = 1
    multiple: int = 1


@dataclass(frozen=True)
class Reorder:
    """The advice for one part."""

    part_id: int
    name: str
    level: str
    codes: tuple[str, ...]
    on_hand: float
    needed: float
    on_order: float
    minimum: float
    used: float
    # Use per day.
    rate: float
    # Stock that no open order has a claim on.
    free: float
    # Days until the free stock is used up. ``None`` when nothing is used.
    lasts: float | None
    lead_days: int
    # False when the delivery time is the default and not from past orders.
    lead_known: bool
    reorder_point: float
    # Suggested order, in units of the part, and in packs of the supplier.
    quantity: float
    packs: int
    pack: float
    reason: str

    @property
    def key(self) -> str:
        """How the model points at this line."""
        return f'part-{self.part_id}'


def _packs(amount: float, pack: float, multiple: int) -> int:
    pack = pack if pack > 0 else 1
    multiple = multiple if multiple > 0 else 1
    packs = max(math.ceil(amount / pack - 1e-9), 1)
    return math.ceil(packs / multiple) * multiple


def _reorder_reason(codes: tuple[str, ...], s: Supply, rate: float, free: float, lead: int) -> str:
    """One or two sentences that state the numbers behind the advice."""
    if 'short' in codes:
        have = f'{n(s.on_hand)} in stock'
        if s.on_order:
            have += f' and {n(s.on_order)} on order'
        return f'Open orders need {n(s.needed)}. There is {have}.'
    if 'out' in codes:
        tail = f' {n(s.on_order)} is on order.' if s.on_order else ' Nothing is on order.'
        return 'Out of stock.' + tail
    if 'runs_out' in codes:
        lasts = max(free, 0) / rate
        return (
            f'At {n(rate)} a day the free stock of {n(max(free, 0))} lasts {days(lasts)}. '
            f'A delivery takes about {days(lead)}.'
        )
    if 'below_minimum' in codes:
        return f'{n(s.on_hand)} in stock. The minimum is {n(s.minimum)}.'
    return (
        f'Free stock and open purchase orders add up to {n(free + s.on_order)}. '
        f'That is less than {days(lead)} of use plus the reserve.'
    )


def plan_reorder(supply: Supply, policy: Policy) -> Reorder | None:
    """The reorder advice for one part, or ``None`` when it has enough.

    A part needs ordering when its free stock plus what is already on order
    falls below the reorder point: the use during one delivery time plus a
    reserve. The reserve is the part's minimum stock, or some days of use,
    whichever is more.
    """
    window = max(policy.window_days, 1)
    rate = max(supply.used, 0) / window
    lead = supply.lead_days if supply.lead_days else policy.lead_days
    free = supply.on_hand - supply.needed
    position = free + supply.on_order
    reserve = max(supply.minimum, rate * policy.safety_days)
    point = rate * lead + reserve

    if position >= point:
        return None
    if rate <= 0 and supply.needed <= 0 and supply.minimum <= 0:
        return None

    lasts = max(free, 0) / rate if rate > 0 else None
    codes: list[str] = []
    if supply.needed > supply.on_hand + supply.on_order:
        codes.append('short')
    if supply.on_hand <= 0:
        codes.append('out')
    if lasts is not None and lasts < lead and position < rate * lead:
        codes.append('runs_out')
    if supply.minimum > 0 and supply.on_hand < supply.minimum:
        codes.append('below_minimum')
    if not codes:
        codes.append('below_point')
    urgent = {'short', 'out', 'runs_out'}
    level = HIGH if urgent.intersection(codes) else MEDIUM

    target = rate * (lead + policy.cover_days) + reserve
    packs = _packs(target - position, supply.pack, supply.multiple)
    pack = supply.pack if supply.pack > 0 else 1
    return Reorder(
        part_id=supply.part_id,
        name=supply.name,
        level=level,
        codes=tuple(codes),
        on_hand=supply.on_hand,
        needed=supply.needed,
        on_order=supply.on_order,
        minimum=supply.minimum,
        used=supply.used,
        rate=rate,
        free=free,
        lasts=lasts,
        lead_days=lead,
        lead_known=bool(supply.lead_days),
        reorder_point=point,
        quantity=packs * pack,
        packs=packs,
        pack=pack,
        reason=_reorder_reason(tuple(codes), supply, rate, free, lead),
    )


def reorder_order(item: Reorder) -> tuple[Any, ...]:
    """Sort key: open orders that cannot be filled first, then what runs out soonest."""
    lasts = item.lasts if item.lasts is not None else math.inf
    return (
        _RANK[item.level],
        'short' not in item.codes,
        lasts,
        item.free - item.reorder_point,
        item.name.lower(),
    )


def typical_lead(spans: Iterable[int], least: int = 2) -> int | None:
    """The usual delivery time in days from past orders, or ``None`` with too few.

    The median is used, so that one order that sat open for a year does not
    decide it.
    """
    known = [span for span in spans if span is not None and span >= 0]
    if len(known) < least:
        return None
    return max(round(median(known)), 1)


# --- Build orders ------------------------------------------------------------


@dataclass(frozen=True)
class Need:
    """One line of a build order: a part it still has to take from stock."""

    part_id: int
    name: str
    # Still to be built in: the line's quantity minus what was consumed.
    required: float
    # Already set aside for this build.
    allocated: float = 0


@dataclass(frozen=True)
class BuildJob:
    """An open build order."""

    build_id: int
    reference: str
    title: str
    target: date | None = None
    priority: int = 0
    needs: tuple[Need, ...] = ()


@dataclass(frozen=True)
class Incoming:
    """What is on order for a part, and when the first of it is due."""

    quantity: float
    due: date | None = None


@dataclass(frozen=True)
class LineRisk:
    """What one line of a build is missing."""

    part_id: int
    name: str
    # Not yet set aside.
    missing: float
    # Of that, what free stock can cover.
    from_stock: float
    # What stock cannot cover.
    short: float
    # Of the shortfall, what open purchase orders will bring.
    on_order: float
    due: date | None
    state: str  # 'short' | 'waiting' | 'unallocated'


@dataclass(frozen=True)
class BuildRisk:
    """The risk of one build order."""

    build_id: int
    reference: str
    title: str
    level: str
    codes: tuple[str, ...]
    target: date | None
    days_late: int
    lines: int
    # Lines that hold the build up, the worst first.
    held: tuple[LineRisk, ...]
    reason: str

    @property
    def key(self) -> str:
        """How the model points at this build."""
        return f'build-{self.build_id}'

    def count(self, state: str) -> int:
        """How many lines are in one state."""
        return sum(1 for line in self.held if line.state == state)


def _build_first(job: BuildJob) -> tuple[Any, ...]:
    """Who gets scarce stock first: the earliest target date, then priority."""
    return (job.target is None, job.target or date.max, -job.priority, job.build_id)


def _names(lines: list[LineRisk], limit: int = 3) -> str:
    shown = [line.name for line in lines[:limit]]
    more = len(lines) - len(shown)
    text = ', '.join(shown)
    return f'{text} and {more} more' if more > 0 else text


def _build_reason(codes: tuple[str, ...], held: list[LineRisk], late: int, total: int) -> str:
    parts: list[str] = []
    short = [line for line in held if line.state == 'short']
    waiting = [line for line in held if line.state == 'waiting']
    loose = [line for line in held if line.state == 'unallocated']
    if short:
        worst = short[0]
        parts.append(
            f'{len(short)} of {total} lines cannot be covered: {_names(short)}. '
            f'{worst.name} is short by {n(worst.short - worst.on_order)}.'
        )
    if waiting:
        text = f'{len(waiting)} of {total} lines wait for a delivery: {_names(waiting)}.'
        if 'late_delivery' in codes:
            text += ' A delivery is due after the target date.'
        elif 'no_date' in codes:
            text += ' A purchase order has no date.'
        parts.append(text)
    if loose and not short and not waiting:
        parts.append(
            f'Stock is there for all lines, but {len(loose)} of {total} are not set aside.'
        )
    if late > 0:
        parts.append(f'The target date passed {days(late)} ago.')
    return ' '.join(parts)


def assess_builds(
    jobs: Iterable[BuildJob],
    free: Mapping[int, float],
    incoming: Mapping[int, Incoming],
    today: date,
) -> list[BuildRisk]:
    """Which open build orders are held up, the worst first.

    Stock that is free is handed out in the order the builds are due, so two
    builds never count on the same items. What stock cannot cover is checked
    against open purchase orders in the same way.
    """
    stock = defaultdict(float, {part: max(amount, 0) for part, amount in free.items()})
    ordered = defaultdict(float, {part: max(item.quantity, 0) for part, item in incoming.items()})
    found: list[BuildRisk] = []

    for job in sorted(jobs, key=_build_first):
        held: list[LineRisk] = []
        codes: list[str] = []
        for need in job.needs:
            missing = max(need.required - need.allocated, 0)
            if missing <= 0:
                continue
            take = min(missing, stock[need.part_id])
            stock[need.part_id] -= take
            short = missing - take
            arriving = min(short, ordered[need.part_id])
            ordered[need.part_id] -= arriving
            due = incoming[need.part_id].due if need.part_id in incoming else None
            if short <= 0:
                state = 'unallocated'
            elif arriving >= short:
                state = 'waiting'
                if due is None:
                    codes.append('no_date')
                elif job.target and due > job.target:
                    codes.append('late_delivery')
            else:
                state = 'short'
            held.append(
                LineRisk(
                    part_id=need.part_id,
                    name=need.name,
                    missing=missing,
                    from_stock=take,
                    short=short,
                    on_order=arriving,
                    due=due if short > 0 else None,
                    state=state,
                )
            )

        late = (today - job.target).days if job.target and job.target < today else 0
        states = {line.state for line in held}
        if 'short' in states:
            codes.insert(0, 'short')
        if 'waiting' in states:
            codes.append('waiting')
        if late > 0:
            codes.append('overdue')
        if states == {'unallocated'}:
            codes.append('unallocated')
        if not codes:
            continue
        codes = list(dict.fromkeys(codes))

        if 'short' in codes:
            level = HIGH
        elif late > 0 or 'waiting' in codes:
            level = MEDIUM
        else:
            level = LOW
        order = {'short': 0, 'waiting': 1, 'unallocated': 2}
        held.sort(key=lambda line: (order[line.state], -(line.short - line.on_order), line.name))
        found.append(
            BuildRisk(
                build_id=job.build_id,
                reference=job.reference,
                title=job.title,
                level=level,
                codes=tuple(codes),
                target=job.target,
                days_late=late,
                lines=len(job.needs),
                held=tuple(held),
                reason=_build_reason(tuple(codes), held, late, len(job.needs)),
            )
        )

    found.sort(key=lambda risk: (_RANK[risk.level], -risk.count('short'), -risk.days_late))
    return found


# --- Stock anomalies ---------------------------------------------------------


@dataclass(frozen=True)
class Rules:
    """When a count or a removal is worth a second look."""

    # How far back to look.
    window_days: int = 180
    # A count is off when it differs from the books by this share ...
    gap_share: float = 0.10
    # ... and by at least this many units.
    gap_units: float = 1
    # This many counts that came up short make a pattern.
    repeat: int = 3
    # A removal this many times the usual size of its part is unusual ...
    odd_factor: float = 4
    # ... once the part has this many earlier removals to compare with.
    odd_history: int = 4
    # Use in the last days against use before it, as a factor.
    recent_days: int = 30
    shift_factor: float = 3
    # Fewer removals than this say nothing about a trend.
    shift_moves: int = 3


@dataclass(frozen=True)
class Count:
    """A stock count that changed the quantity on record."""

    part_id: int
    name: str
    day: date
    before: float
    after: float
    item_id: int = 0
    location: str = ''


@dataclass(frozen=True)
class Move:
    """Stock that left: removed by hand, built in, or shipped."""

    part_id: int
    name: str
    day: date
    amount: float
    manual: bool = False
    item_id: int = 0


@dataclass(frozen=True)
class Anomaly:
    """Something in the stock history that does not fit."""

    kind: str  # 'repeat_loss' | 'count_gap' | 'odd_removal' | 'usage_up' | 'usage_down'
    part_id: int
    name: str
    level: str
    day: date | None
    # The figures behind it, by name. They are shown and sent as they are.
    figures: dict[str, Any] = field(default_factory=dict)
    reason: str = ''
    # How strong the signal is, to sort by.
    size: float = 0

    @property
    def key(self) -> str:
        """How the model points at this finding."""
        return f'{self.kind}-{self.part_id}'


def _share(before: float, after: float) -> float:
    if before > 0:
        return abs(after - before) / before
    return 1.0 if after != before else 0.0


def _percent(share: float) -> int:
    return round(share * 100)


def _count_findings(counts: list[Count], rules: Rules) -> list[Anomaly]:
    found: list[Anomaly] = []
    by_part: dict[int, list[Count]] = defaultdict(list)
    for count in counts:
        by_part[count.part_id].append(count)

    for part_id, rows in by_part.items():
        rows.sort(key=lambda row: row.day)
        losses = [row for row in rows if row.after < row.before]
        if len(losses) >= rules.repeat:
            lost = sum(row.before - row.after for row in losses)
            last = losses[-1]
            found.append(
                Anomaly(
                    kind='repeat_loss',
                    part_id=part_id,
                    name=last.name,
                    level=HIGH,
                    day=last.day,
                    figures={
                        'counts_short': len(losses),
                        'units_missing': rounded(lost),
                        'window_days': rules.window_days,
                        'last_count': last.day.isoformat(),
                    },
                    reason=(
                        f'Counted short {len(losses)} times in {days(rules.window_days)}, '
                        f'{n(lost)} missing in total.'
                    ),
                    size=float(len(losses)) + _share(losses[0].before, losses[0].before - lost),
                )
            )
            continue
        off = [
            row
            for row in rows
            if abs(row.after - row.before) >= rules.gap_units
            and _share(row.before, row.after) >= rules.gap_share
        ]
        if not off:
            continue
        worst = max(off, key=lambda row: (_share(row.before, row.after), row.day))
        share = _share(worst.before, worst.after)
        diff = worst.after - worst.before
        where = f' in {worst.location}' if worst.location else ''
        word = 'fewer' if diff < 0 else 'more'
        found.append(
            Anomaly(
                kind='count_gap',
                part_id=part_id,
                name=worst.name,
                level=HIGH if share >= 0.25 else MEDIUM,
                day=worst.day,
                figures={
                    'on_record': rounded(worst.before),
                    'counted': rounded(worst.after),
                    'difference': rounded(diff),
                    'percent': _percent(share),
                    'day': worst.day.isoformat(),
                },
                reason=(
                    f'A count{where} found {n(worst.after)} where {n(worst.before)} was on '
                    f'record: {n(abs(diff))} {word} ({_percent(share)}%).'
                ),
                size=share,
            )
        )
    return found


def _move_findings(moves: list[Move], today: date, rules: Rules) -> list[Anomaly]:
    found: list[Anomaly] = []
    by_part: dict[int, list[Move]] = defaultdict(list)
    for move in moves:
        if move.amount > 0:
            by_part[move.part_id].append(move)
    recent_from = today - timedelta(days=rules.recent_days)
    earlier_days = max(rules.window_days - rules.recent_days, 1)

    for part_id, rows in by_part.items():
        rows.sort(key=lambda row: row.day)
        name = rows[-1].name

        # A removal by hand that is far larger than this part's usual one.
        manual = [row for row in rows if row.manual]
        odd: tuple[float, Move, float] | None = None
        for index, row in enumerate(manual):
            before = [earlier.amount for earlier in manual[:index]]
            if len(before) < rules.odd_history:
                continue
            usual = median(before)
            if usual > 0 and row.amount >= rules.odd_factor * usual:
                factor = row.amount / usual
                if odd is None or factor > odd[0]:
                    odd = (factor, row, usual)
        if odd is not None:
            factor, row, usual = odd
            found.append(
                Anomaly(
                    kind='odd_removal',
                    part_id=part_id,
                    name=name,
                    level=MEDIUM,
                    day=row.day,
                    figures={
                        'removed': rounded(row.amount),
                        'usual_removal': rounded(usual),
                        'times_the_usual': rounded(factor),
                        'day': row.day.isoformat(),
                    },
                    reason=(
                        f'{n(row.amount)} was removed by hand in one go. The usual removal '
                        f'of this part is {n(usual)}.'
                    ),
                    size=factor,
                )
            )

        # Use in the last days against the time before.
        recent = [row for row in rows if row.day > recent_from]
        earlier = [row for row in rows if row.day <= recent_from]
        if len(earlier) < rules.shift_moves:
            continue
        now_rate = sum(row.amount for row in recent) / max(rules.recent_days, 1)
        then_rate = sum(row.amount for row in earlier) / earlier_days
        if then_rate <= 0:
            continue
        figures = {
            'use_per_day_now': rounded(now_rate),
            'use_per_day_before': rounded(then_rate),
            'recent_days': rules.recent_days,
            'earlier_days': earlier_days,
        }
        if len(recent) >= rules.shift_moves and now_rate >= rules.shift_factor * then_rate:
            factor = now_rate / then_rate
            found.append(
                Anomaly(
                    kind='usage_up',
                    part_id=part_id,
                    name=name,
                    level=LOW,
                    day=recent[-1].day,
                    figures={**figures, 'times_as_much': rounded(factor)},
                    reason=(
                        f'Use went up to {n(now_rate)} a day in the last '
                        f'{days(rules.recent_days)}. Before, it was {n(then_rate)} a day.'
                    ),
                    size=factor,
                )
            )
        elif not recent:
            found.append(
                Anomaly(
                    kind='usage_down',
                    part_id=part_id,
                    name=name,
                    level=LOW,
                    day=earlier[-1].day,
                    figures={**figures, 'last_use': earlier[-1].day.isoformat()},
                    reason=(
                        f'Nothing was used in the last {days(rules.recent_days)}. Before, '
                        f'use was {n(then_rate)} a day.'
                    ),
                    size=then_rate,
                )
            )
    # One large removal is not odd when the use of the part went up as a whole.
    rising = {item.part_id for item in found if item.kind == 'usage_up'}
    return [item for item in found if not (item.kind == 'odd_removal' and item.part_id in rising)]


def find_anomalies(
    counts: Iterable[Count], moves: Iterable[Move], today: date, rules: Rules | None = None
) -> list[Anomaly]:
    """Counts and removals that do not fit the history of their part, the strongest first.

    Everything older than the window is ignored. Each rule gives at most one
    finding per part, so one bad shelf does not fill the list.
    """
    rules = rules or Rules()
    since = today - timedelta(days=rules.window_days)
    kept_counts = [row for row in counts if since <= row.day <= today]
    kept_moves = [row for row in moves if since <= row.day <= today]
    found = _count_findings(kept_counts, rules) + _move_findings(kept_moves, today, rules)
    found.sort(key=lambda item: (_RANK[item.level], -item.size, item.name.lower(), item.kind))
    return found
