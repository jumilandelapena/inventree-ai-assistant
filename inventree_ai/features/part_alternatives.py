"""Feature 5: find parts that could replace a part."""

from __future__ import annotations

from typing import Any

from .. import facts, index, proposals, text
from . import VIEW_MATCHES, Feature

MAX_CANDIDATES = 12
MIN_SIMILARITY = 0.2
# Only clear replacements become a suggested link, and not too many at once.
MAX_PROPOSALS = 3
POOL = 5000

_ORDER = {'drop-in': 0, 'close': 1, 'partial': 2}


def _pool(part: Any) -> list[int] | None:
    """Active parts of the same category, or ``None`` when the part has none."""
    from part.models import Part

    if not part.category_id:
        return None
    return list(
        Part.objects.filter(category_id=part.category_id, active=True)
        .exclude(pk=part.pk)
        .values_list('pk', flat=True)[:POOL]
    )


def run(ctx: Any) -> dict[str, Any]:
    """Shortlist similar parts of the same category and ask how well each would replace it."""
    part = ctx.instance
    hits = index.part_index(part.pk).similar(
        part.pk, MAX_CANDIDATES, minimum=MIN_SIMILARITY, only=_pool(part)
    )
    parts = index.parts_by_id([part.pk, *(pk for pk, _score in hits)])
    hits = [(pk, score) for pk, score in hits if pk in parts and parts[pk].active]
    if not hits or part.pk not in parts:
        proposals.retire_others(ctx.job, 'part.relate', part.pk, keep=[])
        return {
            'summary': 'No comparable parts were found in the same category.',
            'matches': [],
            'proposals': [],
        }

    scores = dict(hits)
    result = ctx.ask(
        'alternatives',
        {
            'part': facts.part_brief(parts[part.pk], stock=True),
            'candidates': [
                {**facts.part_brief(parts[pk], stock=True), 'similarity': score}
                for pk, score in hits
            ],
        },
    )
    matches: list[dict[str, Any]] = []
    created: list[int] = []
    seen: set[int] = set()
    ruled_out = 0
    for item in result.data.alternatives:
        if item.part_id not in scores or item.part_id in seen:
            continue
        seen.add(item.part_id)
        if item.fit == 'none':
            ruled_out += 1
            continue
        other = parts[item.part_id]
        row = {
            **facts.part_card(other),
            'similarity': scores[item.part_id],
            'verdict': item.fit,
            'reasoning': item.reasoning,
            'in_stock': float(other.total_stock or 0),
            'linked': proposals.related(part.pk, other.pk),
            'proposal': None,
        }
        if item.fit == 'drop-in' and not row['linked'] and len(created) < MAX_PROPOSALS:
            proposal = proposals.create(
                job=ctx.job,
                kind='part.relate',
                model_id=part.pk,
                title=f'Link {other.name} as an alternative to {part.name}',
                summary=item.reasoning,
                payload={
                    'part': other.pk,
                    'note': text.one_line(f'Alternative part. {item.reasoning}', 500),
                },
                slot=f'part:{other.pk}',
            )
            row['proposal'] = proposal.pk
            created.append(proposal.pk)
        matches.append(row)
    proposals.retire_others(ctx.job, 'part.relate', part.pk, keep=created)
    # The model orders by fit already. Sorting again keeps the order stable.
    matches.sort(key=lambda row: _ORDER[row['verdict']])
    return {
        'summary': result.data.summary,
        'matches': matches,
        'ruled_out': ruled_out,
        'proposals': created,
    }


FEATURE = Feature(
    key='part_alternatives',
    title='Alternatives',
    description=(
        'Finds parts in the same category that could replace this one, and says how well.'
    ),
    setting='FEATURE_PART_ALTERNATIVES',
    model_type='part',
    permission='change',
    run=run,
    view=VIEW_MATCHES,
    action='Find',
)
