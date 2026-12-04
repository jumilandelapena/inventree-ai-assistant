"""Feature 13: which build orders are held up, and by what.

It lives in two places: on the AI Advisor page for all open build orders, and
on the panel of one build order. Both use the same arithmetic,
:func:`inventree_ai.forecast.assess_builds`, which hands free stock out in
the order the builds are due.
"""

from __future__ import annotations

from typing import Any

from .. import advice, forecast, queries
from ..forecast import HIGH, LOW, MEDIUM, days, n, rounded
from . import VIEW_ADVICE, VIEW_PAGE, Feature
from .advising import MAX_LISTED, explain, finding, result, totals, urgent

# Lines of one build that are sent to the model and shown under it.
MAX_LINES = 8
_LINE_LEVEL = {'short': HIGH, 'waiting': MEDIUM, 'unallocated': LOW}

BASIS = [
    'Every open build order is looked at: pending, in production and on hold.',
    'A line needs what the build still has to take from stock, minus what is already '
    'set aside for it.',
    'Free stock is what is in stock and not set aside for any build or sales order. It '
    'is handed out in the order the builds are due, so no two builds count on the same '
    'items.',
    'What stock cannot cover is checked against open purchase orders in the same order.',
    'Consumable lines are skipped. Variants and substitutes are not counted, so a line '
    'that allows them may be better off than shown.',
]


def may_view_builds(user: Any) -> bool:
    """The check reads build orders and stock levels."""
    return advice.can_view(user, 'build') and advice.can_view(user, 'stockitem')


def _line_text(line: forecast.LineRisk, flexible: bool) -> str:
    if line.state == 'short':
        text = (
            f'short by {n(line.short - line.on_order)}: {n(line.missing)} missing, '
            f'{n(line.from_stock)} free'
        )
        if line.on_order:
            text += f', {n(line.on_order)} on order'
    elif line.state == 'waiting':
        when = f'due {line.due.isoformat()}' if line.due else 'no date'
        text = f'{n(line.short)} on order, {when}'
        if line.from_stock:
            text += f', {n(line.from_stock)} free'
    else:
        text = f'{n(line.missing)} in stock but not set aside'
    if flexible:
        text += ' (a variant or a substitute may be used)'
    return text


def _fact(risk: forecast.BuildRisk, flexible: set[tuple[int, int]]) -> dict[str, Any]:
    """One build order as the model gets it."""
    return {
        'key': risk.key,
        'title': f'{risk.reference} {risk.title}',
        'level': risk.level,
        'codes': list(risk.codes),
        'statement': risk.reason,
        'target_date': risk.target.isoformat() if risk.target else 'none',
        'days_late': risk.days_late,
        'lines': risk.lines,
        'lines_short': risk.count('short'),
        'lines_waiting': risk.count('waiting'),
        'lines_not_set_aside': risk.count('unallocated'),
        'held_up_by': [
            {
                'part': line.name,
                'state': line.state,
                'missing': rounded(line.missing),
                'free_stock': rounded(line.from_stock),
                'on_order': rounded(line.on_order),
                'still_short': rounded(line.short - line.on_order),
                'due': line.due.isoformat() if line.due else '',
                'variants_or_substitutes_allowed': (risk.build_id, line.part_id) in flexible,
            }
            for line in risk.held[:MAX_LINES]
        ],
    }


def _items(risk: forecast.BuildRisk, flexible: set[tuple[int, int]]) -> list[dict[str, Any]]:
    return [
        {
            'label': line.name,
            'link': {'model': 'part', 'pk': line.part_id},
            'level': _LINE_LEVEL[line.state],
            'text': _line_text(line, (risk.build_id, line.part_id) in flexible),
        }
        for line in risk.held
    ]


def _shown(risk: forecast.BuildRisk, flexible: set[tuple[int, int]], note: str) -> dict[str, Any]:
    target = risk.target.isoformat() if risk.target else 'not set'
    if risk.days_late:
        target += f' ({days(risk.days_late)} ago)'
    return finding(
        key=risk.key,
        level=risk.level,
        title=f'{risk.reference} · {risk.title}',
        reason=risk.reason,
        note=note,
        link=('build', risk.build_id),
        figures=[
            ('Target', target),
            ('Lines', str(risk.lines)),
            ('Short', str(risk.count('short')) if risk.count('short') else ''),
            ('Waiting', str(risk.count('waiting')) if risk.count('waiting') else ''),
        ],
        items=_items(risk, flexible)[:MAX_LINES],
    )


