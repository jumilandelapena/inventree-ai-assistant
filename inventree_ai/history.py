"""What happened to a record, worked out from its audit log. Pure Python, no Django.

Feature 23 tells the history of a part, a stock item or an order in a few
sentences. InvenTree keeps an audit log: one entry for every change, with the
old and the new value of each field. A long log is hard to read. Here its
entries are counted and grouped into a few points: when the record was made,
how its status moved, which dates were pushed, what was done to its lines, who
did it. The model only gets these points and tells them as a story.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import pairwise
from typing import Any

from .forecast import HIGH, LOW, MEDIUM, days
from .orderstate import when

CREATE = 'create'
UPDATE = 'update'
DELETE = 'delete'

# Things listed under one point.
MAX_ITEMS = 6
# A pause in the log is worth a word from this many days on.
QUIET_DAYS = 30
# A day stands out when it has this many entries, and this share of all.
BUSY_ENTRIES = 5
BUSY_SHARE = 0.4
# Fields that say nothing to a person: bookkeeping of InvenTree itself.
NOISE = frozenset(
    {
        'id',
        'pk',
        'lft',
        'rght',
        'tree_id',
        'level',
        'metadata',
        'updated',
        'updated_at',
        'checksum',
        'barcode_hash',
        'barcode_data',
        'reference_int',
        'status_custom_key',
        'creation_date',
    }
)
# How the kinds of record that hang on another are called.
KIND_LABELS = {
    'purchaseorderlineitem': 'Lines',
    'salesorderlineitem': 'Lines',
    'returnorderlineitem': 'Lines',
    'purchaseorderextraline': 'Extra lines',
    'salesorderextraline': 'Extra lines',
    'returnorderextraline': 'Extra lines',
    'salesordershipment': 'Shipments',
    'salesorderallocation': 'Stock allocations',
    'stockitem': 'Stock items',
    'stockitemtestresult': 'Test results',
    'bomitem': 'BOM lines',
    'partparameter': 'Parameters',
    'parameter': 'Parameters',
    'supplierpart': 'Supplier parts',
    'manufacturerpart': 'Manufacturer parts',
    'attachment': 'Attachments',
    'buildline': 'Build lines',
    'builditem': 'Stock allocations',
    'partsellpricebreak': 'Sale prices',
    'partinternalpricebreak': 'Internal prices',
    'parttesttemplate': 'Test templates',
}
# Fields of a line whose change is worth showing with its values.
AMOUNT_FIELDS = ('quantity', 'purchase_price', 'sale_price', 'price')


@dataclass(frozen=True)
class Change:
    """One field of one entry: what it was and what it became, as text."""

    old: str = ''
    new: str = ''
    # False for a link to another record: that it changed is known, to what is not shown.
    shown: bool = True


@dataclass(frozen=True)
class Entry:
    """One entry of the audit log."""

    at: datetime
    action: str
    # The kind of record it is about, as InvenTree names the model.
    kind: str
    # True when it is about the record itself, false for something that hangs on it.
    own: bool = True
    who: str = ''
    # What the record is called in the log.
    name: str = ''
    # The label of a named event, such as "Stock item created". Empty for a plain edit.
    event: str = ''
    changes: dict[str, Change] = field(default_factory=dict)

    @property
    def day(self) -> date:
        """The day it happened."""
        return self.at.date()


@dataclass(frozen=True)
class Point:
    """One thing the log shows and that is worth saying."""

    code: str
    level: str
    title: str
    reason: str
    # The numbers behind it, by name. They are sent to the model as they are.
    figures: dict[str, Any] = field(default_factory=dict)
    # Label and text pairs shown under it.
    items: tuple[tuple[str, str], ...] = ()
    # Told apart when a code comes up more than once (one point per kind of line).
    part: str = ''

    @property
    def key(self) -> str:
        """How the model points at this."""
        return f'{self.code}-{self.part}' if self.part else self.code


@dataclass(frozen=True)
class Story:
    """The history of one record."""

    headline: str
    points: list[Point]
    # Label and value pairs for the page.
    figures: list[tuple[str, str]]
    entries: int = 0


def field_label(name: str) -> str:
    """A field name as a person reads it: "target_date" -> "target date"."""
    return name.replace('_', ' ').strip()


def _times(count: int) -> str:
    return 'once' if count == 1 else 'twice' if count == 2 else f'{count} times'


def _by(who: str) -> str:
    return f' by {who}' if who else ''


def _count(number: int, one: str, many: str) -> str:
    return f'1 {one}' if number == 1 else f'{number} {many}'


def _move(change: Change) -> str:
    old, new = change.old or 'empty', change.new or 'empty'
    return f'{old} → {new}'


def _created(own: list[Entry], first: Entry, what: str, today: date) -> Point:
    made = next((entry for entry in own if entry.action == CREATE), None)
    if made is None:
        return Point(
            'created',
            LOW,
            'Before the log',
            f'The log does not show when this {what} was made. Its first entry is from '
            f'{first.day.isoformat()}.',
            {'first_entry': first.day.isoformat()},
        )
    return Point(
        'created',
        LOW,
        'Created',
        f'Made on {made.day.isoformat()}{_by(made.who)}, {when(made.day, today)}.',
        {'created': made.day.isoformat(), 'created_by': made.who},
    )


def _status(own: list[Entry]) -> Point | None:
    steps = [entry for entry in own if entry.action == UPDATE and 'status' in entry.changes]
    if not steps:
        return None
    last = steps[-1]
    return Point(
        'status',
        MEDIUM,
        f'Status changed {_times(len(steps))}',
        f'The status is {last.changes["status"].new or "empty"} since '
        f'{last.day.isoformat()}, set{_by(last.who) or " by an unknown user"}.',
        {
            'status_changes': len(steps),
            'status_now': last.changes['status'].new,
            'status_since': last.day.isoformat(),
        },
        tuple(
            (entry.day.isoformat(), f'{_move(entry.changes["status"])}{_by(entry.who)}')
            for entry in steps[-MAX_ITEMS:]
        ),
    )


def _dates(own: list[Entry]) -> Point | None:
    moved = [
        (entry, name)
        for entry in own
        if entry.action == UPDATE
        for name in sorted(entry.changes)
        if name.endswith('_date') and name not in NOISE
    ]
    if not moved:
        return None
    names = Counter(name for _entry, name in moved)
    most, count = names.most_common(1)[0]
    last = next(entry for entry, name in reversed(moved) if name == most)
    reason = (
        f'The {field_label(most)} was changed {_times(count)}, last on '
        f'{last.day.isoformat()}{_by(last.who)}: {_move(last.changes[most])}.'
    )
    return Point(
        'dates',
        # A date that keeps moving is the thing people ask about.
        HIGH if count >= 2 else MEDIUM,
        'Dates were moved',
        reason,
        {'date_changes': len(moved), 'most_moved': field_label(most), 'times_moved': count},
        tuple(
            (
                entry.day.isoformat(),
                f'{field_label(name)}: {_move(entry.changes[name])}{_by(entry.who)}',
            )
            for entry, name in moved[-MAX_ITEMS:]
        ),
    )


def _fields(own: list[Entry]) -> Point | None:
    """The other fields of the record that were edited, the most edited first."""
    edits: dict[str, list[Entry]] = defaultdict(list)
    for entry in own:
        if entry.action != UPDATE:
            continue
        for name in entry.changes:
            if name in NOISE or name == 'status' or name.endswith('_date'):
                continue
            edits[name].append(entry)
    if not edits:
        return None
    ranked = sorted(edits.items(), key=lambda item: (-len(item[1]), item[0]))
    total = sum(len(entries) for _name, entries in ranked)
    items = []
    for name, entries in ranked[:MAX_ITEMS]:
        last = entries[-1]
        change = last.changes[name]
        text = f'changed {_times(len(entries))}, last on {last.day.isoformat()}{_by(last.who)}'
        if change.shown:
            text += f': {_move(change)}'
        items.append((field_label(name), text))
    top = ', '.join(field_label(name) for name, _entries in ranked[:3])
    return Point(
        'fields',
        LOW,
        'Details were edited',
        f'{_count(len(ranked), "field was", "fields were")} edited, '
        f'{_count(total, "change", "changes")} in all. Most often: {top}.',
        {'fields_edited': len(ranked), 'field_changes': total},
        tuple(items),
    )


def _events(entries: list[Entry], *, own: bool) -> Point | None:
    """Named events, such as stock that was added, moved or counted."""
    named = [entry for entry in entries if entry.event and entry.own == own]
    if not named:
        return None
    counts = Counter(entry.event for entry in named)
    last_seen = {entry.event: entry for entry in named}
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    top, most = ranked[0]
    where = 'on this record' if own else 'on its stock items'
    return Point(
        'events',
        LOW,
        'What was done' if own else 'What was done with its stock',
        f'{_count(len(named), "event is", "events are")} logged {where}. The most '
        f'common is "{top}", {_times(most)}.',
        {'events': len(named), 'kinds_of_event': len(ranked), 'most_common_count': most},
        tuple(
            (
                label,
                f'{_times(count)}, last on {last_seen[label].day.isoformat()}'
                f'{_by(last_seen[label].who)}',
            )
            for label, count in ranked[:MAX_ITEMS]
        ),
        part='own' if own else 'stock',
    )


def _children(entries: list[Entry]) -> list[Point]:
    """One point per kind of record that hangs on this one: its lines, its parameters."""
    groups: dict[str, list[Entry]] = defaultdict(list)
    for entry in entries:
        # Named events of stock items are told by :func:`_events`.
        if not entry.own and not entry.event:
            groups[entry.kind].append(entry)
    points = []
    for kind in sorted(groups, key=lambda kind: (-len(groups[kind]), kind)):
        rows = groups[kind]
        label = KIND_LABELS.get(kind, field_label(kind).capitalize())
        added = sum(1 for entry in rows if entry.action == CREATE)
        edited = sum(1 for entry in rows if entry.action == UPDATE)
        removed = sum(1 for entry in rows if entry.action == DELETE)
        pieces = [
            text
            for number, text in (
                (added, f'{added} added'),
                (edited, f'{_count(edited, "change", "changes")}'),
                (removed, f'{removed} removed'),
            )
            if number
        ]
        amounts = [
            (entry, name)
            for entry in rows
            if entry.action == UPDATE
            for name in AMOUNT_FIELDS
            if name in entry.changes
        ]
        gone = [entry for entry in rows if entry.action == DELETE]
        items = [
            (
                entry.day.isoformat(),
                f'{field_label(name)} of "{entry.name}": '
                f'{_move(entry.changes[name])}{_by(entry.who)}',
            )
            for entry, name in amounts[-MAX_ITEMS:]
        ]
        items += [
            (entry.day.isoformat(), f'"{entry.name}" was removed{_by(entry.who)}')
            for entry in gone[-(MAX_ITEMS - len(items)) :]
            if len(items) < MAX_ITEMS
        ]
        reason = f'{label}: {", ".join(pieces)}.'
        if amounts:
            reason += f' A quantity or a price was changed {_times(len(amounts))}.'
        points.append(
            Point(
                'children',
                # What was agreed and then changed, or taken off, is worth a look.
                MEDIUM if amounts or removed else LOW,
                label,
                reason,
                {
                    'added': added,
                    'changed': edited,
                    'removed': removed,
                    'quantity_or_price_changes': len(amounts),
                },
                tuple(items),
                part=kind,
            )
        )
    return points


def _people(entries: list[Entry]) -> Point | None:
    counts = Counter(entry.who for entry in entries if entry.who)
    if not counts:
        return None
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    named = sum(counts.values())
    top = ', '.join(f'{who} ({count})' for who, count in ranked[:MAX_ITEMS])
    more = f' and {len(ranked) - MAX_ITEMS} more' if len(ranked) > MAX_ITEMS else ''
    figures = {'people': len(ranked), 'entries_with_a_name': named}
    unnamed = len(entries) - named
    if unnamed:
        figures['entries_without_a_name'] = unnamed
    return Point(
        'people',
        LOW,
        'Who did it',
        f'{_count(len(ranked), "person", "people")} made {_count(named, "entry", "entries")}: '
        f'{top}{more}.'
        + (f' {_count(unnamed, "entry has", "entries have")} no name.' if unnamed else ''),
        figures,
    )


def _busiest(entries: list[Entry]) -> Point | None:
    per_day = Counter(entry.day for entry in entries)
    if len(per_day) < 2:
        return None
    day, count = max(per_day.items(), key=lambda item: (item[1], item[0]))
    if count < BUSY_ENTRIES or count < BUSY_SHARE * len(entries):
        return None
    return Point(
        'busiest',
        LOW,
        'The busiest day',
        f'{count} of the {len(entries)} entries are from {day.isoformat()}.',
        {'entries_that_day': count, 'day': day.isoformat()},
    )


def _quiet(entries: list[Entry], today: date) -> Point | None:
    """The longest pause between two entries, or since the last one."""
    stamps = sorted({entry.day for entry in entries})
    gaps = [(later - earlier, earlier, later) for earlier, later in pairwise(stamps)]
    gaps.append((today - stamps[-1], stamps[-1], today))
    gap, start, end = max(gaps, key=lambda item: item[0])
    if gap.days < QUIET_DAYS:
        return None
    if end == today and start == stamps[-1]:
        reason = f'Nothing was changed for {days(gap.days)}, since {start.isoformat()}.'
    else:
        reason = (
            f'The longest pause was {days(gap.days)}, from {start.isoformat()} to '
            f'{end.isoformat()}.'
        )
    return Point('quiet', LOW, 'A quiet time', reason, {'days_without_a_change': gap.days})


def story(entries: list[Entry], today: date, what: str = 'record') -> Story:
    """The history of one record from the entries of its log, the oldest first."""
    if not entries:
        return Story(headline=f'The audit log has no entry for this {what}.', points=[], figures=[])
    entries = sorted(entries, key=lambda entry: entry.at)
    own = [entry for entry in entries if entry.own]
    first, last = entries[0], entries[-1]
    people = {entry.who for entry in entries if entry.who}
    found = [
        _created(own, first, what, today),
        _status(own),
        _dates(own),
        _events(entries, own=True),
        *_children(entries),
        _events(entries, own=False),
        _fields(own),
        _people(entries),
        _busiest(entries),
        _quiet(entries, today),
    ]
    count = _count(len(entries), 'entry', 'entries')
    since = f'since {first.day.isoformat()}' if len(entries) > 1 else f'on {first.day.isoformat()}'
    by = f', by {_count(len(people), "person", "people")}' if people else ''
    return Story(
        headline=f'{count} {since}{by}. The last one is from {when(last.day, today)}.',
        points=[point for point in found if point is not None],
        figures=[
            ('Entries', str(len(entries))),
            ('First', first.day.isoformat()),
            ('Last', f'{last.day.isoformat()} ({when(last.day, today)})'),
            ('People', str(len(people))),
        ],
        entries=len(entries),
    )
