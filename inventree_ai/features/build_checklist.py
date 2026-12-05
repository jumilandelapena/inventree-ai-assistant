"""Feature 25: a build order as a checklist.

It lives on the panel of a build order. Which steps are done and what is in
the way is worked out by :func:`inventree_ai.buildstate.checklist`, from the
same conditions InvenTree checks before it lets an output or the order be
completed. The model gets the open steps and says what to do next. Its
numbers are checked like those of the advice features.
"""

from __future__ import annotations

from typing import Any

from .. import advice, builds, buildstate, queries
from ..forecast import HIGH, LOW, MEDIUM
from . import VIEW_ADVICE, Feature
from .advising import explain, finding, result, totals

_LEVEL = {buildstate.BLOCKED: HIGH, buildstate.TODO: MEDIUM, buildstate.DONE: LOW}

BASIS = [
    'The steps are the conditions InvenTree itself checks before an output or the '
    'order can be completed.',
    'A line is set aside when the stock allocated to it covers what the build still '
    'has to take. Consumable lines are skipped, as InvenTree skips them.',
    'Tracked parts are installed into one output each, so they are checked per output '
    'and not per order.',
    'Free stock is what is in stock and not set aside for any build or sales order.',
    'Whether child build orders must be closed first, and whether required tests must '
    'be passed, follows the settings of this InvenTree.',
]


class _Open:
    """A step that is not done, as :func:`advising.totals` counts it."""

    def __init__(self, step: buildstate.Step) -> None:
        self.level = _LEVEL[step.state]


def _fact(step: buildstate.Step) -> dict[str, Any]:
    """One open step as the model gets it."""
    return {
        'key': step.code,
        'title': step.title,
        'level': _LEVEL[step.state],
        'codes': [f'{step.code}_{step.state}'],
        'statement': step.reason,
        **step.figures,
    }


def _items(step: buildstate.Step) -> list[dict[str, Any]]:
    found = []
    for item in step.items:
        link = None
        if item.part_id:
            link = {'model': 'part', 'pk': item.part_id}
        elif item.output_id:
            link = {'model': 'stockitem', 'pk': item.output_id}
        found.append(
            {
                'label': item.label,
                'link': link,
                'level': HIGH if item.serious else MEDIUM,
                'text': item.text,
            }
        )
    if step.item_count > len(step.items):
        found.append(
            {
                'label': f'and {step.item_count - len(step.items)} more',
                'link': None,
                'level': MEDIUM,
                'text': '',
            }
        )
    return found


def run(ctx: Any) -> dict[str, Any]:
    """Work out the steps of the build order and have the next ones put into words."""
    build = ctx.instance
    stock_known = advice.can_view(ctx.job.user, 'stockitem')
    on = queries.today()
    listed = buildstate.checklist(builds.checklist_build(build, stock_known=stock_known), on)
    todo = [step for step in listed.steps if step.state != buildstate.DONE]
    facts = {
        'today': on.isoformat(),
        'build': {
            'reference': build.reference,
            'headline': listed.headline,
            'steps': len(listed.steps),
            'steps_done': listed.done,
        },
        'totals': totals([_Open(step) for step in todo], [_Open(step) for step in todo]),
        'findings': [_fact(step) for step in todo],
    }
    summary, notes, dropped = explain(ctx, 'build_checklist_notes', facts)
    blocked = any(step.state == buildstate.BLOCKED for step in todo)
    return result(
        headline=listed.headline,
        summary=summary,
        findings=[
            finding(
                key=step.code,
                level=_LEVEL[step.state],
                title=step.title,
                reason=step.reason,
                note=notes.get(step.code, ''),
                items=_items(step),
            )
            for step in listed.steps
        ],
        found=len(todo),
        checked=len(listed.steps),
        basis=BASIS if listed.open else [],
        left_out=(
            []
            if stock_known or not listed.open
            else [
                'Stock levels, because you may not view stock: a line that is not set '
                'aside is not checked against what is free.'
            ]
        ),
        dropped=dropped,
        level=HIGH if blocked else MEDIUM if todo else LOW,
        figures=[[label, value] for label, value in listed.figures],
    )


FEATURE = Feature(
    key='build_checklist',
    title='Checklist',
    description=(
        'Shows what is done and what is left before this build order can be '
        'completed, and says what to do next.'
    ),
    setting='FEATURE_BUILD_CHECKLIST',
    model_type='build',
    permission='view',
    run=run,
    view=VIEW_ADVICE,
    action='Check',
)
