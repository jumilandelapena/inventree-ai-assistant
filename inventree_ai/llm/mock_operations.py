"""Mock answers for the operations tasks (features 22 to 25).

Like the advice features, these work their facts out in Python before the
model is asked. The mock puts them into words with one fixed sentence per kind
of finding, and states no number that is not in the facts.
"""

from __future__ import annotations

from typing import Any

from .mock import MOCK_NOTE
from .mock_advice import _findings, _notes

# --- feature 25: build checklist -----------------------------------------------------

_BUILD_STEPS = {
    'issue_todo': 'Issue the order, so that outputs can be completed.',
    'issue_blocked': 'Find out why it is on hold, and issue it again when that is settled.',
    'allocate_todo': 'Allocate the stock to this order, so that no other order takes it.',
    'allocate_blocked': 'Buy or build the missing parts first, then allocate them.',
    'outputs_todo': 'Create the missing build outputs.',
    'fit_todo': 'Allocate the tracked parts to each output.',
    'tests_todo': 'Run the required tests and record the results on each output.',
    'tests_blocked': 'Look at the failed test: repair the output or scrap it.',
    'complete_outputs_todo': 'Complete each output when it is finished and tested.',
    'children_todo': 'Check whether this order needs the child orders to be done first.',
    'children_blocked': 'Complete or cancel the child build orders first.',
    'complete_todo': 'Complete the order once the steps before it are done.',
}


def build_checklist_notes(facts: dict[str, Any]) -> dict[str, Any]:
    """What to do for each open step of a build order, and which one comes first."""
    found = _findings(facts)
    build = facts.get('build') or {}
    if not found:
        return {'summary': f'Every step of this build order is done. {MOCK_NOTE}', 'notes': []}
    notes = _notes(facts, _BUILD_STEPS)
    first = found[0]
    ready = first.get('key') == 'complete' and first.get('steps_before_it') == 0
    step = next((note['note'] for note in notes if note['key'] == str(first.get('key') or '')), '')
    if ready:
        step = 'Complete the order now.'
    summary = ' '.join(
        piece
        for piece in (
            str(build.get('headline') or '').strip(),
            str(first.get('statement') or '').strip(),
            step,
            MOCK_NOTE,
        )
        if piece
    )
    return {'summary': summary, 'notes': notes}


# --- feature 23: the history of a record ---------------------------------------------

_HISTORY = {
    'dates': 'Ask why the date moved before you count on it.',
    'quiet': 'Check whether this record is still needed, or only forgotten.',
    'busiest': 'So many changes on one day point to an import or a correction.',
}
_HISTORY_CHILDREN = 'Compare what was changed or removed with what was agreed.'
_RANK = {'high': 0, 'medium': 1, 'low': 2}
# Room for the story. The mock stops adding sentences before this.
_STORY_ROOM = 520


def history_notes(facts: dict[str, Any]) -> dict[str, Any]:
    """The history of a record as a few sentences, the most notable points first."""
    found = _findings(facts)
    record = facts.get('record') or {}
    if not found:
        return {'summary': f'The log has nothing to tell. {MOCK_NOTE}', 'notes': []}
    notes = []
    for item in found:
        codes = item.get('codes') or []
        note = next((_HISTORY[code] for code in codes if code in _HISTORY), '')
        if 'children' in codes and item.get('level') != 'low':
            note = _HISTORY_CHILDREN
        if note:
            notes.append({'key': str(item.get('key') or ''), 'note': note})
    # What stands out first, then the rest in the order of the log.
    ranked = sorted(found, key=lambda item: _RANK.get(str(item.get('level')), 2))
    story = str(record.get('headline') or '').strip()
    for item in ranked:
        sentence = str(item.get('statement') or '').strip()
        if sentence and len(story) + len(sentence) < _STORY_ROOM:
            story = f'{story} {sentence}'.strip()
    return {'summary': f'{story} {MOCK_NOTE}', 'notes': notes}


# --- feature 22: the week in operations ----------------------------------------------

_DIGEST_LATE = {
    'purchase': 'Ask the suppliers for new delivery dates, the oldest order first.',
    'sales': 'Tell the customers, and ship what is ready.',
    'build': 'Check what holds these builds up, on "Build orders at risk" below.',
    'return': 'Close these, or ask the customers whether the items are still coming.',
}
_DIGEST = {
    'returns': 'Decide for each item: repair, replace, refund or reject.',
    'proposals': 'Open them and approve or reject each one.',
    'low': 'Run "What to order" below for a suggested purchase order.',
    'due': 'Check that these are on track before the date.',
}


def digest_notes(facts: dict[str, Any]) -> dict[str, Any]:
    """What to do about each point of the week, and which comes first."""
    found = _findings(facts)
    week = facts.get('week') or {}
    headline = str(week.get('headline') or '').strip()
    notes = []
    for item in found:
        codes = item.get('codes') or []
        if 'late' in codes:
            note = _DIGEST_LATE.get(str(item.get('area') or ''), '')
        else:
            note = next((_DIGEST[code] for code in codes if code in _DIGEST), '')
        if note:
            notes.append({'key': str(item.get('key') or ''), 'note': note})
    pressing = [item for item in found if item.get('level') != 'low']
    if not pressing:
        return {'summary': f'{headline} A quiet week. {MOCK_NOTE}'.strip(), 'notes': notes}
    first = pressing[0]
    step = next((note['note'] for note in notes if note['key'] == str(first.get('key') or '')), '')
    summary = ' '.join(
        piece
        for piece in (headline, 'Start here:', str(first.get('statement') or ''), step, MOCK_NOTE)
        if piece
    )
    return {'summary': summary, 'notes': notes}
