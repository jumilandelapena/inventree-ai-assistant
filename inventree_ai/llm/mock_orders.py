"""Mock answers for the order tasks (features 17 to 21).

A quote or an order that was pasted as text is read with simple rules: a
table with one item per row, or lines such as "10 x ABC-123 Blue widget @
0.12". That is enough for the sample files and for tests, and it is far from
what a model can read. A PDF cannot be read without a model, so the mock
knows the sample PDF by its SHA-256 and nothing else.
"""

from __future__ import annotations

import re
from typing import Any

from . import fixtures
from .mock import MOCK_NOTE
from .mock_documents import UNKNOWN_FILE, _digest

# --- reading pasted text ---------------------------------------------------------

_ISO = r'(\d{4}-\d{2}-\d{2})'
_REF = r'([A-Za-z0-9][A-Za-z0-9/_-]*\d[A-Za-z0-9/_-]*)'
# Spaces only: a number on the next line belongs to something else.
_GAP = r'[ \t]*'
_LABEL = _GAP + r'(?:no\.?|number|nr\.?|ref\.?|reference)?' + _GAP + r'(?:is|[:#])?' + _GAP

_QUOTE_NUMBER = re.compile(r'\b(?:quote|quotation|offer)' + _LABEL + _REF, re.IGNORECASE)
_ORDER_NUMBER = re.compile(r'\b(?:purchase\s+order|p\.?o\.?|order)' + _LABEL + _REF, re.IGNORECASE)
_VALID = re.compile(
    r'\b(?:valid\s+(?:until|through|till|to)|expires?(?:\s+on)?)\s*:?\s*' + _ISO, re.IGNORECASE
)
_DATED = re.compile(r'\bdate[d]?\s*:?\s*' + _ISO, re.IGNORECASE)
_WANTED = re.compile(
    r'\b(?:by|before|until|no\s+later\s+than|deliver(?:y|ed)?\s+(?:on|by|date))\s*:?\s*' + _ISO,
    re.IGNORECASE,
)
_ANY_DATE = re.compile(r'\b' + _ISO + r'\b')
_FROM = re.compile(r'^\s*(?:from|supplier|vendor|company|customer)\s*:\s*(.+?)\s*$', re.IGNORECASE)
_ADDRESS = re.compile(r'\s*<[^>]*>\s*')
_CURRENCY = re.compile(r'\b(EUR|USD|GBP|CHF|JPY|AUD|CAD|CNY|SEK|NOK|DKK|PLN|PHP)\b')
_SYMBOLS = {'€': 'EUR', '$': 'USD', '£': 'GBP'}

# A line that is about money, not about an item.
_NOT_AN_ITEM = re.compile(
    r'\b(sub\s*-?total|total|vat|tax|shipping|freight|discount|payment|terms)\b', re.IGNORECASE
)
_CELLS = re.compile(r'\t|\s{2,}|\s*\|\s*|\s*;\s*')
_BULLET = re.compile(r'^[\s\-*•]+')
_AMOUNT = re.compile(r'^[€$£]?\s*(\d[\d.,]*)\s*(?:[€$£]|[A-Z]{3})?$')
# "10 x ...", "10 pcs ...", "10 of ...".
_COUNTED = re.compile(
    r'^(\d[\d.,]*)\s*(?:x|pcs\.?|pc\.?|pieces|units?|ea\.?|off)?\s*(?:of\s+)?\b(.+)$',
    re.IGNORECASE,
)
_AT_PRICE = re.compile(
    r'\s*(?:@|\bat\b)\s*[€$£]?\s*(\d[\d.,]*)\s*(?:[€$£]|[A-Z]{3})?\s*(?:each|ea\.?|/\s*pc\.?)?\s*$',
    re.IGNORECASE,
)
_QTY_LABEL = re.compile(r'\b(?:qty|quantity)\s*[:.]?\s*(\d[\d.,]*)', re.IGNORECASE)
_PRICE_LABEL = re.compile(r'\b(?:unit\s+price|price)\s*[:.]?\s*[€$£]?\s*(\d[\d.,]*)', re.IGNORECASE)
_IN_BRACKETS = re.compile(r'\(([^()]+)\)')
_CODE = re.compile(r'^(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9][A-Za-z0-9._/-]{2,}$')


