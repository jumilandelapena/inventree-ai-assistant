"""Match the lines of a quote or of an order to the catalogue. Pure Python.

The model reads a document and says what is on each line: a code, a few
words, a quantity. Which record a line means is decided here, by exact rules,
and not by the model. A code must be the same, letter for letter, once case
and punctuation are ignored. A line that only looks like a part is never put
on an order as if it were that part: it is marked for a person to check.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .llm import numbers

# What a line of a supplier quote turned out to be.
LISTED = 'listed'  # the supplier already sells it to us: it can go on an order
KNOWN = 'known'  # a part of ours, but not yet linked to this supplier
NEW = 'new'  # nothing in the catalogue matches
# What a line of a customer order turned out to be.
MATCHED = 'matched'  # a part we sell
SIMILAR = 'similar'  # only the name looks alike: a person has to check
UNKNOWN = 'unknown'
# Why a line cannot be used at all.
NO_QUANTITY = 'no_quantity'
TWICE = 'twice'
AMBIGUOUS = 'ambiguous'

_NOT_CODE = re.compile(r'[^A-Z0-9]+')
_NOT_WORD = re.compile(r'[^a-z0-9]+')


def code(text: str) -> str:
    """A part number as it is compared: upper case, letters and digits only."""
    return _NOT_CODE.sub('', str(text or '').upper())


def words(text: str) -> str:
    """A name as it is compared: lower case, single spaces, no punctuation."""
    return _NOT_WORD.sub(' ', str(text or '').lower()).strip()


@dataclass(frozen=True)
class Source:
    """A part as one supplier sells it."""

    supplier_part: int
    sku: str
    part_id: int
    part_name: str
    mpn: str = ''


@dataclass(frozen=True)
class Item:
    """A part of our own catalogue."""

    part_id: int
    name: str
    ipn: str = ''
    mpns: tuple[str, ...] = ()


@dataclass(frozen=True)
class Match:
    """What one line was matched to."""

    state: str
    # How it was found, in words for the person: "SKU", "IPN", "name".
    how: str = ''
    supplier_part: int = 0
    part_id: int = 0
    part_name: str = ''
    # Names of the parts, when several fit and none can be chosen.
    rivals: tuple[str, ...] = ()


Hit = tuple[int, str, int]
"""A record a line could mean: (part id, part name, supplier part id or 0)."""


def _source_hits(sources: Iterable[Source], wanted: Iterable[str], *, by_mpn: bool) -> list[Hit]:
    keys = {code(text) for text in wanted} - {''}
    return [
        (source.part_id, source.part_name, source.supplier_part)
        for source in sources
        if code(source.mpn if by_mpn else source.sku) in keys
    ]


def _item_hits(items: Iterable[Item], wanted: Iterable[str], field: str) -> list[Hit]:
    """Parts whose IPN, name or one of whose manufacturer numbers is wanted."""
    if field == 'name':
        names = {words(text) for text in wanted} - {''}
        return [(item.part_id, item.name, 0) for item in items if words(item.name) in names]
    keys = {code(text) for text in wanted} - {''}
    found = []
    for item in items:
        own = item.mpns if field == 'mpn' else (item.ipn,)
        if any(code(number) in keys for number in own):
            found.append((item.part_id, item.name, 0))
    return found


def _pick(state: str, how: str, hits: Sequence[Hit]) -> Match | None:
    """The match for a step: none, the one part found, or a tie nobody can break."""
    if not hits:
        return None
    if len({part_id for part_id, _name, _source in hits}) > 1:
        rivals = tuple(sorted({name for _part, name, _source in hits})[:3])
        return Match(state=AMBIGUOUS, how=how, rivals=rivals)
    part_id, name, supplier_part = hits[0]
    return Match(state=state, how=how, supplier_part=supplier_part, part_id=part_id, part_name=name)


def match_quote_line(
    sku: str,
    mpn: str,
    description: str,
    sources: Sequence[Source],
    items: Sequence[Item],
) -> Match:
    """Find what a line of a supplier quote is.

    First among the parts this supplier already sells us (by its order code,
    then by the manufacturer's number), then in our own catalogue (by the
    manufacturer's number, the internal part number, the exact name).
    """
    steps = (
        (LISTED, 'order code', _source_hits(sources, [sku], by_mpn=False)),
        (LISTED, 'manufacturer part number', _source_hits(sources, [mpn, sku], by_mpn=True)),
        (KNOWN, 'manufacturer part number', _item_hits(items, [mpn, sku], 'mpn')),
        (KNOWN, 'internal part number', _item_hits(items, [mpn, sku], 'ipn')),
        # A bought part is often named by its maker's number.
        (KNOWN, 'name', _item_hits(items, [description, sku, mpn], 'name')),
    )
    for state, how, hits in steps:
        match = _pick(state, how, hits)
        if match is not None:
            return match
    return Match(state=NEW)


def match_order_line(item: str, part_number: str, items: Sequence[Item]) -> Match:
    """Find the part a customer means: by our part number, then by the exact name.

    A customer writes the name loosely more often than not. A line that is
    not found here goes to the text search, and what that finds is marked
    :data:`SIMILAR`, never :data:`MATCHED`.
    """
    steps = (
        ('internal part number', _item_hits(items, [part_number, item], 'ipn')),
        ('manufacturer part number', _item_hits(items, [part_number], 'mpn')),
        ('name', _item_hits(items, [item, part_number], 'name')),
    )
    for how, hits in steps:
        match = _pick(MATCHED, how, hits)
        if match is not None:
            return match
    return Match(state=UNKNOWN)


# --- is it really in the text? -------------------------------------------------------


def number_stated(value: float, text: str) -> bool:
    """Does the text hold this number, written out as a number of its own?

    "1,250" and "1250.00" both state 1250. A digit inside a part number does
    not count.
    """
    stated = {found for found, _decimals, _written in numbers.numbers_in(text)}
    return any(abs(found - float(value)) < 1e-9 for found in stated)


def code_stated(text_code: str, text: str) -> bool:
    """Does the text hold this part number, ignoring case and punctuation?"""
    wanted = code(text_code)
    return bool(wanted) and wanted in code(text)


def doubts(text: str, *, quantity: float, price: float = 0, codes: Sequence[str] = ()) -> list[str]:
    """What a line says that the pasted text does not, in words for the person.

    Only for text that was pasted: there the plugin can look for itself. Each
    doubt is a reason to compare the line with the document before approving.
    """
    found = []
    if quantity and not number_stated(quantity, text):
        found.append('the quantity is not in the text as a number')
    if price and not number_stated(price, text):
        found.append('the price is not in the text as a number')
    found.extend(
        f'"{entry}" is not in the text' for entry in codes if entry and not code_stated(entry, text)
    )
    return found


# --- a packing slip against the lines of one purchase order ---------------------------

ON_ORDER = 'on_order'  # a line of this order
NOT_ON_ORDER = 'not_on_order'  # nothing on this order matches


@dataclass(frozen=True)
class Ordered:
    """A line of a purchase order, as a delivery is checked against it."""

    line_id: int
    sku: str
    part_id: int
    part_name: str
    mpn: str = ''
    ipn: str = ''
    quantity: float = 0
    received: float = 0

    @property
    def open(self) -> float:
        """What is still to come on this line."""
        return max(self.quantity - self.received, 0)


@dataclass(frozen=True)
class SlipMatch:
    """What one line of a packing slip was matched to."""

    state: str
    how: str = ''
    line: Ordered | None = None
    # Names of the lines, when several fit and none can be chosen.
    rivals: tuple[str, ...] = ()


def _slip_hits(lines: Sequence[Ordered], wanted: Iterable[str], field: str) -> list[Ordered]:
    if field == 'name':
        names = {words(text) for text in wanted} - {''}
        return [line for line in lines if words(line.part_name) in names]
    keys = {code(text) for text in wanted} - {''}
    return [line for line in lines if code(getattr(line, field)) in keys]


def match_slip_line(sku: str, mpn: str, description: str, lines: Sequence[Ordered]) -> SlipMatch:
    """Find the line of the order that a line of a packing slip is about.

    By the supplier's order code, then the manufacturer's number, then our own
    part number, then the exact name. When the same item is on two lines of
    the order, the one that is still open is meant. Two open ones cannot be
    told apart, and the plugin does not guess.
    """
    steps = (
        ('order code', _slip_hits(lines, [sku, mpn], 'sku')),
        ('manufacturer part number', _slip_hits(lines, [mpn, sku], 'mpn')),
        ('internal part number', _slip_hits(lines, [sku, mpn], 'ipn')),
        ('name', _slip_hits(lines, [description, sku, mpn], 'name')),
    )
    for how, hits in steps:
        if not hits:
            continue
        waiting = [line for line in hits if line.open > 0]
        if len(waiting) > 1:
            rivals = tuple(f'line {line.line_id} ({line.part_name})' for line in waiting[:3])
            return SlipMatch(state=AMBIGUOUS, how=how, rivals=rivals)
        return SlipMatch(state=ON_ORDER, how=how, line=(waiting or hits)[0])
    return SlipMatch(state=NOT_ON_ORDER)
