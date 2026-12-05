"""Feature 17: read a supplier's quote and suggest a purchase order from it.

The model reads the document and lists its lines. Which record a line means
is decided by :mod:`inventree_ai.matching`, with exact rules. A line the
supplier already sells us goes on a suggested purchase order. Any other line
becomes a suggested supplier part first (with a new part, if the catalogue
has none), so that nothing unknown ends up on an order unseen.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .. import advice, compat, matching, orders, proposals, queries, records, text
from ..forecast import HIGH, LOW, MEDIUM, days, n
from . import INPUT_TEXT, VIEW_ADVICE, Feature, reading
from .advising import finding, result

# Lines of one document that are looked at. A longer one is cut, and says so.
MAX_LINES = proposals.MAX_ORDER_LINES
ORDER_DESCRIPTION = 'From a supplier quote, read by the AI assistant'


def may_order(user: Any) -> bool:
    """Reading a quote ends in a purchase order, so that is the right to hold."""
    return advice.can_view(user, 'company') and compat.user_can(
        user, records.model_class('purchaseorder'), 'add'
    )


def is_supplier(company: Any) -> bool:
    """Only a supplier sends quotes."""
    return bool(company.is_supplier)


def as_day(value: str) -> date | None:
    """A date the model wrote as YYYY-MM-DD, or ``None`` when it is anything else."""
    try:
        return date.fromisoformat(str(value or '').strip())
    except ValueError:
        return None


def same_company(named: str, known: str) -> bool:
    """Could two company names mean the same company? "Acme" and "ACME Ltd." do."""
    a, b = matching.code(named), matching.code(known)
    return not a or not b or a in b or b in a


def currency_of(stated: str) -> tuple[str, str]:
    """(the currency to use, the currency that was refused).

    A currency this InvenTree is not set up for cannot be put on an order.
    """
    code = str(stated or '').strip().upper()
    known = compat.currency_codes()
    if code and known and code not in known:
        return '', code
    return (code if len(code) == 3 else ''), ''


def check_words(doubts: list[str]) -> str:
    """The sentence that asks a person to compare a line with the document."""
    return f' Check it against the document: {"; ".join(doubts)}.' if doubts else ''


def basis(document: reading.Document, rules: list[str]) -> list[str]:
    """How the lines were read and matched, for the person who wants to check."""
    checked = (
        'Every quantity, price and code was looked up in the pasted text. A line with '
        'one that is not there is marked "Check".'
        if document.pasted
        else 'A PDF cannot be searched this way. Compare quantities and prices with the '
        'document before you approve.'
    )
    return [
        'The model read the lines of the document. Which record a line means was decided '
        'by the plugin, with exact rules.',
        *rules,
        checked,
        'Prices are per unit, as written. Totals, taxes and shipping are not read.',
    ]


RULES = [
    'A line goes on the order when its order code, or its manufacturer part number, is '
    'the same as that of a supplier part of this supplier. Case and punctuation are '
    'ignored.',
    'Any other line is looked up in the catalogue by manufacturer part number, internal '
    'part number and exact name. Found or not, it is suggested as a new supplier part '
    'first, and never put on an order unseen.',
]


def _warnings(answer: Any, supplier: Any, refused: str, on: date) -> list[dict[str, Any]]:
    """What is worth knowing about the quote as a whole before anything is approved."""
    found = []
    named = text.one_line(answer.supplier_name, 100)
    if not same_company(named, supplier.name):
        found.append(
            finding(
                key='supplier',
                level=HIGH,
                title='Another supplier?',
                reason=(
                    f'The quote names "{named}" as its supplier, and this is the page of '
                    f'{supplier.name}. Check that it is the right company before you approve.'
                ),
            )
        )
    valid = as_day(answer.valid_until)
    if valid is not None and valid < on:
        found.append(
            finding(
                key='expired',
                level=MEDIUM,
                title='The quote has run out',
                reason=(
                    f'The prices were valid until {valid.isoformat()}, '
                    f'{days((on - valid).days)} ago. Ask for a new quote before ordering.'
                ),
            )
        )
    if refused:
        found.append(
            finding(
                key='currency',
                level=MEDIUM,
                title='Prices left out',
                reason=(
                    f'The quote is in {refused}, a currency this InvenTree is not set up '
                    'for. The lines are suggested without prices.'
                ),
            )
        )
    return found


def _figures(answer: Any, currency: str) -> list[list[str]]:
    pairs = [
        ('Quote', text.one_line(answer.quote_number, 64)),
        ('From', text.one_line(answer.supplier_name, 100)),
        ('Date', d.isoformat() if (d := as_day(answer.quote_date)) else ''),
        ('Valid until', d.isoformat() if (d := as_day(answer.valid_until)) else ''),
        ('Currency', currency or 'not stated'),
    ]
    return [[label, value] for label, value in pairs if value]


def run(ctx: Any) -> dict[str, Any]:
    """Read the quote, match its lines, and suggest the order and the new supplier parts."""
    supplier = ctx.instance
    document = reading.load(ctx)
    answer = ctx.ask(
        'quote_read',
        {
            'supplier': {'name': supplier.name},
            'document': document.facts(),
            'text': document.text,
        },
        files=document.files,
    ).data
    said = text.one_line(answer.reasoning, 400)
    if not answer.is_quote or not answer.lines:
        return result(
            headline=(
                'This does not look like a quote.'
                if not answer.is_quote
                else 'No item with a quantity was found in this quote.'
            ),
            summary=said,
            findings=[],
            found=0,
            checked=0,
        )

    on = queries.today()
    currency, refused = currency_of(answer.currency)
    number = text.one_line(answer.quote_number, proposals.REFERENCE_LIMIT)
    sources, items = orders.sources(supplier), orders.bought_items()

    order_lines: list[dict[str, Any]] = []
    new_items: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    on_order: set[int] = set()
    new_codes: set[str] = set()
    left_out = 0
    read = list(answer.lines)[:MAX_LINES]

    for index, line in enumerate(read):
        sku, mpn = text.one_line(line.sku, 100), text.one_line(line.mpn, 100)
        words = text.one_line(line.description, proposals.DESCRIPTION_LIMIT)
        quantity = max(float(line.quantity or 0), 0)
        price = 0 if refused else max(float(line.unit_price or 0), 0)
        match = matching.match_quote_line(sku, mpn, words, sources, items)
        doubts = (
            matching.doubts(document.text, quantity=quantity, price=price, codes=[sku, mpn])
            if document.pasted
            else []
        )
        order_code = sku or mpn
        title = match.part_name or words or order_code or f'Line {index + 1}'
        link = ('part', match.part_id) if match.part_id else None
        level = HIGH
        if not quantity:
            reason = 'The quote states no quantity for this line. It was left out.'
            left_out += 1
        elif match.state == matching.AMBIGUOUS:
            reason = (
                f'Several parts match by {match.how}: {", ".join(match.rivals)}. '
                'It was left out, because the plugin cannot tell which one is meant.'
            )
            left_out += 1
        elif match.state == matching.LISTED and match.supplier_part in on_order:
            reason = 'The same supplier part is on an earlier line. This line was left out.'
            left_out += 1
        elif match.state == matching.LISTED:
            on_order.add(match.supplier_part)
            entry: dict[str, Any] = {
                'supplier_part': match.supplier_part,
                'quantity': quantity,
                'note': text.one_line(f'Quote line: {words or order_code}', proposals.NOTE_LIMIT),
            }
            if price:
                entry['price'] = price
            order_lines.append(entry)
            level = MEDIUM if doubts else LOW
            reason = f'Found by its {match.how}. It is on the suggested order.'
            reason += check_words(doubts)
        elif not order_code or matching.code(order_code) in new_codes:
            reason = (
                'The line has no order code of its own, so no supplier part can be '
                'suggested for it. It was left out.'
            )
            left_out += 1
        else:
            new_codes.add(matching.code(order_code))
            known = match.state == matching.KNOWN
            reason = (
                f'This is {match.part_name} in the catalogue, found by its {match.how}. '
                f'{supplier.name} is not set as a supplier of it yet.'
                if known
                else 'Nothing in the catalogue matches this line.'
            )
            reason += ' It is in the suggestion of new supplier parts below.'
            reason += check_words(doubts)
            new_items.append(
                {
                    'sku': order_code,
                    'mpn': mpn if mpn != order_code else '',
                    'description': words,
                    'part': match.part_id if known else 0,
                    'name': '' if known else (words or order_code)[:100],
                    'note': (
                        f'Found in the catalogue by its {match.how}.'
                        if known
                        else 'No part in the catalogue matches. Approving creates the part too.'
                    ),
                }
            )
        lines.append(
            finding(
                key=f'line-{index}',
                level=level,
                title=title,
                reason=reason,
                link=link,
                figures=[
                    ('Order code', sku),
                    ('Maker no.', mpn),
                    ('Quantity', n(quantity) if quantity else ''),
                    ('Unit price', text.money(price, currency) if price else ''),
                ],
            )
        )

    made, kept_orders, kept_parts = [], [], []
    label = f'quote {number}' if number else 'this quote'
    if order_lines:
        payload: dict[str, Any] = {
            'lines': order_lines,
            'description': text.one_line(
                f'{ORDER_DESCRIPTION} ({number})' if number else ORDER_DESCRIPTION,
                proposals.DESCRIPTION_LIMIT,
            ),
        }
        if number:
            payload['reference'] = number
        if currency:
            payload['currency'] = currency
        count = 'One line' if len(order_lines) == 1 else f'{len(order_lines)} lines'
        proposal = proposals.create(
            job=ctx.job,
            kind='purchase_order.create',
            model_id=supplier.pk,
            title=f'Purchase order from {label}',
            summary=(
                f'{count} of the quote can be ordered as they are. Approving creates a '
                'draft purchase order with the quoted prices. It is not placed.'
            ),
            confidence=answer.confidence,
            payload=payload,
        )
        kept_orders.append(proposal.pk)
    if new_items:
        proposal = proposals.create(
            job=ctx.job,
            kind='supplier_part.create',
            model_id=supplier.pk,
            title=f'New supplier parts from {label}',
            summary=(
                f'{supplier.name} does not sell you these yet. Approving adds them to the '
                'catalogue. Then read the quote again to put them on the order.'
            ),
            confidence=answer.confidence,
            payload={'items': new_items},
        )
        kept_parts.append(proposal.pk)
    # A new reading replaces the open suggestions of the one before.
    proposals.retire_others(ctx.job, 'purchase_order.create', supplier.pk, kept_orders)
    proposals.retire_others(ctx.job, 'supplier_part.create', supplier.pk, kept_parts)
    made = kept_orders + kept_parts

    total = len(read)
    pieces = []
    if order_lines:
        pieces.append(f'{len(order_lines)} on the suggested order')
    if new_items:
        pieces.append(f'{len(new_items)} that this supplier does not sell you yet')
    if left_out:
        pieces.append(f'{left_out} left out')
    count = '1 line' if total == 1 else f'{total} lines'
    headline = f'{label[0].upper()}{label[1:]} has {count}: {", ".join(pieces)}.'
    cut = []
    if len(answer.lines) > MAX_LINES:
        cut.append(
            finding(
                key='cut',
                level=HIGH,
                title='A long quote',
                reason=(
                    f'The quote has {len(answer.lines)} lines. Only the first {MAX_LINES} '
                    'were looked at.'
                ),
            )
        )
    findings = [*_warnings(answer, supplier, refused, on), *cut, *lines]
    return result(
        headline=headline,
        summary=said,
        findings=findings,
        found=len(findings),
        checked=total,
        basis=basis(document, RULES),
        figures=_figures(answer, currency),
        proposals=made,
    )


FEATURE = Feature(
    key='supplier_quote',
    title='Quote to purchase order',
    description=(
        'Reads a quote from this supplier and suggests a draft purchase order. Items the '
        'supplier does not sell you yet are suggested as new supplier parts first.'
    ),
    setting='FEATURE_SUPPLIER_QUOTE',
    model_type='company',
    permission='add',
    run=run,
    view=VIEW_ADVICE,
    action='Read',
    clean_params=reading.clean_source,
    input=INPUT_TEXT,
    accept='.pdf',
    hint='Paste the quote here: the text of the email or of the document.',
    applies=is_supplier,
    allowed=may_order,
)
