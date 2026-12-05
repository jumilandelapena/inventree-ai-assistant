"""Feature 18: read a customer's message and suggest a sales order from it.

The model reads the message and lists what the customer asks for. The plugin
looks each line up among the parts that are sold: by part number, then by the
exact name. Only such a match goes on the suggested order. For a line that
only resembles a part, the closest part is named, and a person decides.
"""

from __future__ import annotations

from typing import Any

from .. import (
    advice,
    compat,
    embeddings,
    index,
    matching,
    orders,
    proposals,
    queries,
    records,
    text,
)
from ..forecast import HIGH, LOW, MEDIUM, n
from . import INPUT_TEXT, VIEW_ADVICE, Feature, reading
from .advising import finding, result
from .supplier_quote import as_day, basis, check_words, currency_of

MAX_LINES = proposals.MAX_ORDER_LINES
ORDER_DESCRIPTION = 'From a customer message, read by the AI assistant'
# How much of a customer's wording a part must hold to be named as "the closest".
CLOSE_ENOUGH = 0.6

RULES = [
    'A line goes on the order when the part number the customer gives is one of your '
    'internal part numbers, or when what they call the item is the exact name of a part '
    'you sell. Case and punctuation are ignored.',
    'For any other line the text search names the closest part. It is not put on the '
    'order: a person decides whether it is what the customer means.',
]


def may_sell(user: Any) -> bool:
    """Reading an order ends in a sales order, so that is the right to hold."""
    return advice.can_view(user, 'company') and compat.user_can(
        user, records.model_class('salesorder'), 'add'
    )


def is_customer(company: Any) -> bool:
    """Only a customer sends orders."""
    return bool(company.is_customer)


class _Closest:
    """Finds the part whose text is closest to a customer's wording, when asked."""

    def __init__(self, sold: list[matching.Item]) -> None:
        self._sold = [item.part_id for item in sold]
        self._index: Any = None

    def find(self, wording: str) -> int | None:
        """The id of the closest part that is sold, or ``None`` when none is close."""
        if not wording.strip() or not self._sold:
            return None
        if self._index is None:
            # Built on the first line that needs it: most orders never do.
            self._index = index.part_index()
        hits = self._index.lookup(
            embeddings.embed_text(wording), limit=1, minimum=CLOSE_ENOUGH, only=self._sold
        )
        return hits[0][0] if hits else None


def _figures(answer: Any, currency: str) -> list[list[str]]:
    pairs = [
        ('From', text.one_line(answer.customer_name, 100)),
        ('Their reference', text.one_line(answer.customer_reference, 64)),
        ('Wanted by', d.isoformat() if (d := as_day(answer.wanted_by)) else ''),
        ('Currency', currency),
    ]
    return [[label, value] for label, value in pairs if value]


