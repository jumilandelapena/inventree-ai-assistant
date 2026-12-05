"""Understand a chat message by rules. Pure Python, no Django.

This is the first half of the chat's mock backend. It reads what a person
typed and says what they want (an *intent*) and the pieces a tool needs: the
part they name, a quantity, an order number. :mod:`.scripted` then calls the
tools and writes the answer.

The rules are simple on purpose. They cover the questions the demo and the
tests ask, and anything else falls through to a part search. With a Claude
API key none of this runs: the model decides which tools to call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HELP = 'help'
STATUS = 'status'
HISTORY = 'history'
ORDER = 'order'
DESCRIBE = 'describe'
MOVE = 'move'
REORDER = 'reorder'
WEEK = 'week'
STOCK = 'stock'
QUESTION = 'question'


@dataclass(frozen=True)
class Plan:
    """What a message asks for."""

    intent: str
    # The words that name a part.
    subject: str = ''
    # An order number, as typed.
    reference: str = ''
    quantity: float = 0
    # The supplier named after "from".
    partner: str = ''
    # A new description, or the category to move a part to.
    value: str = ''
    # True when the question asks for a number and not for a list.
    counting: bool = False


_SPACE = re.compile(r'\s+')
_END = ' \t\r\n.!?'
# Straight and curly quotes, and the backtick.
_QUOTES = '"' + "'`" + ''.join(chr(code) for code in (0x201C, 0x201D, 0x2018, 0x2019))

# PO0020, po-20, SO 12, BO0026, RMA-0002.
_REFERENCE = re.compile(r'\b((?:PO|SO|BO|RMA|RO)[-\s]?\d{1,9})\b', re.IGNORECASE)
_HISTORY = re.compile(
    r'\b(history|happened|who (changed|touched|edited)|what changed|changes|audit|log)\b',
    re.IGNORECASE,
)
_GREETING = re.compile(
    r'^(hi|hello|hey|good (morning|afternoon|evening)|help|thanks|thank you)\b'
    r'|\bwhat can you do\b|\bwho are you\b|\bhow do (you|i) (work|use)\b',
    re.IGNORECASE,
)
_DESCRIBE = re.compile(
    r'\b(?:change|set|update|rewrite|make)\s+the\s+description\s+(?:of|for)\s+(.+?)\s+'
    r'(?:to|as|say|read)[:\s]\s*(.+)$',
    re.IGNORECASE | re.DOTALL,
)
_ORDER = re.compile(
    r'\b(?:order|buy|purchase|reorder|get)\s+(?:me\s+|us\s+)?(\d+(?:[.,]\d+)?)\s*'
    r'(?:x|pcs|pieces|pc|units|of)?\s+(?:of\s+)?(?:the\s+)?(.+?)(?:\s+from\s+(.+))?$',
    re.IGNORECASE,
)
_MOVE = re.compile(
    r'\b(?:move|put|file)\s+(.+?)\s+(?:in|into|to|under)\s+(?:the\s+)?(?:category\s+)?(.+)$',
    re.IGNORECASE,
)
_REORDER = re.compile(
    r'\b(what|which|anything)\b.*\b(order|buy|reorder|purchase)\b'
    r'|\brun(ning|s)?\s+(low|out|short)\b|\breorder\b|\bneeds?\s+(re)?ordering\b',
    re.IGNORECASE,
)
_WEEK = re.compile(
    r'\bthis week\b|\bdigest\b|\bwhat needs (my |our )?attention\b'
    r'|\b(what|which|anything|any)\b.*\b(late|overdue|urgent)\b',
    re.IGNORECASE,
)
_STOCK = re.compile(
    r'\bdo we (still )?have\b|\bhave we got\b|\bin stock\b|\bstock (of|for|level)\b'
    r'|\bwhere (is|are|do we keep)\b|\bhow many\b.*\b(left|on hand)\b',
    re.IGNORECASE,
)
_COUNTING = re.compile(
    r'\bhow (many|much)\b|\bcount\b|\btotal\b|\bnumber of\b|\bshare of\b|\baverage\b'
    r'|\bper\b|\bby (category|location|supplier|customer|status|month|year)\b',
    re.IGNORECASE,
)
# A question about groups of records is not about the stock of one part.
_GROUPED = re.compile(
    r'\bper\b|\bby (category|location|supplier|customer|status|month|year)\b'
    r'|\b(parts|orders|items|categories|locations|suppliers)\s+(are|have|with|without|below)\b',
    re.IGNORECASE,
)

# A question with a comparison asks for a list of records, not for one part.
_COMPARING = re.compile(
    r'\b(less than|fewer than|more than|below|above|under|over|at least|at most|'
    r'out of stock|no stock|without|expire[sd]?|expiring)\b',
    re.IGNORECASE,
)

# Words that say what is asked, not which part is meant.
_FILLER = re.compile(
    r'\b(how many|how much|do we still have|do we have|have we got|in stock|stock of|'
    r'stock for|stock level of|stock level|where is|where are|where do we keep|on hand|'
    r'left|there|please|currently|right now|now|can you|could you|tell me|show me|'
    r'what is|what are|what\'s|is|are|of|the|we|our|any|units?|pieces?|pcs)\b',
    re.IGNORECASE,
)


def clean(text: str) -> str:
    """Whitespace collapsed, no quotes or closing punctuation around it."""
    return _SPACE.sub(' ', str(text or '')).strip(_END + _QUOTES).strip()


def subject_of(text: str) -> str:
    """The words of a question that name the part: the rest of the question is dropped."""
    return clean(_FILLER.sub(' ', str(text or '')))


def _number(raw: str) -> float:
    try:
        return float(raw.replace(',', '.'))
    except ValueError:
        return 0


def plan(message: str) -> Plan:
    """What a message asks for. The first rule that fits decides."""
    said = clean(message)
    if not said:
        return Plan(HELP)

    # Read from the message as typed: the new text keeps its own full stop.
    if match := _DESCRIBE.search(_SPACE.sub(' ', str(message)).strip()):
        value = match.group(2).strip().strip(_QUOTES).strip()
        return Plan(DESCRIBE, subject=clean(match.group(1)), value=value)

    if (match := _ORDER.search(said)) and (quantity := _number(match.group(1))) > 0:
        return Plan(
            ORDER,
            subject=clean(match.group(2)),
            quantity=quantity,
            partner=clean(match.group(3) or ''),
        )

    if match := _REFERENCE.search(said):
        intent = HISTORY if _HISTORY.search(said) else STATUS
        return Plan(intent, reference=clean(match.group(1)))

    if match := _MOVE.search(said):
        return Plan(MOVE, subject=clean(match.group(1)), value=clean(match.group(2)))

    if _REORDER.search(said):
        return Plan(REORDER)
    if _WEEK.search(said):
        return Plan(WEEK)
    if _STOCK.search(said) and not _GROUPED.search(said) and not _COMPARING.search(said):
        return Plan(STOCK, subject=subject_of(said))
    if _GREETING.search(said) or len(said) < 3:
        return Plan(HELP)
    return Plan(QUESTION, subject=subject_of(said), counting=bool(_COUNTING.search(said)))
