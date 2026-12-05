"""Feature 20: sort the lines of a return order.

For each returned item that has no outcome yet, the model reads the notes on
the line and says why it came back and what should happen with it. The
verdicts become one proposal. Approving sets the outcome of each line, and a
line can be left out. A line the notes say nothing about gets no verdict.
"""

from __future__ import annotations

from typing import Any

from .. import compat, orders, proposals, text
from ..llm import guard
from . import Feature

MAX_LINES = proposals.MAX_ORDER_LINES
NOTES_LIMIT = 1000

REASONS = {
    'defective': 'The item does not work',
    'damaged': 'The item is damaged',
    'wrong_item': 'It is not what was ordered',
    'not_needed': 'The customer no longer wants it',
}


def is_open(order: Any) -> bool:
    """Outcomes are decided while the return order is open."""
    return compat.order_status_name(orders.RETURN, order.status) in orders.OPEN_RETURN


def _pending(order: Any) -> list[Any]:
    return list(
        order.lines.filter(outcome=orders.PENDING_OUTCOME)
        .select_related('item__part')
        .order_by('pk')[:MAX_LINES]
    )


def _fact(line: Any) -> dict[str, Any]:
    notes, _cut = guard.clip(str(line.notes or ''), NOTES_LIMIT)
    item = line.item
    return {
        'key': f'line-{line.pk}',
        'item': item.part.full_name if item and item.part else '',
        'serial': str(getattr(item, 'serial', '') or ''),
        'received_back': bool(line.received_date),
        'reference': line.reference or '',
        'notes': notes,
    }


def run(ctx: Any) -> dict[str, Any]:
    """Ask for a verdict on each undecided line and store them as one proposal."""
    order = ctx.instance
    lines = _pending(order)
    if not lines:
        message = (
            'Every line of this return order already has an outcome.'
            if order.lines.exists()
            else 'This return order has no lines yet.'
        )
        return {'proposal': None, 'message': message}
    answer = ctx.ask(
        'return_triage',
        {
            'order': {
                'reference': order.reference,
                'description': order.description or '',
                'customer': order.customer.name if order.customer else '',
            },
            'lines': [_fact(line) for line in lines],
        },
    ).data
    verdicts = {verdict.key: verdict for verdict in answer.lines}
    decided = []
    unclear = []
    for line in lines:
        verdict = verdicts.get(f'line-{line.pk}')
        if verdict is None or verdict.outcome == 'undecided' or verdict.reason == 'unclear':
            unclear.append(orders.item_name(line.item))
            continue
        why = text.one_line(verdict.reasoning, 200)
        decided.append(
            {
                'line': line.pk,
                'outcome': verdict.outcome,
                'reason': verdict.reason,
                'note': f'{REASONS[verdict.reason]}. {why}'.strip(),
            }
        )
    said = text.one_line(answer.summary, 300)
    outcome: dict[str, Any] = {
        'reasoning': said,
        'confidence': answer.confidence,
        'proposal': None,
    }
    if not decided:
        proposals.retire_others(ctx.job, 'return_order.triage', order.pk, [])
        outcome['message'] = (
            'The notes do not say why the items came back, so no outcome is suggested. '
            'Write what the customer said on the lines, then try again.'
        )
        return outcome
    left = ''
    if unclear:
        named = ', '.join(unclear[:3]) + (' and more' if len(unclear) > 3 else '')
        left = f' No outcome is suggested for {named}: the notes do not say why it came back.'
    proposal = proposals.create(
        job=ctx.job,
        kind='return_order.triage',
        model_id=order.pk,
        title=f'Outcomes for {order.reference}',
        summary=f'{said}{left}'.strip(),
        confidence=answer.confidence,
        payload={'lines': decided},
    )
    outcome['proposal'] = proposal.pk
    return outcome


FEATURE = Feature(
    key='return_triage',
    title='Sort the returns',
    description=(
        'Reads the notes on each returned item and suggests what to do with it: '
        'repair, replace, refund, return or reject.'
    ),
    setting='FEATURE_RETURN_TRIAGE',
    model_type='returnorder',
    permission='change',
    run=run,
    action='Sort',
    applies=is_open,
)