def run(ctx: Any) -> dict[str, Any]:
    """Read the message, match its lines, and suggest the sales order."""
    customer = ctx.instance
    user = ctx.job.user
    document = reading.load(ctx)
    answer = ctx.ask(
        'order_read',
        {
            'customer': {'name': customer.name},
            'document': document.facts(),
            'text': document.text,
        },
        files=document.files,
    ).data
    said = text.one_line(answer.reasoning, 400)
    if not answer.is_order or not answer.lines:
        return result(
            headline=(
                'This does not look like an order.'
                if not answer.is_order
                else 'No item with a quantity was found in this message.'
            ),
            summary=said,
            findings=[],
            found=0,
            checked=0,
        )

    on = queries.today()
    currency, refused = currency_of(answer.currency)
    reference = text.one_line(answer.customer_reference, proposals.REFERENCE_LIMIT)
    sold = orders.sold_items()
    closest = _Closest(sold)
    stock = advice.stock_by_part() if advice.can_view(user, 'stockitem') else None

    order_lines: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    on_order: set[int] = set()
    left_out = 0
    read = list(answer.lines)[:MAX_LINES]
    names: dict[int, str] = {}

    for position, line in enumerate(read):
        wording = text.one_line(line.item, 200)
        number = text.one_line(line.part_number, 100)
        quantity = max(float(line.quantity or 0), 0)
        price = 0 if refused else max(float(line.unit_price or 0), 0)
        match = matching.match_order_line(wording, number, sold)
        doubts = (
            matching.doubts(document.text, quantity=quantity, price=price, codes=[number])
            if document.pasted
            else []
        )
        title = match.part_name or wording or number or f'Line {position + 1}'
        link = ('part', match.part_id) if match.part_id else None
        figures = [
            ('They wrote', wording if match.part_id else ''),
            ('Part number', number),
            ('Quantity', n(quantity) if quantity else ''),
            ('Unit price', text.money(price, currency) if price else ''),
        ]
        level = HIGH
        if not quantity:
            reason = 'The message states no quantity for this item. It was left out.'
            left_out += 1
        elif match.state == matching.AMBIGUOUS:
            reason = (
                f'Several parts match by {match.how}: {", ".join(match.rivals)}. '
                'It was left out, because the plugin cannot tell which one is meant.'
            )
            left_out += 1
        elif match.state == matching.MATCHED and match.part_id in on_order:
            reason = 'The same part is on an earlier line. This line was left out.'
            left_out += 1
        elif match.state == matching.MATCHED:
            on_order.add(match.part_id)
            entry: dict[str, Any] = {
                'part': match.part_id,
                'quantity': quantity,
                'note': text.one_line(f'The customer wrote: {wording}', proposals.NOTE_LIMIT),
            }
            if price:
                entry['price'] = price
            order_lines.append(entry)
            level = MEDIUM if doubts else LOW
            reason = f'Found by its {match.how}. It is on the suggested order.'
            if stock is not None:
                have = stock.get(match.part_id, 0)
                figures.append(('In stock', n(have)))
                if have < quantity:
                    level = MEDIUM
                    reason += f' Only {n(have)} in stock.'
            reason += check_words(doubts)
        else:
            left_out += 1
            near = closest.find(f'{wording} {number}')
            if near is None:
                reason = 'Nothing among the parts you sell matches this. It was left out.'
            else:
                if near not in names:
                    names.update(orders.part_names([near]))
                link = ('part', near)
                reason = (
                    f'No part you sell has exactly this name. The closest is '
                    f'{names.get(near, "a part")}. If that is what the customer means, add '
                    'it to the draft order by hand. It was left out.'
                )
        lines.append(
            finding(
                key=f'line-{position}',
                level=level,
                title=title,
                reason=reason,
                link=link,
                figures=figures,
            )
        )

    extra = []
    wanted = as_day(answer.wanted_by)
    if wanted is not None and wanted < on:
        extra.append(
            finding(
                key='date',
                level=MEDIUM,
                title='The date has passed',
                reason=(
                    f'The customer asks for the goods by {wanted.isoformat()}, which is in '
                    'the past. No target date is set on the suggested order.'
                ),
            )
        )
        wanted = None
    if refused:
        extra.append(
            finding(
                key='currency',
                level=MEDIUM,
                title='Prices left out',
                reason=(
                    f'The message names prices in {refused}, a currency this InvenTree is '
                    'not set up for. The lines are suggested without prices.'
                ),
            )
        )
    if len(answer.lines) > MAX_LINES:
        extra.append(
            finding(
                key='cut',
                level=HIGH,
                title='A long order',
                reason=(
                    f'The message has {len(answer.lines)} lines. Only the first {MAX_LINES} '
                    'were looked at.'
                ),
            )
        )

    kept = []
    if order_lines:
        payload: dict[str, Any] = {'lines': order_lines, 'description': ORDER_DESCRIPTION}
        if reference:
            payload['reference'] = reference
        if wanted is not None:
            payload['target_date'] = wanted.isoformat()
        if currency:
            payload['currency'] = currency
        count = 'One item' if len(order_lines) == 1 else f'{len(order_lines)} items'
        missing = ''
        if left_out:
            verb = 'is' if left_out == 1 else 'are'
            missing = f' {left_out} could not be matched and {verb} not on it.'
        proposal = proposals.create(
            job=ctx.job,
            kind='sales_order.create',
            model_id=customer.pk,
            title=(
                f'Sales order for {customer.name}'
                + (f' (their reference {reference})' if reference else '')
            ),
            summary=(
                f'{count} of the message were found among the parts you sell.{missing} '
                'Approving creates a draft sales order. It is not issued.'
            ),
            confidence=answer.confidence,
            payload=payload,
        )
        kept.append(proposal.pk)
    # A new reading replaces the open suggestion of the one before.
    proposals.retire_others(ctx.job, 'sales_order.create', customer.pk, kept)

    total = len(read)
    pieces = []
    if order_lines:
        pieces.append(f'{len(order_lines)} on the suggested order')
    if left_out:
        pieces.append(f'{left_out} left out')
    count = '1 item' if total == 1 else f'{total} items'
    findings = [*extra, *lines]
    return result(
        headline=f'The message asks for {count}: {", ".join(pieces)}.',
        summary=said,
        findings=findings,
        found=len(findings),
        checked=total,
        basis=basis(document, RULES),
        left_out=(
            []
            if stock is not None
            else ['Stock levels, because you may not view stock: no line is checked against it.']
        ),
        figures=_figures(answer, currency),
        proposals=kept,
    )


FEATURE = Feature(
    key='customer_order',
    title='Message to sales order',
    description=(
        'Reads an order a customer sent by email and suggests a draft sales order. '
        'Only items that match a part you sell are put on it.'
    ),
    setting='FEATURE_CUSTOMER_ORDER',
    model_type='company',
    permission='add',
    run=run,
    view=VIEW_ADVICE,
    action='Read',
    clean_params=reading.clean_source,
    input=INPUT_TEXT,
    accept='.pdf',
    hint='Paste the message here: the email or the order as the customer wrote it.',
    applies=is_customer,
    allowed=may_sell,
)
