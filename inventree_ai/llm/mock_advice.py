"""Mock answers for the advice tasks (features 12 to 16).

The numbers of these features are worked out in Python before the model is
asked. The model's part is to say what they mean and what to do. The mock does
that with one fixed sentence per kind of finding, so every screen and test
works without a key. It states no number that is not in the facts.
"""

from __future__ import annotations

import re
from typing import Any

from .mock import MOCK_NOTE, _words

_REORDER = {
    'short': 'Order now: open orders cannot be filled from what is in stock and on order.',
    'out': 'Order now: there is none left.',
    'runs_out': 'Order now: it runs out before a new delivery can arrive.',
    'below_minimum': 'Order with the next purchase, to get back above the minimum.',
    'below_point': 'Order soon, before the reserve is used.',
}

_BUILD = {
    'short': 'Buy or free up the missing parts first: as things are, it cannot be finished.',
    'late_delivery': 'Ask the supplier to deliver sooner, or move the target date.',
    'no_date': 'Ask the supplier for a delivery date.',
    'waiting': 'It can go ahead once the open purchase orders arrive.',
    'overdue': 'Finish it or set a new target date.',
    'unallocated': 'Allocate the stock, so that no other order takes it.',
}

_ANOMALY = {
    'repeat_loss': (
        'Look at how this part is stored and issued: repeated shortfalls point to '
        'use that is not recorded.'
    ),
    'count_gap': 'Count it again, and look for stock that was moved or used without a record.',
    'odd_removal': 'Ask who removed it and why, and check that the unit was not mixed up.',
    'usage_up': 'Check whether the minimum stock still fits the higher use.',
    'usage_down': 'Check whether this part is still needed before more is ordered.',
}

_BOM = {
    'empty': 'Add the components before a build order is made.',
    'inactive': 'Replace it with an active part, or make the part active again.',
    'zero_quantity': 'Enter the real quantity or remove the line.',
    'template': 'Allow variants on this line, or name the exact variant.',
    'fraction': 'Check the quantity, or give the part a unit such as m or g.',
    'references': 'Correct the quantity or the reference, whichever is wrong.',
    'no_source': 'Mark it as bought or as an assembly, so that it can be planned.',
    'no_supplier': 'Add a supplier before this assembly has to be built.',
    'duplicate': 'Merge the lines, unless they are separate on purpose.',
    'unvalidated': 'Validate the bill of materials once the lines are checked.',
}


def _findings(facts: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in (facts.get('findings') or []) if isinstance(item, dict)]


def _first(item: dict[str, Any], sentences: dict[str, str]) -> str:
    """The sentence of the first code that has one."""
    for code in item.get('codes') or []:
        if code in sentences:
            return sentences[code]
    return ''


def _notes(facts: dict[str, Any], sentences: dict[str, str]) -> list[dict[str, str]]:
    notes = []
    for item in _findings(facts):
        note = _first(item, sentences)
        if note:
            notes.append({'key': str(item.get('key') or ''), 'note': note})
    return notes


def _count(facts: dict[str, Any], level: str) -> int:
    return sum(1 for item in _findings(facts) if item.get('level') == level)


def _start_with(facts: dict[str, Any]) -> str:
    found = _findings(facts)
    return f' Start with {found[0].get("title")}.' if found else ''


def reorder_notes(facts: dict[str, Any]) -> dict[str, Any]:
    """What to do about each part that needs ordering."""
    found = _findings(facts)
    if not found:
        return {'summary': f'No part needs ordering. {MOCK_NOTE}', 'notes': []}
    notes = []
    for item in found:
        note = _first(item, _REORDER)
        if item.get('lead_time_from') == 'default':
            note += ' The delivery time is a default: check it with the supplier.'
        if not item.get('supplier'):
            note += ' No supplier is set for this part.'
        notes.append({'key': str(item.get('key') or ''), 'note': note.strip()})
    urgent = _count(facts, 'high')
    if urgent:
        picture = f'{urgent} of the {len(found)} parts listed cannot wait.'
    else:
        picture = f'None of the {len(found)} parts listed is urgent yet.'
    return {'summary': f'{picture}{_start_with(facts)} {MOCK_NOTE}', 'notes': notes}