def number(text: str) -> float | None:
    """A number as people write it: "1,250", "0.12", "12,50", "1.250,00"."""
    text = text.strip().replace(' ', '')
    if not text or not text[0].isdigit():
        return None
    comma, dot = text.rfind(','), text.rfind('.')
    if comma >= 0 and dot >= 0:
        # The mark that comes last is the decimal mark.
        thousands = ',' if dot > comma else '.'
        text = text.replace(thousands, '')
        text = text.replace(',', '.')
    elif comma >= 0:
        # "1,250" is a thousand; "12,5" and "0,12" are decimals.
        grouped = len(text) - comma - 1 == 3 and not text.startswith('0,')
        text = text.replace(',', '' if grouped else '.')
    try:
        return float(text.rstrip('.'))
    except ValueError:
        return None


def _amount(cell: str) -> float | None:
    found = _AMOUNT.match(cell.strip())
    return number(found.group(1)) if found else None


def _is_code(text: str) -> bool:
    return bool(_CODE.match(text.strip()))


def _table_row(line: str) -> dict[str, Any] | None:
    """A row of a table: cells apart by a tab, a bar, or two spaces and more."""
    cells = [cell.strip() for cell in _CELLS.split(line.strip()) if cell.strip()]
    if len(cells) < 3:
        return None
    # A position number in front of the row ("1", "2.") says nothing. It is one
    # when the row still has a quantity and a price without it.
    rest = [cell for cell in cells[1:] if _amount(cell) is not None]
    if re.fullmatch(r'\d{1,3}\.?', cells[0]) and len(rest) >= 2:
        cells = cells[1:]
    amounts = [value for cell in cells if (value := _amount(cell)) is not None]
    texts = [cell for cell in cells if _amount(cell) is None]
    if not amounts or not texts:
        return None
    codes = [cell for cell in texts if _is_code(cell)]
    words = [cell for cell in texts if cell not in codes[:2]]
    if len(codes) > 1 and not words:
        # Two codes and no words: the second is what the item is called
        # ("PinHeader_1x02x2.54mm"), not a second number.
        words, codes = [codes[1]], codes[:1]
    return {
        'sku': codes[0] if codes else '',
        'mpn': codes[1] if len(codes) > 1 else '',
        'description': max(words, key=len) if words else '',
        'quantity': amounts[0],
        'unit_price': amounts[1] if len(amounts) > 1 else 0,
    }


def _counted_line(line: str) -> dict[str, Any] | None:
    """A line that starts with how many: "10 x ABC-123 Blue widget @ 0.12"."""
    found = _COUNTED.match(_BULLET.sub('', line).strip())
    if not found:
        return None
    quantity = number(found.group(1))
    rest = found.group(2).strip()
    price = 0.0
    priced = _AT_PRICE.search(rest)
    if priced:
        price = number(priced.group(1)) or 0
        rest = rest[: priced.start()].strip()
    rest = rest.rstrip(' .,;')
    if quantity is None or not rest or not re.search(r'[A-Za-z]', rest):
        return None
    sku = ''
    bracketed = _IN_BRACKETS.search(rest)
    if bracketed and _is_code(bracketed.group(1)):
        sku = bracketed.group(1).strip()
        rest = (rest[: bracketed.start()] + rest[bracketed.end() :]).strip()
    else:
        first, _space, others = rest.partition(' ')
        if _is_code(first) and others.strip():
            sku, rest = first, others.strip(' -:')
        elif _is_code(first):
            sku, rest = first, ''
    return {
        'sku': sku,
        'mpn': '',
        'description': ' '.join(rest.split()),
        'quantity': quantity,
        'unit_price': price,
    }


def _labelled_line(line: str) -> dict[str, Any] | None:
    """A line that names its numbers: "ABC-123 - Blue widget - Qty: 10 - Price: 0.12"."""
    quantity = _QTY_LABEL.search(line)
    if not quantity:
        return None
    price = _PRICE_LABEL.search(line)
    rest = _PRICE_LABEL.sub('', _QTY_LABEL.sub('', line))
    pieces = [piece.strip(' -,;:') for piece in re.split(r'\s+-\s+|,', _BULLET.sub('', rest))]
    pieces = [piece for piece in pieces if piece]
    codes = [piece for piece in pieces if _is_code(piece)]
    words = [piece for piece in pieces if piece not in codes]
    if not codes and not words:
        return None
    return {
        'sku': codes[0] if codes else '',
        'mpn': codes[1] if len(codes) > 1 else '',
        'description': ' '.join(words),
        'quantity': number(quantity.group(1)) or 0,
        'unit_price': (number(price.group(1)) or 0) if price else 0,
    }


def read_lines(text: str) -> list[dict[str, Any]]:
    """Every line of the text that names an item and how many of it."""
    found = []
    for line in str(text or '').splitlines():
        if not line.strip() or _NOT_AN_ITEM.search(line) or _ANY_DATE.search(line):
            continue
        row = _table_row(line) or _labelled_line(line) or _counted_line(line)
        if row and row['quantity'] > 0 and (row['sku'] or row['description']):
            found.append(row)
    return found


