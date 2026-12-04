"""Mock answers for the tasks that read a file (features 7 to 9).

A data sheet and a photo cannot be read without a model, so the mock answers
from the table in :mod:`inventree_ai.llm.fixtures` for the demo files and says
"I do not know this document" for anything else. A spreadsheet is text, so its
columns are matched with simple rules that work on any file.
"""

from __future__ import annotations

import re
from typing import Any

from . import fixtures
from .mock import MOCK_NOTE

UNKNOWN_FILE = (
    'The mock backend only knows the sample files in the demo folder. Add a '
    'Claude API key in the plugin settings to read any file.'
)


def _digest(facts: dict[str, Any]) -> str:
    files = facts.get('_files') or []
    return str(files[0].get('sha256') or '') if files else ''


# --- Feature 7: data sheet ----------------------------------------------------


def datasheet_values(facts: dict[str, Any]) -> dict[str, Any]:
    """Parameter values of the demo data sheet, with the page each one is on."""
    sheet = fixtures.DATASHEETS.get(_digest(facts))
    if sheet is None:
        return {
            'about_part': 'unsure',
            'document_title': '',
            'parameters': [],
            'reasoning': UNKNOWN_FILE,
            'confidence': 'low',
        }
    part = facts.get('part') or {}
    text = ' '.join(
        str(part.get(key) or '')
        for key in ('name', 'description', 'current_description', 'category', 'keywords')
    ).lower()
    if not any(word in text for word in sheet['about']):
        return {
            'about_part': 'no',
            'document_title': sheet['title'],
            'parameters': [],
            'reasoning': (
                f'The data sheet describes "{sheet["title"]}", which is another kind '
                f'of part. {MOCK_NOTE}'
            ),
            'confidence': 'high',
        }
    found: list[dict[str, Any]] = []
    for template in facts.get('templates') or []:
        entry = sheet['values'].get(str(template.get('name') or '').lower())
        if entry is None:
            continue
        with_units, plain, page, quote = entry
        value = with_units if template.get('units') else plain
        if template.get('checkbox'):
            value = 'True' if value.lower() in ('yes', 'true') else 'False'
        choices = [str(choice) for choice in template.get('choices') or []]
        if choices:
            value = next((choice for choice in choices if choice.lower() == value.lower()), '')
        if value and value != str(template.get('current_value') or ''):
            found.append(
                {
                    'template_id': int(template.get('id') or 0),
                    'value': value,
                    'page': page,
                    'quote': quote,
                }
            )
    return {
        'about_part': 'yes',
        'document_title': sheet['title'],
        'parameters': found,
        'reasoning': f'Found {len(found)} value(s) in the data sheet. {MOCK_NOTE}',
        'confidence': 'high' if found else 'low',
    }


# --- Feature 8: photo of a label ------------------------------------------------


def label_reading(facts: dict[str, Any]) -> dict[str, Any]:
    """What is printed on the demo labels."""
    label = fixtures.LABELS.get(_digest(facts))
    if label is None:
        return {
            'readable': False,
            'shows': '',
            'part_numbers': [],
            'manufacturer': '',
            'name': '',
            'description': '',
            'keywords': [],
            'search_text': '',
            'quantity': '',
            'notes': UNKNOWN_FILE,
            'confidence': 'low',
        }
    return {
        'readable': True,
        **{key: label[key] for key in ('shows', 'part_numbers', 'manufacturer', 'name')},
        **{key: label[key] for key in ('description', 'keywords', 'search_text', 'quantity')},
        'notes': f'{label["notes"]} {MOCK_NOTE}',
        'confidence': 'high',
    }


# --- Feature 9: columns of a parts list -------------------------------------------

_NOT_WORD = re.compile(r'[^a-z0-9/]+')

# Column titles people use, per kind of information. The first title in a file
# that fits wins. The kinds are tried in this order.
_TITLES: dict[str, tuple[str, ...]] = {
    'component': (
        'part number', 'part no', 'part num', 'p/n', 'pn', 'ipn', 'internal part number',
        'mpn', 'part name', 'part', 'component', 'item name', 'name',
    ),
    'amount': ('qty', 'quantity', 'amount', 'count', 'qty per board', 'pcs'),
    'reference': (
        'designator', 'designators', 'reference', 'references', 'ref', 'refs', 'refdes',
        'ref des', 'reference designator',
    ),
    'note': ('note', 'notes', 'remark', 'remarks', 'comment', 'comments'),
}  # fmt: skip

# Names of the field each kind goes to. They differ between InvenTree versions.
_FIELDS: dict[str, tuple[str, ...]] = {
    'component': ('sub_part',),
    'amount': ('quantity', 'raw_amount'),
    'reference': ('reference',),
    'note': ('note',),
}


def _plain(title: str) -> str:
    return _NOT_WORD.sub(' ', str(title or '').lower()).strip()


def _kind(title: str) -> str:
    plain = _plain(title)
    for kind, titles in _TITLES.items():
        if plain in titles:
            return kind
    return ''


def _header_row(rows: list[list[str]]) -> int:
    """The first line with at least two known column titles, else the first line."""
    for index, row in enumerate(rows):
        if len({_kind(cell) for cell in row} - {''}) >= 2:
            return index
    return 0


def _lookup(title: str, field: dict[str, Any]) -> str:
    """How the values of a column identify a record: by IPN, by name, or by id."""
    options = [str(option) for option in field.get('lookup_fields') or []]
    plain = _plain(title)
    wanted = 'IPN' if 'ipn' in plain or 'internal' in plain else 'name'
    return wanted if wanted in options else ''


def bom_mapping(facts: dict[str, Any]) -> dict[str, Any]:
    """Match the columns of a parts list to the fields of a BOM line."""
    rows = [[str(cell) for cell in row] for row in facts.get('rows') or []]
    fields = {str(field.get('field')): field for field in facts.get('fields') or []}
    if not rows:
        return {
            'header_row': 0,
            'columns': [],
            'reasoning': f'The file has no lines. {MOCK_NOTE}',
            'confidence': 'low',
        }
    header = _header_row(rows)
    columns: list[dict[str, str]] = []
    used: set[str] = set()
    ignored: list[str] = []
    for title in rows[header]:
        kind = _kind(title)
        field = next((name for name in _FIELDS.get(kind, ()) if name in fields), '')
        if not title.strip():
            continue
        if not field or field in used:
            ignored.append(title.strip())
            continue
        used.add(field)
        columns.append(
            {'column': title.strip(), 'field': field, 'lookup': _lookup(title, fields[field])}
        )
    if 'sub_part' in used:
        reasoning = f'The column titles are on line {header + 1}.'
        confidence = 'high' if len(columns) >= 2 else 'medium'
    else:
        reasoning = 'No column title looks like a part number or a part name.'
        confidence = 'low'
    if ignored:
        reasoning += f' Not used: {", ".join(ignored)}.'
    return {
        'header_row': header,
        'columns': columns,
        'reasoning': f'{reasoning} {MOCK_NOTE}',
        'confidence': confidence,
    }
