"""Checks on a bill of materials. Pure Python, no Django.

Each rule looks for one kind of mistake that InvenTree itself lets through: a
component that is no longer active, a quantity of zero, three reference
designators for a quantity of two. The rules decide what is wrong. The model
only explains the findings and says what to do about them.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from .forecast import HIGH, LOW, MEDIUM, n

_RANK = {HIGH: 0, MEDIUM: 1, LOW: 2}

# R1, C12, U3A: letters, then a number, then perhaps one letter.
_DESIGNATOR = re.compile(r'^[A-Za-z]{1,4}\d{1,5}[A-Za-z]?$')
# R1-R4 or R1-4: a run of designators.
_RANGE = re.compile(r'^([A-Za-z]{1,4})(\d{1,5})\s*-\s*([A-Za-z]{0,4})(\d{1,5})$')
_SPLIT = re.compile(r'[,;\s]+')
# The longest run that is still believed to be a run and not a typing slip.
_MAX_RUN = 500


@dataclass(frozen=True)
class Line:
    """One line of a bill of materials, with what is known about its component."""

    line_id: int
    part_id: int
    name: str
    quantity: float
    reference: str = ''
    # Units of the component. Empty means it is counted in pieces.
    units: str = ''
    active: bool = True
    is_template: bool = False
    allow_variants: bool = False
    purchaseable: bool = True
    assembly: bool = False
    # How many suppliers are set for the component.
    suppliers: int = 0
    consumable: bool = False
    validated: bool = True


@dataclass(frozen=True)
class Issue:
    """One finding."""

    code: str
    level: str
    # The component it is about, or ``None`` for the bill as a whole.
    part_id: int | None
    title: str
    reason: str
    line_ids: tuple[int, ...] = ()

    @property
    def key(self) -> str:
        """How the model points at this finding."""
        return f'{self.code}-{self.line_ids[0] if self.line_ids else 0}'


def designators(reference: str) -> int | None:
    """How many places a reference names, or ``None`` when it is not a list of places.

    "R1, R2, R5" names three and "C1-C4" four. Free text such as "left side"
    is not a list of places, so nothing can be said about it.
    """
    text = reference.strip()
    if not text:
        return None
    # A run may be written with spaces around its dash.
    text = re.sub(r'\s*-\s*', '-', text)
    total = 0
    for token in _SPLIT.split(text):
        if not token:
            continue
        if _DESIGNATOR.match(token):
            total += 1
            continue
        run = _RANGE.match(token)
        if run is None:
            return None
        prefix, first, other, last = run.groups()
        if other and other.lower() != prefix.lower():
            return None
        size = int(last) - int(first) + 1
        if size < 2 or size > _MAX_RUN:
            return None
        total += size
    return total or None


def _whole(value: float) -> bool:
    return abs(value - round(value)) < 1e-9


def _line_issues(line: Line) -> list[Issue]:
    found: list[Issue] = []

    def add(code: str, level: str, reason: str) -> None:
        found.append(
            Issue(
                code=code,
                level=level,
                part_id=line.part_id,
                title=line.name,
                reason=reason,
                line_ids=(line.line_id,),
            )
        )

    if not line.active:
        add('inactive', HIGH, 'This component is marked inactive.')
    if line.quantity <= 0:
        add('zero_quantity', HIGH, f'The quantity is {n(line.quantity)}.')
    if line.is_template and not line.allow_variants:
        add(
            'template',
            MEDIUM,
            'This component is a template and the line does not allow variants. '
            'A template itself is never in stock.',
        )
    if line.quantity > 0 and not line.units and not line.consumable and not _whole(line.quantity):
        add(
            'fraction',
            MEDIUM,
            f'The quantity is {n(line.quantity)}, but this component is counted in pieces.',
        )
    places = designators(line.reference)
    countable = places is not None and line.quantity > 0 and _whole(line.quantity)
    if countable and places != round(line.quantity) and (places > 1 or line.quantity > 1):
        word = 'place' if places == 1 else 'places'
        add(
            'references',
            MEDIUM,
            f'The reference names {places} {word}, but the quantity is {n(line.quantity)}.',
        )
    if line.active and not line.purchaseable and not line.assembly:
        add('no_source', LOW, 'This component is marked neither as bought nor as an assembly.')
    elif line.active and line.purchaseable and not line.assembly and line.suppliers == 0:
        add('no_supplier', LOW, 'This component is bought, but no supplier is set for it.')
    return found


def check_bom(lines: Iterable[Line]) -> list[Issue]:
    """Everything the rules find in one bill of materials, the most serious first."""
    rows = list(lines)
    if not rows:
        return [
            Issue(
                code='empty',
                level=HIGH,
                part_id=None,
                title='Bill of materials',
                reason='The bill of materials has no lines.',
            )
        ]

    found: list[Issue] = []
    for line in rows:
        found.extend(_line_issues(line))

    by_part: dict[int, list[Line]] = defaultdict(list)
    for line in rows:
        by_part[line.part_id].append(line)
    for part_id, same in by_part.items():
        if len(same) > 1:
            total = sum(line.quantity for line in same)
            found.append(
                Issue(
                    code='duplicate',
                    level=LOW,
                    part_id=part_id,
                    title=same[0].name,
                    reason=f'This component is on {len(same)} lines, {n(total)} in total.',
                    line_ids=tuple(line.line_id for line in same),
                )
            )

    open_lines = [line for line in rows if not line.validated]
    if open_lines:
        found.append(
            Issue(
                code='unvalidated',
                level=LOW,
                part_id=None,
                title='Bill of materials',
                reason=f'{len(open_lines)} of {len(rows)} lines have not been validated.',
                line_ids=tuple(line.line_id for line in open_lines),
            )
        )

    position = {line.line_id: index for index, line in enumerate(rows)}
    found.sort(
        key=lambda issue: (
            _RANK[issue.level],
            position.get(issue.line_ids[0], len(rows)) if issue.line_ids else -1,
            issue.code,
        )
    )
    return found


def tally(issues: Iterable[Issue]) -> dict[str, int]:
    """How many findings there are at each level."""
    counts = dict.fromkeys(_RANK, 0)
    for issue in issues:
        counts[issue.level] += 1
    return counts