def _first(pattern: re.Pattern[str], text: str) -> str:
    found = pattern.search(text)
    return found.group(1).strip() if found else ''


def _currency(text: str) -> str:
    found = _CURRENCY.search(text)
    if found:
        return found.group(1)
    return next((code for symbol, code in _SYMBOLS.items() if symbol in text), '')


def _sender(text: str, known: str) -> str:
    """Who the text is from: a "From:" line, or the name we expect when it is there."""
    for line in text.splitlines():
        found = _FROM.match(line)
        if found:
            return _ADDRESS.sub(' ', found.group(1)).strip()
    return known if known and known.lower() in text.lower() else ''


def _confidence(lines: list[dict[str, Any]]) -> str:
    if not lines:
        return 'low'
    return 'high' if all(line['sku'] and line['unit_price'] for line in lines) else 'medium'


def _pasted(facts: dict[str, Any]) -> str:
    return str(facts.get('text') or '')


# --- feature 17: supplier quote ---------------------------------------------------


def _no_quote(reasoning: str) -> dict[str, Any]:
    return {
        'is_quote': False,
        'supplier_name': '',
        'quote_number': '',
        'quote_date': '',
        'valid_until': '',
        'currency': '',
        'lines': [],
        'reasoning': reasoning,
        'confidence': 'low',
    }


def quote_read(facts: dict[str, Any]) -> dict[str, Any]:
    """The lines of a quote: from the sample PDF, or from pasted text by simple rules."""
    if facts.get('_files'):
        known = fixtures.QUOTES.get(_digest(facts))
        if known is None:
            return _no_quote(UNKNOWN_FILE)
        return {**known, 'reasoning': f'{known["reasoning"]} {MOCK_NOTE}'}
    text = _pasted(facts)
    lines = read_lines(text)
    if not lines:
        return _no_quote(
            'No line with an item and a quantity was found. The mock backend reads '
            f'simple tables and lines such as "10 x ABC-123 Blue widget @ 0.12". {MOCK_NOTE}'
        )
    valid = _first(_VALID, text)
    dated = _first(_DATED, text) or next(
        (day for day in _ANY_DATE.findall(text) if day != valid), ''
    )
    supplier = facts.get('supplier') or {}
    priced = sum(1 for line in lines if line['unit_price'])
    return {
        'is_quote': True,
        'supplier_name': _sender(text, str(supplier.get('name') or '')),
        'quote_number': _first(_QUOTE_NUMBER, text),
        'quote_date': dated,
        'valid_until': valid,
        'currency': _currency(text),
        'lines': lines,
        'reasoning': (
            f'Read {len(lines)} lines with an item and a quantity, {priced} of them '
            f'with a unit price. {MOCK_NOTE}'
        ),
        'confidence': _confidence(lines),
    }


# --- feature 18: customer order ---------------------------------------------------


def _no_order(reasoning: str) -> dict[str, Any]:
    return {
        'is_order': False,
        'customer_name': '',
        'customer_reference': '',
        'wanted_by': '',
        'currency': '',
        'lines': [],
        'reasoning': reasoning,
        'confidence': 'low',
    }


def order_read(facts: dict[str, Any]) -> dict[str, Any]:
    """What a customer asks for: from pasted text by simple rules."""
    if facts.get('_files'):
        known = fixtures.ORDERS.get(_digest(facts))
        if known is None:
            return _no_order(UNKNOWN_FILE)
        return {**known, 'reasoning': f'{known["reasoning"]} {MOCK_NOTE}'}
    text = _pasted(facts)
    lines = read_lines(text)
    if not lines:
        return _no_order(
            'No line with an item and a quantity was found. The mock backend reads '
            f'lines such as "5 x Blue widget" and simple tables. {MOCK_NOTE}'
        )
    customer = facts.get('customer') or {}
    return {
        'is_order': True,
        'customer_name': _sender(text, str(customer.get('name') or '')),
        'customer_reference': _first(_ORDER_NUMBER, text),
        'wanted_by': _first(_WANTED, text),
        'currency': _currency(text),
        'lines': [
            {
                'item': line['description'] or line['sku'],
                'part_number': line['sku'],
                'quantity': line['quantity'],
                'unit_price': line['unit_price'],
            }
            for line in lines
        ],
        'reasoning': f'Read {len(lines)} lines with an item and a quantity. {MOCK_NOTE}',
        'confidence': 'medium',
    }


# --- feature 21: packing slip or invoice -------------------------------------------

