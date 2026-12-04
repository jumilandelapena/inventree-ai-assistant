"""Feature 15: check the bill of materials of an assembly.

Fixed rules (:mod:`inventree_ai.bomrules`) find the mistakes. The model says
how to fix each one. Nothing is changed: the fixes are for a person to make.
"""

from __future__ import annotations

from typing import Any

from .. import advice, bomrules
from . import VIEW_ADVICE, Feature
from .advising import MAX_LISTED, explain, finding, result, totals, urgent

BASIS = [
    'Every line of the bill of materials is checked, lines inherited from a template included.',
    'The checks: an inactive component, a quantity of zero, a template without variants '
    'allowed, a fraction of a part that is counted in pieces, reference designators that '
    'do not match the quantity, a component marked neither as bought nor as an assembly, a '
    'bought component with no supplier, one component on several lines, and lines that '
    'are not validated.',
    'A reference is compared with the quantity only when it is a list of places, such '
    'as "R1, R2" or "C1-C4".',
]


def is_assembly(part: Any) -> bool:
    """Only an assembly has a bill of materials."""
    return bool(getattr(part, 'assembly', False))


def _fact(issue: bomrules.Issue) -> dict[str, Any]:
    """One finding as the model gets it."""
    return {
        'key': issue.key,
        'title': issue.title,
        'level': issue.level,
        'codes': [issue.code],
        'statement': issue.reason,
        'lines_affected': len(issue.line_ids),
    }


def run(ctx: Any) -> dict[str, Any]:
    """Check the lines and have the findings explained."""
    part = ctx.instance
    lines = advice.bom_lines(part)
    found = bomrules.check_bom(lines)
    listed = found[:MAX_LISTED]
    facts = {
        'assembly': part.name,
        'totals': totals(found, listed, lines=len(lines)),
        'findings': [_fact(issue) for issue in listed],
    }
    summary, notes, dropped = explain(ctx, 'bom_notes', facts)
    if not found:
        word = 'line' if len(lines) == 1 else 'lines'
        headline = f'The checks found nothing wrong on the {len(lines)} {word}.'
    else:
        serious = urgent(found)
        word = 'finding' if len(found) == 1 else 'findings'
        headline = f'{len(found)} {word} on {len(lines)} lines'
        headline += f', {serious} of them would stop a build.' if serious else '.'
    return result(
        headline=headline,
        summary=summary,
        findings=[
            finding(
                key=issue.key,
                level=issue.level,
                title=issue.title,
                reason=issue.reason,
                note=notes.get(issue.key, ''),
                link=('part', issue.part_id) if issue.part_id else None,
            )
            for issue in listed
        ],
        found=len(found),
        checked=len(lines),
        basis=BASIS,
        dropped=dropped,
    )


FEATURE = Feature(
    key='bom_check',
    title='BOM check',
    description='Looks for mistakes in the bill of materials of this assembly.',
    setting='FEATURE_BOM_CHECK',
    model_type='part',
    permission='view',
    run=run,
    view=VIEW_ADVICE,
    action='Check',
    applies=is_assembly,
)
