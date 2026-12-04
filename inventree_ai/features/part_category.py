"""Feature 2: suggest the category a part belongs in."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .. import embeddings, facts, index, proposals
from . import Feature, FeatureError

# Categories sent to the model. With more than this, the ones whose text is
# closest to the part are kept.
MAX_CANDIDATES = 40
EXAMPLES = 3


def _usual_parameters(categories: list[Any]) -> dict[int, list[str]]:
    """Parameter templates set on each category or on one of its parents."""
    from part.models import PartCategoryParameterTemplate

    own: dict[str, list[str]] = defaultdict(list)
    rows = PartCategoryParameterTemplate.objects.select_related('category', 'template')
    for row in rows.order_by('template__name'):
        own[row.category.pathstring].append(row.template.name)
    usual: dict[int, list[str]] = {}
    for category in categories:
        segments = category.pathstring.split('/')
        names: list[str] = []
        for depth in range(1, len(segments) + 1):
            names.extend(own.get('/'.join(segments[:depth]), []))
        usual[category.pk] = sorted(set(names))
    return usual


def candidates(part: Any) -> list[dict[str, Any]]:
    """The categories the model may choose from, as plain data."""
    from part.models import Part, PartCategory

    categories = list(PartCategory.objects.filter(structural=False).order_by('pathstring'))
    usual = _usual_parameters(categories)
    if len(categories) > MAX_CANDIDATES:
        vectors = {
            category.pk: embeddings.embed(
                [
                    (category.pathstring, 2.0),
                    (category.description or '', 1.0),
                    (category.default_keywords or '', 1.5),
                    (' '.join(usual[category.pk]), 1.0),
                ]
            )
            for category in categories
        }
        query = embeddings.embed(index.part_fields(part))
        keep = {pk for pk, _score in embeddings.Index(vectors).search(query, MAX_CANDIDATES - 1)}
        keep.add(part.category_id)
        categories = [category for category in categories if category.pk in keep]

    found = []
    for category in categories:
        examples = (
            Part.objects.filter(category=category)
            .exclude(pk=part.pk)
            .order_by('pk')
            .values_list('name', flat=True)[:EXAMPLES]
        )
        entry = {
            'id': category.pk,
            'path': category.pathstring,
            'description': category.description or '',
            'keywords': category.default_keywords or '',
            'usual_parameters': usual[category.pk],
            'examples': list(examples),
        }
        found.append({key: value for key, value in entry.items() if value not in ('', [])})
    return found


def run(ctx: Any) -> dict[str, Any]:
    """Ask which category fits and store the answer as a proposal."""
    part = ctx.instance
    offered = candidates(part)
    if not offered:
        return {'proposal': None, 'message': 'There are no categories to choose from yet.'}
    result = ctx.ask('category_pick', {'part': facts.part_facts(part), 'candidates': offered})
    answer = result.data
    outcome: dict[str, Any] = {
        'reasoning': answer.reasoning,
        'confidence': answer.confidence,
        'proposal': None,
    }
    paths = {entry['id']: entry['path'] for entry in offered}
    if answer.category_id == 0:
        outcome['message'] = 'No category fits this part clearly. Nothing is suggested.'
    elif answer.category_id not in paths:
        raise FeatureError(
            'bad_output', 'The answer named a category that was not on the list. Please try again.'
        )
    elif answer.category_id == part.category_id:
        outcome['message'] = f'The current category already fits best. {answer.reasoning}'
    else:
        proposal = proposals.create(
            job=ctx.job,
            kind='part.update',
            model_id=part.pk,
            title=f'Category for {part.name}',
            summary=answer.reasoning,
            confidence=answer.confidence,
            payload={'category': answer.category_id},
            current={'category': part.category_id},
        )
        outcome['proposal'] = proposal.pk
    return outcome


FEATURE = Feature(
    key='part_category',
    title='Category',
    description='Suggests the category this part belongs in.',
    setting='FEATURE_PART_CATEGORY',
    model_type='part',
    permission='change',
    run=run,
)