def build_risk_notes(facts: dict[str, Any]) -> dict[str, Any]:
    """What holds each build order up and what to do."""
    found = _findings(facts)
    if not found:
        return {'summary': f'No open build order is held up. {MOCK_NOTE}', 'notes': []}
    blocked = _count(facts, 'high')
    if blocked:
        picture = (
            f'{blocked} of the {len(found)} build orders listed miss parts that are '
            'neither in stock nor on order.'
        )
    else:
        picture = f'The {len(found)} build orders listed can be finished, but not yet.'
    return {
        'summary': f'{picture}{_start_with(facts)} {MOCK_NOTE}',
        'notes': _notes(facts, _BUILD),
    }


def anomaly_notes(facts: dict[str, Any]) -> dict[str, Any]:
    """What each odd count or removal may mean."""
    found = _findings(facts)
    if not found:
        return {'summary': f'The stock history shows nothing unusual. {MOCK_NOTE}', 'notes': []}
    notes = []
    for item in found:
        kind = str(item.get('kind') or '')
        note = _ANOMALY.get(kind, '')
        if kind == 'count_gap' and float(item.get('difference') or 0) > 0:
            note = 'Count it again, and look for a delivery or a return that was never booked in.'
        if note:
            notes.append({'key': str(item.get('key') or ''), 'note': note})
    serious = _count(facts, 'high')
    picture = (
        f'{serious} of the {len(found)} findings are serious.'
        if serious
        else f'None of the {len(found)} findings is serious.'
    )
    return {'summary': f'{picture}{_start_with(facts)} {MOCK_NOTE}', 'notes': notes}


def bom_notes(facts: dict[str, Any]) -> dict[str, Any]:
    """How to fix each finding in a bill of materials."""
    found = _findings(facts)
    if not found:
        return {'summary': f'The checks found nothing wrong. {MOCK_NOTE}', 'notes': []}
    serious = _count(facts, 'high')
    if serious:
        picture = f'{serious} of the {len(found)} findings would stop a build.'
    else:
        picture = f'None of the {len(found)} findings would stop a build.'
    return {'summary': f'{picture} {MOCK_NOTE}', 'notes': _notes(facts, _BOM)}


_GENERIC = {'stock', 'store', 'storage', 'location', 'area', 'room', 'shelf', 'bin', 'box'}


def _plural(count: Any, word: str) -> str:
    return f'{count} {word}' if count == 1 else f'{count} {word}s'


def location_pick(facts: dict[str, Any]) -> dict[str, Any]:
    """Pick the place whose contents and name fit the part best."""
    part = facts.get('part') or {}
    text = ' '.join(str(part.get(key) or '') for key in ('name', 'description', 'category'))
    words = set(_words(re.sub(r'[_/]', ' ', text))) - _GENERIC
    scored = []
    for candidate in facts.get('candidates') or []:
        score = 0.0
        why = []
        held = float(candidate.get('holds_this_part') or 0)
        alike = int(candidate.get('same_category_parts') or 0)
        if held > 0:
            score += 4
            why.append('it already holds this part')
        if candidate.get('category_default'):
            score += 3
            why.append('it is the default location of the category')
        if alike > 0:
            score += min(alike, 10) / 5
            why.append(f'it holds {_plural(alike, "other part")} of the same category')
        place = f'{candidate.get("path") or ""} {candidate.get("description") or ""}'
        shared = sorted((set(_words(place.replace('/', ' '))) - _GENERIC) & words)
        if shared:
            score += len(shared)
            why.append(f'its name mentions "{shared[0]}"')
        scored.append((score, str(candidate.get('path') or ''), int(candidate.get('id') or 0), why))

    scored.sort(key=lambda item: (-item[0], item[1]))
    if not scored or scored[0][0] <= 0:
        return {
            'location_id': 0,
            'reasoning': f'No location stands out for this part. {MOCK_NOTE}',
            'confidence': 'low',
        }
    best, path, location_id, why = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0
    if best >= 4 and best >= 2 * second:
        confidence = 'high'
    elif best > second:
        confidence = 'medium'
    else:
        confidence = 'low'
    reasons = ' and '.join(why[:2])
    return {
        'location_id': location_id,
        'reasoning': f'{path} fits best: {reasons}. {MOCK_NOTE}',
        'confidence': confidence,
    }
