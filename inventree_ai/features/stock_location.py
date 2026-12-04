"""Feature 16: where new stock of a part should go.

The places to choose from and what each holds today are read from the
database. The model picks one of them and says why. The suggestion is the
part's default location, which InvenTree fills in when stock is received.
"""

from __future__ import annotations

from typing import Any

from .. import advice, facts, proposals
from . import Feature, FeatureError


def run(ctx: Any) -> dict[str, Any]:
    """Ask which place fits and store the answer as a proposal."""
    part = ctx.instance
    offered = advice.location_candidates(part)
    if not offered:
        return {'proposal': None, 'message': 'There are no stock locations to choose from yet.'}
    answer = ctx.ask('location_pick', {'part': facts.part_facts(part), 'candidates': offered}).data
    outcome: dict[str, Any] = {
        'reasoning': answer.reasoning,
        'confidence': answer.confidence,
        'proposal': None,
    }
    paths = {entry['id']: entry['path'] for entry in offered}
    if answer.location_id == 0:
        outcome['message'] = 'No location is clearly the best for this part. Nothing is suggested.'
    elif answer.location_id not in paths:
        raise FeatureError(
            'bad_output', 'The answer named a location that was not on the list. Please try again.'
        )
    elif answer.location_id == part.default_location_id:
        outcome['message'] = f'The current default location already fits best. {answer.reasoning}'
    else:
        proposal = proposals.create(
            job=ctx.job,
            kind='part.update',
            model_id=part.pk,
            title=f'Default location for {part.name}',
            summary=answer.reasoning,
            confidence=answer.confidence,
            payload={'default_location': answer.location_id},
            current={'default_location': part.default_location_id},
        )
        outcome['proposal'] = proposal.pk
    return outcome


FEATURE = Feature(
    key='stock_location',
    title='Storage location',
    description='Suggests where new stock of this part should be put by default.',
    setting='FEATURE_LOCATION',
    model_type='part',
    permission='change',
    run=run,
)
