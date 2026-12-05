"""Feature 21: book a delivery in from its packing slip or invoice.

It lives on the panel of a purchase order that is placed. The model reads the
document and lists what it says was delivered. Which line of the order an item
belongs to is decided by :func:`inventree_ai.matching.match_slip_line`, with
exact rules. What fits goes into one suggestion to receive the items, which a
person approves. An item that is not on the order is never booked in.
"""

from __future__ import annotations

from typing import Any

from .. import compat, matching, orders, proposals, text
from ..forecast import HIGH, LOW, MEDIUM, n
from . import INPUT_TEXT, VIEW_ADVICE, Feature, reading
from .advising import finding, result
from .supplier_quote import as_day, check_words, same_company

# Lines of one document that are looked at. A longer one is cut, and says so.
MAX_LINES = proposals.MAX_ORDER_LINES

RULES = [
    'The model read the lines of the document. Which line of the order an item belongs '
    'to was decided by the plugin, with exact rules.',
    "An item is found by the supplier's order code, then the manufacturer part number, "
    'then your own part number, then the exact name. Case and punctuation are ignored.',
    'An item that is on the order twice goes to the line that is still open. When two '
    'lines are open, it is left out.',
    'The items go to the destination of their line, then of the order, then to the '
    'default location of the part. A line with none of these is left out.',
]


def is_placed(order: Any) -> bool:
    """InvenTree receives items only while an order is placed."""
    return compat.order_status_name('purchase', order.status) == 'placed'


def same_reference(named: str, reference: str) -> bool:
    """Could two order numbers be the same order? "0020" and "PO-0020" could."""
    a, b = matching.code(named), matching.code(reference)
    return not a or not b or a in b or b in a


def _warnings(answer: Any, order: Any) -> list[dict[str, Any]]:
    """What is worth knowing about the document as a whole before anything is approved."""
    found = []
    named = text.one_line(answer.order_reference, 64)
    if not same_reference(named, order.reference):
        found.append(
            finding(
                key='order',
                level=HIGH,
                title='Another order?',
                reason=(
                    f'The document names order "{named}", and this is {order.reference}. '
                    'Check that the delivery belongs here before you approve.'
                ),
            )
        )
    sender = text.one_line(answer.supplier_name, 100)
    supplier = order.supplier.name if order.supplier else ''
    if supplier and not same_company(sender, supplier):
        found.append(
            finding(
                key='supplier',
                level=HIGH,
                title='Another supplier?',
                reason=(
                    f'The document is from "{sender}", and this order is with {supplier}. '
                    'Check that it is the right delivery before you approve.'
                ),
            )
        )
    return found


def _figures(answer: Any, order: Any, untouched: int) -> list[list[str]]:
    pairs = [
        ('Document', text.one_line(answer.document_number, 64)),
        ('From', text.one_line(answer.supplier_name, 100)),
        ('Date', day.isoformat() if (day := as_day(answer.document_date)) else ''),
        ('For order', text.one_line(answer.order_reference, 64)),
        ('Open lines not on it', n(untouched) if untouched else ''),
    ]
    return [[label, value] for label, value in pairs if value]


