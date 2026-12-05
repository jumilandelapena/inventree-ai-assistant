"""Deterministic answers for every model task, used when no API key is set.

The mock reads the same facts the real model gets and builds an answer from
simple rules. It is not smart, but it is stable (the same input always gives
the same answer), it needs no network, and its answers pass the same schema
checks, so every screen, test and demo works without a key.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

MOCK_NOTE = 'Mock answer: no Claude API key is configured.'

_PACKAGE = re.compile(
    r'^(0201|0402|0603|0805|1206|1210|2010|2512|'
    r'(SOT|SOIC|SOP|TSSOP|TQFP|LQFP|QFN|DFN|DIP|BGA|TO|SMA|SMB|SMC|SOD)-?\d+[A-Z]*)$',
    re.IGNORECASE,
)
_TOLERANCE = re.compile(r'^\d+(\.\d+)?%$')
_NUMBER = re.compile(r'^[\d./\s-]+$')
_WORD = re.compile(r'[a-z0-9][a-z0-9.+%-]*')
_STOP = {'a', 'an', 'and', 'for', 'in', 'of', 'on', 'or', 'package', 'the', 'to', 'with'}


def _singular(word: str) -> str:
    if word.lower().endswith('ies'):
        return word[:-3] + 'y'
    if word.lower().endswith('s') and not word.lower().endswith('ss'):
        return word[:-1]
    return word


def _words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


def _unique(items: list[str], limit: int) -> list[str]:
    seen: list[str] = []
    for item in items:
        item = item.strip()
        if item and item not in seen:
            seen.append(item)
    return seen[:limit]


def _split_keywords(text: str) -> list[str]:
    """Existing keywords, whether they were stored with commas or with spaces."""
    parts = text.split(',') if ',' in text else text.split()
    return [part.strip().lower() for part in parts if part.strip()]


def _details(facts: dict[str, Any], name: str, current: str) -> list[str]:
    """Attributes worth adding to the description, skipping what it already says."""
    said = current.lower()
    words = set(_words(current))
    details: list[str] = []
    for param in (facts.get('parameters') or [])[:5]:
        value = str(param.get('value') or '').strip()
        label = str(param.get('name') or '').strip()
        if not value or not label or value.lower() in words:
            continue
        units = str(param.get('units') or '').strip()
        # "10" + "kohm" reads well; "100kohm" already carries its unit.
        suffix = f' {units}' if units and _NUMBER.match(value) else ''
        details.append(f'{label} {value}{suffix}')

    tokens = [t for t in re.split(r'[_\s]+', name) if t]
    package = next((t for t in tokens if _PACKAGE.match(t)), '')
    tolerance = next((t for t in tokens if _TOLERANCE.match(t)), '')
    labels = ' '.join(details).lower()
    if package and package.lower() not in words and 'package' not in labels:
        details.append(f'{package.upper()} package')
    if tolerance and 'tolerance' not in labels:
        details.append(f'{tolerance} tolerance')
    return [detail for detail in details if detail.lower() not in said]


def part_copy(facts: dict[str, Any]) -> dict[str, Any]:
    """Description and keywords from the part name, category and parameters.

    Running it again on its own answer changes nothing, like a model that has
    nothing left to improve.
    """
    name = str(facts.get('name') or '').strip()
    current = str(facts.get('current_description') or '').strip()
    category = str(facts.get('category') or '').strip()
    path = [seg.strip() for seg in category.split('/') if seg.strip()]
    kind = _singular(path[-1]) if path else ''
    parameters = facts.get('parameters') or []
    details = _details(facts, name, current)

    head = current or name.replace('_', ' ')
    if kind and kind.lower() not in head.lower():
        head = f'{kind} - {head}'
    description = f'{head} ({", ".join(details)})' if details else head

    if not kind and not parameters:
        confidence = 'low'
        basis = 'The part has no category or parameters, so the current text is kept.'
    else:
        confidence = 'high' if len(details) >= 2 else 'medium'
        used = ['the part name']
        if kind:
            used.append(f'its category ({category})')
        if parameters:
            used.append(f'{len(parameters)} parameter(s)')
        basis = f'Built from {", ".join(used)}.'

    # Existing keywords are always kept. New ones come from the category path,
    # the package and the parameter names, minus words the name already has.
    name_words = set(_words(name.replace('_', ' ')))
    derived = [seg.lower() for seg in reversed(path)]
    derived += [_singular(seg.lower()) for seg in path[-1:]]
    derived += [str(param.get('name') or '').lower() for param in parameters]
    derived = [k for k in derived if k not in name_words and k not in _STOP]
    keywords = _split_keywords(str(facts.get('current_keywords') or '')) + derived

    return {
        'description': description[:250].rstrip(' ,;.'),
        'keywords': _unique(keywords, 10),
        'reasoning': f'{basis} {MOCK_NOTE}',
        'confidence': confidence,
    }


def mocks() -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
    """The mock function of every task, by task key."""
    from . import mock_advice as advice
    from . import mock_catalogue as catalogue
    from . import mock_documents as documents
    from . import mock_operations as operations
    from . import mock_orders as orders
    from . import mock_questions as questions
    from . import mock_templates as templates

    return {
        'part_copy': part_copy,
        'category_pick': catalogue.category_pick,
        'parameter_values': catalogue.parameter_values,
        'duplicate_check': catalogue.duplicate_check,
        'alternatives': catalogue.alternatives,
        'search_ranking': catalogue.search_ranking,
        'datasheet_values': documents.datasheet_values,
        'label_reading': documents.label_reading,
        'bom_mapping': documents.bom_mapping,
        'question_spec': questions.question_spec,
        'report_spec': questions.report_spec,
        'reorder_notes': advice.reorder_notes,
        'build_risk_notes': advice.build_risk_notes,
        'anomaly_notes': advice.anomaly_notes,
        'bom_notes': advice.bom_notes,
        'location_pick': advice.location_pick,
        'quote_read': orders.quote_read,
        'order_read': orders.order_read,
        'order_status_notes': orders.order_status_notes,
        'return_triage': orders.return_triage,
        'slip_read': orders.slip_read,
        'build_checklist_notes': operations.build_checklist_notes,
        'history_notes': operations.history_notes,
        'digest_notes': operations.digest_notes,
        'template_draft': templates.template_draft,
    }


def answer(task_key: str, request: Any) -> dict[str, Any]:
    """The mock's raw answer for one request (validated by the gateway).

    The mock cannot read a file. It is told the name and SHA-256 of each
    attached file instead, under ``_files``.
    """
    facts = request.facts
    if request.files:
        facts = {**facts, '_files': [part.summary() for part in request.files]}
    return mocks()[task_key](facts)
