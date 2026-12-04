"""Feature 12: which parts need to be ordered, and how much.

The arithmetic is in :func:`inventree_ai.forecast.plan_reorder`. The model
explains the result. Each supplier with a part on the list gets a suggested
purchase order, which a person with the right to add purchase orders can
edit and approve. Approving creates the order as a draft: it is not placed.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .. import advice, compat, forecast, proposals, queries, records
from ..forecast import days, n, rounded
from . import VIEW_PAGE, Feature
from .advising import MAX_LISTED, explain, finding, result, totals, urgent


def may_advise(user: Any) -> bool:
    """Reorder advice reads parts and stock levels."""
    return advice.can_view(user, 'part') and advice.can_view(user, 'stockitem')


def _fact(plan: forecast.Reorder, source: dict[str, Any]) -> dict[str, Any]:
    """One part as the model gets it."""
    fact = {
        'key': plan.key,
        'title': plan.name,
        'level': plan.level,
        'codes': list(plan.codes),
        'statement': plan.reason,
        'in_stock': rounded(plan.on_hand),
        'needed_for_open_orders': rounded(plan.needed),
        'on_order': rounded(plan.on_order),
        'minimum_stock': rounded(plan.minimum),
        'used_in_window': rounded(plan.used),
        'use_per_day': rounded(plan.rate),
        'free_stock_lasts_days': rounded(plan.lasts),
        'delivery_days': plan.lead_days,
        'lead_time_from': 'past orders' if plan.lead_known else 'default',
        'suggested_order': rounded(plan.quantity),
        'supplier': source.get('supplier', ''),
    }
    return {key: value for key, value in fact.items() if value is not None}


def _shown(plan: forecast.Reorder, source: dict[str, Any], note: str) -> dict[str, Any]:
    order = n(plan.quantity)
    if plan.pack != 1:
        word = 'pack' if plan.packs == 1 else 'packs'
        order += f' ({plan.packs} {word} of {n(plan.pack)})'
    delivery = days(plan.lead_days) + ('' if plan.lead_known else ' (default)')
    return finding(
        key=plan.key,
        level=plan.level,
        title=plan.name,
        reason=plan.reason,
        note=note,
        link=('part', plan.part_id),
        figures=[
            ('In stock', n(plan.on_hand)),
            ('Needed', n(plan.needed) if plan.needed else ''),
            ('On order', n(plan.on_order) if plan.on_order else ''),
            ('Minimum', n(plan.minimum) if plan.minimum else ''),
            ('Use a day', n(plan.rate) if plan.rate else ''),
            ('Lasts', days(plan.lasts) if plan.lasts is not None else ''),
            ('Delivery', delivery),
            ('Order', order),
        ],
        tag=source.get('supplier') or 'No supplier',
    )


def _basis(rules: forecast.Policy, history_known: bool) -> list[str]:
    use = (
        f'Use is what left stock in the last {days(rules.window_days)}: built in, shipped '
        'or removed by hand.'
        if history_known
        else 'This InvenTree keeps no stock history the plugin can read, so use is not known.'
    )
    return [
        'Only active parts that are bought are looked at. Templates are skipped.',
        use,
        'A part is listed when its free stock plus what is on order is less than the use '
        'during one delivery time plus a reserve. Free stock is what open build and sales '
        'orders do not need.',
        f'The reserve is the minimum stock of the part, or {days(rules.safety_days)} of use '
        'if that is more.',
        'The delivery time is the usual time that completed orders of the supplier took. '
        f'With fewer than two such orders it is {days(rules.lead_days)}.',
        f'The suggested order covers the delivery time and {days(rules.cover_days)} more, '
        'rounded up to whole packs.',
    ]


def _propose(
    ctx: Any, listed: list[forecast.Reorder], sources: dict[int, dict[str, Any]]
) -> list[int]:
    """One suggested purchase order per supplier, from the parts on the list."""
    by_supplier: dict[int, list[tuple[forecast.Reorder, dict[str, Any]]]] = defaultdict(list)
    for plan in listed:
        source = sources.get(plan.part_id)
        if source:
            by_supplier[source['supplier_id']].append((plan, source))
    made = []
    for supplier_id, rows in by_supplier.items():
        bought = (
            'One part on the list is' if len(rows) == 1 else f'{len(rows)} parts on the list are'
        )
        proposal = proposals.create(
            job=ctx.job,
            kind='purchase_order.create',
            model_id=supplier_id,
            title=f'Purchase order for {rows[0][1]["supplier"]}',
            summary=(
                f'{bought} bought from this supplier. '
                'Approving creates a draft purchase order. It is not placed.'
            ),
            payload={
                'lines': [
                    {
                        'supplier_part': source['supplier_part'],
                        'quantity': plan.packs,
                        'note': plan.reason[: proposals.NOTE_LIMIT],
                    }
                    for plan, source in rows[: proposals.MAX_ORDER_LINES]
                ]
            },
        )
        made.append(proposal.pk)
    proposals.retire_stale(ctx.job, 'purchase_order.create', made)
    return made


def run(ctx: Any) -> dict[str, Any]:
    """Work the advice out, have it explained, and suggest the purchase orders."""
    user = ctx.job.user
    on = queries.today()
    rules = advice.policy()
    data = advice.reorder_data(user, on, rules)
    plans = [plan for supply in data.supplies if (plan := forecast.plan_reorder(supply, rules))]
    plans.sort(key=forecast.reorder_order)
    listed = plans[:MAX_LISTED]
    checked = len(data.supplies)

    facts = {
        'today': on.isoformat(),
        'settings': {
            'use_counted_over_days': rules.window_days,
            'default_delivery_days': rules.lead_days,
            'reserve_days': rules.safety_days,
            'order_covers_days': rules.cover_days,
        },
        'totals': totals(plans, listed, parts_checked=checked),
        'findings': [_fact(plan, data.sources.get(plan.part_id, {})) for plan in listed],
    }
    summary, notes, dropped = explain(ctx, 'reorder_notes', facts)

    can_order = compat.user_can(user, records.model_class('purchaseorder'), 'add')
    # Also with nothing listed: the suggestions of the run before are then retired.
    made = _propose(ctx, listed, data.sources) if can_order else []
    if not plans:
        headline = f'None of the {checked} parts that are bought needs ordering.'
    else:
        now = urgent(plans)
        headline = f'{len(plans)} of {checked} parts need ordering'
        headline += f', {now} of them now.' if now else '.'
    return result(
        headline=headline,
        summary=summary,
        findings=[
            _shown(plan, data.sources.get(plan.part_id, {}), notes.get(plan.key, ''))
            for plan in listed
        ],
        found=len(plans),
        checked=checked,
        basis=_basis(rules, data.history_known),
        left_out=data.left_out,
        dropped=dropped,
        proposals=made,
        can_order=can_order,
    )


FEATURE = Feature(
    key='reorder_advice',
    title='What to order',
    description='Parts that will run short, with a suggested purchase order per supplier.',
    setting='FEATURE_REORDER',
    model_type='',
    access='part',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Check',
    allowed=may_advise,
)
