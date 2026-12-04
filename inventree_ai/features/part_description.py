"""Feature 1: suggest a better description and search keywords for a part."""

from __future__ import annotations

from typing import Any

from .. import facts, proposals, text
from . import Feature

MAX_TEXT = 250


def run(ctx: Any) -> dict[str, Any]:
    """Ask for catalogue text and store it as a proposal."""
    part = ctx.instance
    result = ctx.ask('part_copy', facts.part_facts(part))
    answer = result.data
    suggested = {
        'description': text.one_line(answer.description, MAX_TEXT),
        'keywords': text.join_keywords(answer.keywords, MAX_TEXT),
    }
    current = {'description': part.description or '', 'keywords': part.keywords or ''}
    outcome: dict[str, Any] = {
        'reasoning': answer.reasoning,
        'confidence': answer.confidence,
        'proposal': None,
    }
    if suggested == current or not suggested['description']:
        outcome['message'] = 'The current text is already good. Nothing to change.'
        return outcome
    proposal = proposals.create(
        job=ctx.job,
        kind='part.update',
        model_id=part.pk,
        title=f'Description and keywords for {part.name}',
        summary=answer.reasoning,
        confidence=answer.confidence,
        payload=suggested,
        current=current,
    )
    outcome['proposal'] = proposal.pk
    return outcome


FEATURE = Feature(
    key='part_description',
    title='Description and keywords',
    description='Suggests a clearer description and search keywords for this part.',
    setting='FEATURE_PART_DESCRIPTION',
    model_type='part',
    permission='change',
    run=run,
)