_SLIP_NUMBER = re.compile(
    r'\b(?:packing\s+slip|delivery\s+note|slip|invoice|shipment)' + _LABEL + _REF, re.IGNORECASE
)
_BATCH = re.compile(
    r'[\s|;,(-]*\b(?:batch|lot)\s*(?:code|no\.?|number)?\s*[:#]?\s*'
    r'([A-Za-z0-9][A-Za-z0-9._/-]*)\)?',
    re.IGNORECASE,
)
# A line that says an item did not come.
_NOT_SHIPPED = re.compile(
    r'\b(back\s*-?\s*order(?:ed)?|not\s+shipped|to\s+follow)\b', re.IGNORECASE
)


def _no_delivery(reasoning: str) -> dict[str, Any]:
    return {
        'is_delivery': False,
        'supplier_name': '',
        'order_reference': '',
        'document_number': '',
        'document_date': '',
        'lines': [],
        'reasoning': reasoning,
        'confidence': 'low',
    }


def slip_lines(text: str) -> tuple[list[dict[str, Any]], int]:
    """(the items a slip says were delivered, how many lines say an item did not come)."""
    found, held = [], 0
    for line in str(text or '').splitlines():
        if _NOT_SHIPPED.search(line):
            held += 1 if read_lines(_NOT_SHIPPED.sub('', line)) else 0
            continue
        batch = _BATCH.search(line)
        rows = read_lines(_BATCH.sub('', line) if batch else line)
        if rows:
            row = rows[0]
            found.append(
                {
                    'sku': row['sku'],
                    'mpn': row['mpn'],
                    'description': row['description'],
                    'quantity': row['quantity'],
                    'batch': batch.group(1) if batch else '',
                }
            )
    return found, held


def slip_read(facts: dict[str, Any]) -> dict[str, Any]:
    """What a packing slip says was delivered: from pasted text by simple rules."""
    if facts.get('_files'):
        known = fixtures.SLIPS.get(_digest(facts))
        if known is None:
            return _no_delivery(UNKNOWN_FILE)
        return {**known, 'reasoning': f'{known["reasoning"]} {MOCK_NOTE}'}
    text = _pasted(facts)
    lines, held = slip_lines(text)
    if not lines:
        return _no_delivery(
            'No line with an item and a quantity was found. The mock backend reads '
            f'simple tables and lines such as "10 x ABC-123 Blue widget". {MOCK_NOTE}'
        )
    order = facts.get('order') or {}
    coded = sum(1 for line in lines if line['sku'])
    left = f' Left out, because the slip marks them as not shipped: {held}.' if held else ''
    return {
        'is_delivery': True,
        'supplier_name': _sender(text, str(order.get('supplier') or '')),
        'order_reference': _first(_ORDER_NUMBER, text),
        'document_number': _first(_SLIP_NUMBER, text),
        'document_date': _first(_DATED, text) or next(iter(_ANY_DATE.findall(text)), ''),
        'lines': lines,
        'reasoning': (
            f'Read {len(lines)} lines with an item and a quantity, {coded} of them '
            f'with a code.{left} {MOCK_NOTE}'
        ),
        'confidence': 'high' if coded == len(lines) else 'medium',
    }


# --- feature 19: where an order stands ---------------------------------------------

_BY_KIND = {
    'overdue': {
        'purchase': 'Ask the supplier for a new delivery date.',
        'sales': 'Tell the customer about the delay, and ship what is ready.',
        'return': 'Ask the customer whether the items are still coming, or close the order.',
    },
    'due_soon': {
        'purchase': 'Check with the supplier that the delivery is on its way.',
        'sales': 'Get the shipment ready now.',
        'return': 'Decide the open lines before the date.',
    },
    'draft_old': {
        'purchase': 'Place the order with the supplier, or cancel it.',
        'sales': 'Issue the order, or cancel it.',
        'return': 'Issue the order, or cancel it.',
    },
    'ready_to_complete': {
        'purchase': 'Mark the order as complete.',
        'sales': 'Mark the order as complete.',
        'return': 'Mark the order as complete.',
    },
}

_STATUS = {
    'on_hold': 'Find out why it is on hold, and take it off hold when that is settled.',
    'empty': 'Add the lines, or cancel the order.',
    'no_date': 'Set a target date, so that a delay shows up.',
    'line_late': 'Chase this line with the supplier.',
    'line_open': 'Nothing to do yet: it is still to come.',
    'line_short': 'Order or build the missing quantity, or tell the customer.',
    'line_unallocated': 'Allocate the stock, so that no other order takes it.',
    'line_ready': 'It can be shipped.',
    'shipment_waiting': 'Complete the shipment once it has left.',
    'item_awaited': 'Receive the item when it arrives.',
    'outcome_open': 'Decide what happens with the item: repair, replace, refund or reject.',
}