def _assess(user: Any) -> tuple[advice.BuildData, list[forecast.BuildRisk], Any]:
    on = queries.today()
    data = advice.build_data(user)
    return data, forecast.assess_builds(data.jobs, data.free, data.incoming, on), on


def run_all(ctx: Any) -> dict[str, Any]:
    """Every open build order that is held up, the worst first."""
    data, risks, on = _assess(ctx.job.user)
    listed = risks[:MAX_LISTED]
    facts = {
        'today': on.isoformat(),
        'totals': totals(risks, listed, open_build_orders=len(data.jobs)),
        'findings': [_fact(risk, data.flexible) for risk in listed],
    }
    summary, notes, dropped = explain(ctx, 'build_risk_notes', facts)
    if not data.jobs:
        headline = 'There is no open build order.'
    elif not risks:
        headline = f'None of the {len(data.jobs)} open build orders is held up.'
    else:
        blocked = urgent(risks)
        headline = f'{len(risks)} of {len(data.jobs)} open build orders are held up'
        headline += (
            f', {blocked} by parts that are neither in stock nor on order.' if blocked else '.'
        )
    return result(
        headline=headline,
        summary=summary,
        findings=[_shown(risk, data.flexible, notes.get(risk.key, '')) for risk in listed],
        found=len(risks),
        checked=len(data.jobs),
        basis=BASIS,
        left_out=data.left_out,
        dropped=dropped,
    )


def run_one(ctx: Any) -> dict[str, Any]:
    """The lines that hold one build order up."""
    build = ctx.instance
    data, risks, on = _assess(ctx.job.user)
    job = next((job for job in data.jobs if job.build_id == build.pk), None)
    if job is None:
        return result(
            headline='This build order is not open, so there is nothing to check.',
            summary='',
            findings=[],
            found=0,
            checked=0,
        )
    risk = next((risk for risk in risks if risk.build_id == build.pk), None)
    if risk is None:
        return result(
            headline=(
                f'Nothing holds this build order up: all {len(job.needs)} lines are set aside.'
            ),
            summary='',
            findings=[],
            found=0,
            checked=len(job.needs),
            basis=BASIS,
            left_out=data.left_out,
        )
    facts = {
        'today': on.isoformat(),
        'totals': totals([risk], [risk], open_build_orders=len(data.jobs)),
        'findings': [_fact(risk, data.flexible)],
    }
    summary, notes, dropped = explain(ctx, 'build_risk_notes', facts)
    # Many lines that only wait to be set aside are told as one finding.
    loose = [line for line in risk.held if line.state == 'unallocated']
    folded = len(loose) > MAX_LINES
    lines = [
        finding(
            key=f'line-{line.part_id}',
            level=_LINE_LEVEL[line.state],
            title=line.name,
            reason=_line_text(line, (risk.build_id, line.part_id) in data.flexible).capitalize()
            + '.',
            link=('part', line.part_id),
        )
        for line in risk.held
        if not (folded and line.state == 'unallocated')
    ]
    if folded:
        names = ', '.join(line.name for line in loose[:MAX_LINES])
        lines.append(
            finding(
                key='unallocated',
                level=LOW,
                title='In stock but not set aside',
                reason=(
                    f'{len(loose)} lines have their stock, but it is not set aside for this '
                    f'build order: {names} and {len(loose) - MAX_LINES} more.'
                ),
            )
        )
    return result(
        headline=risk.reason,
        # For one build, the note on it says more than a summary of one.
        summary=notes.get(risk.key, '') or summary,
        findings=lines,
        found=len(lines),
        checked=risk.lines,
        basis=BASIS,
        left_out=data.left_out,
        dropped=dropped,
        level=risk.level,
    )


FEATURE = Feature(
    key='build_risk',
    title='Risk check',
    description='Checks whether this build order can be finished, and what holds it up.',
    setting='FEATURE_BUILD_RISK',
    model_type='build',
    permission='view',
    run=run_one,
    view=VIEW_ADVICE,
    action='Check',
)

FEATURE_ALL = Feature(
    key='build_risk_all',
    title='Build orders at risk',
    description='Open build orders that cannot be finished, and the parts that hold them up.',
    setting='FEATURE_BUILD_RISK',
    model_type='',
    access='build',
    permission='view',
    run=run_all,
    view=VIEW_PAGE,
    action='Check',
    allowed=may_view_builds,
)
