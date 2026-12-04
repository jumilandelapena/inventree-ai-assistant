"""Feature 6: search parts in plain words."""

from __future__ import annotations

from typing import Any

from rest_framework.exceptions import ValidationError

from .. import embeddings, facts, index
from . import VIEW_PAGE, Feature

# Parts the text index hands to the model, and parts shown to the user.
MAX_CANDIDATES = 25
MAX_RESULTS = 10
MIN_SCORE = 0.15
MAX_QUERY = 200


def clean_params(params: dict[str, Any], user: Any = None, instance: Any = None) -> dict[str, Any]:
    """The search text, trimmed. It must say something and fit on a line."""
    query = ' '.join(str(params.get('query') or '').split())
    if len(query) < 2:
        raise ValidationError({'query': 'Type what you are looking for.'})
    if len(query) > MAX_QUERY:
        raise ValidationError({'query': f'At most {MAX_QUERY} characters.'})
    return {'query': query}


def run(ctx: Any) -> dict[str, Any]:
    """Search for the words the person typed."""
    return find(ctx, ctx.params['query'])


def find(ctx: Any, query: str) -> dict[str, Any]:
    """Shortlist parts by text match, then ask which really answer the search."""
    hits = index.part_index().lookup(
        embeddings.embed_text(query), MAX_CANDIDATES, minimum=MIN_SCORE
    )
    parts = index.parts_by_id(pk for pk, _score in hits)
    hits = [(pk, score) for pk, score in hits if pk in parts]
    outcome: dict[str, Any] = {'query': query, 'interpretation': '', 'results': []}
    if not hits:
        outcome['message'] = 'No part matches these words. Try other or fewer words.'
        return outcome

    scores = dict(hits)
    result = ctx.ask(
        'search_ranking',
        {
            'query': query,
            'candidates': [
                {**facts.part_brief(parts[pk], stock=True), 'score': score} for pk, score in hits
            ],
        },
    )
    seen: set[int] = set()
    for hit in result.data.results:
        if hit.part_id not in scores or hit.part_id in seen:
            continue
        seen.add(hit.part_id)
        part = parts[hit.part_id]
        outcome['results'].append(
            {
                **facts.part_card(part),
                'reason': hit.reason,
                'score': scores[hit.part_id],
                'in_stock': float(part.total_stock or 0),
            }
        )
        if len(outcome['results']) >= MAX_RESULTS:
            break
    outcome['interpretation'] = result.data.interpretation
    outcome['considered'] = len(hits)
    if not outcome['results']:
        outcome['message'] = 'Some parts share words with the search, but none really matches it.'
    return outcome


FEATURE = Feature(
    key='part_search',
    title='AI part search',
    description='Search parts in plain words, such as "5 V regulator in SOT-23".',
    setting='FEATURE_PART_SEARCH',
    model_type='',
    access='part',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Search',
    clean_params=clean_params,
)