def _step(code: str, kind: str) -> str:
    """What to do about one point, for this kind of order."""
    if code in _BY_KIND:
        return _BY_KIND[code].get(kind, '')
    return _STATUS.get(code, '')


def order_status_notes(facts: dict[str, Any]) -> dict[str, Any]:
    """The next step for each point of an order, and one paragraph on the whole."""
    found = [item for item in (facts.get('findings') or []) if isinstance(item, dict)]
    order = facts.get('order') or {}
    kind = str(order.get('kind') or '')
    if not found:
        return {'summary': f'Nothing about this order needs attention. {MOCK_NOTE}', 'notes': []}
    notes = []
    for item in found:
        codes = [str(code) for code in item.get('codes') or []]
        note = next((step for code in codes if (step := _step(code, kind))), '')
        if note:
            notes.append({'key': str(item.get('key') or ''), 'note': note})
    first = found[0]
    headline = str(order.get('headline') or '').strip()
    step = notes[0]['note'] if notes and notes[0]['key'] == str(first.get('key') or '') else ''
    summary = ' '.join(
        piece for piece in (headline, str(first.get('statement') or ''), step, MOCK_NOTE) if piece
    )
    return {'summary': summary, 'notes': notes}


# --- feature 20: return order triage -----------------------------------------------

# (reason, words that point to it). The first group with a hit wins.
_REASONS = (
    (
        'not_needed',
        (
            'no longer',
            'not needed',
            'changed mind',
            'changed their mind',
            'ordered by mistake',
            'ordered too many',
            'surplus',
            'cancel',
        ),
    ),
    (
        'wrong_item',
        ('wrong', 'incorrect', 'not what', 'different from', 'mix-up', 'mixed up', 'instead of'),
    ),
    (
        'damaged',
        ('damaged', 'dented', 'crushed', 'scratched', 'cracked', 'bent', 'transit', 'transport'),
    ),
    (
        'defective',
        (
            'smoke',
            'burn',
            'dead',
            'broken',
            'fault',
            'defect',
            'fail',
            'not work',
            "n't work",
            'stopped',
            'noise',
            'overheat',
            'no power',
            'doa',
        ),
    ),
)
_REJECT = ('misuse', 'out of warranty', 'warranty expired', 'warranty has ended', 'customer fault')


def _verdict(line: dict[str, Any], order_words: str) -> dict[str, str]:
    own = str(line.get('notes') or '').lower()
    key = str(line.get('key') or '')
    places = (
        ('The notes on the line say', own),
        ('The description of the order says', order_words),
    )
    for source, text in places:
        if not text.strip():
            continue
        refused = next((word for word in _REJECT if word in text), '')
        if refused:
            return {
                'key': key,
                'reason': 'defective',
                'outcome': 'reject',
                'reasoning': f'{source} "{refused}".',
            }
        for reason, hints in _REASONS:
            hit = next((word for word in hints if word in text), '')
            if not hit:
                continue
            if reason == 'defective':
                outcome = 'repair' if line.get('serial') else 'replace'
            elif reason == 'not_needed':
                outcome = 'refund'
            else:
                outcome = 'replace'
            return {
                'key': key,
                'reason': reason,
                'outcome': outcome,
                'reasoning': f'{source} "{hit}".',
            }
    return {
        'key': key,
        'reason': 'unclear',
        'outcome': 'undecided',
        'reasoning': 'Neither the line nor the order says why the item came back.',
    }


def return_triage(facts: dict[str, Any]) -> dict[str, Any]:
    """Sort the lines of a return order by the words in their notes."""
    lines = [line for line in (facts.get('lines') or []) if isinstance(line, dict)]
    order = facts.get('order') or {}
    order_words = str(order.get('description') or '').lower()
    verdicts = [_verdict(line, order_words) for line in lines]
    clear = sum(1 for verdict in verdicts if verdict['outcome'] != 'undecided')
    if not verdicts:
        summary, confidence = 'There is no line to sort.', 'low'
    elif clear == len(verdicts):
        summary, confidence = 'The notes give a reason for every line.', 'high'
    elif clear:
        summary = 'The notes give a reason for some lines. The others need a person to ask.'
        confidence = 'medium'
    else:
        summary, confidence = 'The notes do not say why the items came back.', 'low'
    return {'lines': verdicts, 'summary': f'{summary} {MOCK_NOTE}', 'confidence': confidence}