def run(ctx: Any) -> dict[str, Any]:
    """Read the document, find the line of each item, and suggest what to receive."""
    order = ctx.instance
    document = reading.load(ctx)
    answer = ctx.ask(
        'slip_read',
        {
            'order': {
                'reference': order.reference,
                'supplier': order.supplier.name if order.supplier else '',
            },
            'document': document.facts(),
            'text': document.text,
        },
        files=document.files,
    ).data
    said = text.one_line(answer.reasoning, 400)
    if not answer.is_delivery or not answer.lines:
        proposals.retire_others(ctx.job, 'purchase_order.receive', order.pk, [])
        return result(
            headline=(
                'This does not look like a packing slip or an invoice.'
                if not answer.is_delivery
                else 'No item with a quantity was found in this document.'
            ),
            summary=said,
            findings=[],
            found=0,
            checked=0,
        )

    ordered = orders.ordered_lines(order)
    places = orders.destinations(line.line_id for line in ordered)
    # What is still open on each line, counted down as the document is read.
    still_open = {line.line_id: line.open for line in ordered}
    touched: set[int] = set()
    receive: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    left_out = 0
    read = list(answer.lines)[:MAX_LINES]

    for index, line in enumerate(read):
        sku, mpn = text.one_line(line.sku, 100), text.one_line(line.mpn, 100)
        words = text.one_line(line.description, proposals.DESCRIPTION_LIMIT)
        batch = text.one_line(line.batch, 100)
        quantity = max(float(line.quantity or 0), 0)
        match = matching.match_slip_line(sku, mpn, words, ordered)
        found = match.line
        title = (found.part_name if found else '') or words or sku or mpn or f'Line {index + 1}'
        level = HIGH
        on_order = ''
        if not quantity:
            reason = 'The document states no quantity for this line. It was left out.'
            left_out += 1
        elif match.state == matching.AMBIGUOUS:
            reason = (
                f'Several open lines of the order match by {match.how}: '
                f'{", ".join(match.rivals)}. It was left out, because the plugin cannot '
                'tell which one is meant.'
            )
            left_out += 1
        elif found is None:
            reason = (
                'Nothing on this order matches this line. It was left out: an item that '
                'was not ordered is not booked in here.'
            )
            left_out += 1
        elif found.line_id not in places:
            on_order = f'{n(found.received)} of {n(found.quantity)}'
            reason = (
                f'Found by its {match.how}. No destination is set for the line, the '
                'order or the part, so it was left out. Set one and read the document again.'
            )
            left_out += 1
        else:
            on_order = f'{n(found.received)} of {n(found.quantity)}'
            waiting = still_open[found.line_id]
            doubts = (
                matching.doubts(document.text, quantity=quantity, codes=[sku, mpn, batch])
                if document.pasted
                else []
            )
            reason = f'Found by its {match.how}. It is in the suggestion below.'
            over = ''
            if waiting <= 0:
                over = ' The order shows this line as received in full already.'
            elif quantity > waiting:
                over = (
                    f' The document says {n(quantity)}, and only {n(waiting)} are still '
                    'open on the order.'
                )
            reason += over + check_words(doubts)
            level = MEDIUM if (over or doubts) else LOW
            still_open[found.line_id] = waiting - quantity
            touched.add(found.line_id)
            receive.append(
                {
                    'line': found.line_id,
                    'quantity': quantity,
                    'batch': batch,
                    'note': text.one_line(
                        f'Slip line: {words or sku or mpn}', proposals.NOTE_LIMIT
                    ),
                }
            )
        lines.append(
            finding(
                key=f'line-{index}',
                level=level,
                title=title,
                reason=reason,
                link=('part', found.part_id) if found else None,
                figures=[
                    ('Order code', sku),
                    ('Maker no.', mpn),
                    ('Delivered', n(quantity) if quantity else ''),
                    ('Received so far', on_order),
                    ('Batch', batch),
                ],
            )
        )

    number = text.one_line(answer.document_number, proposals.REFERENCE_LIMIT)
    label = f'document {number}' if number else 'this document'
    made: list[int] = []
    if receive:
        count = 'One line' if len(receive) == 1 else f'{len(receive)} lines'
        proposal = proposals.create(
            job=ctx.job,
            kind='purchase_order.receive',
            model_id=order.pk,
            title=f'Receive items from {label}',
            summary=(
                f'{count} of the document can be booked in. Approving receives these '
                'quantities into stock at the destination of each line. The order is '
                'not marked as complete.'
            ),
            confidence=answer.confidence,
            payload={'lines': receive},
        )
        made.append(proposal.pk)
    # A new reading replaces the open suggestion of the one before.
    proposals.retire_others(ctx.job, 'purchase_order.receive', order.pk, made)

    untouched = sum(1 for line in ordered if line.open > 0 and line.line_id not in touched)
    total = len(read)
    pieces = []
    if receive:
        pieces.append(f'{len(receive)} to receive')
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
                title='A long document',
                reason=(
                    f'The document has {len(answer.lines)} lines. Only the first '
                    f'{MAX_LINES} were looked at.'
                ),
            )
        )
    findings = [*_warnings(answer, order), *cut, *lines]
    checked = (
        'Every quantity, code and batch was looked up in the pasted text. A line with '
        'one that is not there is marked "Check".'
        if document.pasted
        else 'A PDF cannot be searched this way. Compare the quantities with the '
        'document before you approve.'
    )
    return result(
        headline=headline,
        summary=said,
        findings=findings,
        found=len(findings),
        checked=total,
        basis=[*RULES, checked],
        figures=_figures(answer, order, untouched),
        proposals=made,
    )


FEATURE = Feature(
    key='receive_items',
    title='Receive from a packing slip',
    description=(
        'Reads the packing slip or the invoice of a delivery and suggests which lines '
        'of this order to receive, and how many.'
    ),
    setting='FEATURE_RECEIVE',
    model_type='purchaseorder',
    # InvenTree asks for the same right on its own "receive" action.
    permission='add',
    run=run,
    view=VIEW_ADVICE,
    action='Read',
    clean_params=reading.clean_source,
    input=INPUT_TEXT,
    accept='.pdf',
    hint='Paste the packing slip or the invoice here.',
    applies=is_placed,
)
