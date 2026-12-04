"""Feature 4: find parts that are the same item entered twice."""

from __future__ import annotations

from typing import Any

from .. import embeddings, facts, index, proposals, text
from . import VIEW_MATCHES, Feature

# How many similar parts the model looks at, and how alike their text must be.
MAX_CANDIDATES = 8
MIN_SIMILARITY = 0.35
# Places kept for parts that hold (nearly) every term of this part's name.
MAX_BY_NAME = 4
MIN_NAME_MATCH = 0.6

_ORDER = {'duplicate': 0, 'variant': 1, 'different': 2, 'unknown': 3}


def shortlist(part: Any) -> list[tuple[int, float]]:
    """The parts most likely to be the same item, with their text similarity.

    Two rankings are merged. Comparing all the text finds parts described the
    same way. But a duplicate is often a bare record with little more than a
    name, and loses that comparison to well-described siblings. So the parts
    whose text holds this part's name come first.
    """
    found = index.part_index(part.pk)
    name = embeddings.embed([(part.name, 1.0), (part.IPN or '', 1.0)])
    by_name = [
        pk
        for pk, _score in found.lookup(name, MAX_BY_NAME + 1, minimum=MIN_NAME_MATCH)
        if pk != part.pk
    ][:MAX_BY_NAME]
    by_text = found.similar(part.pk, MAX_CANDIDATES, minimum=MIN_SIMILARITY)
    own = found.vectors.get(part.pk, {})
    chosen = {pk: round(found.score(own, pk), 4) for pk in by_name}
    for pk, score in by_text:
        if len(chosen) >= MAX_CANDIDATES:
            break
        chosen.setdefault(pk, score)
    return sorted(chosen.items(), key=lambda item: (-item[1], item[0]))


def run(ctx: Any) -> dict[str, Any]:
    """Shortlist similar parts, ask which are duplicates, propose a link for those."""
    part = ctx.instance
    hits = shortlist(part)
    parts = index.parts_by_id([part.pk, *(pk for pk, _score in hits)])
    hits = [(pk, score) for pk, score in hits if pk in parts]
    if not hits or part.pk not in parts:
        proposals.retire_others(ctx.job, 'part.relate', part.pk, keep=[])
        return {'summary': 'No similar parts were found.', 'matches': [], 'proposals': []}

    result = ctx.ask(
        'duplicate_check',
        {
            'part': facts.part_brief(parts[part.pk]),
            'candidates': [
                {**facts.part_brief(parts[pk]), 'similarity': score} for pk, score in hits
            ],
        },
    )
    verdicts = {match.part_id: match for match in result.data.matches}
    matches: list[dict[str, Any]] = []
    created: list[int] = []
    for pk, score in hits:
        other = parts[pk]
        verdict = verdicts.get(pk)
        row = {
            **facts.part_card(other),
            'similarity': score,
            'verdict': verdict.verdict if verdict else 'unknown',
            'reasoning': verdict.reasoning if verdict else 'The answer did not cover this part.',
            'linked': proposals.related(part.pk, pk),
            'proposal': None,
        }
        if row['verdict'] == 'duplicate' and not row['linked']:
            proposal = proposals.create(
                job=ctx.job,
                kind='part.relate',
                model_id=part.pk,
                title=f'Link {part.name} to its likely duplicate {other.name}',
                summary=verdict.reasoning,
                payload={
                    'part': pk,
                    'note': text.one_line(f'Possible duplicate. {verdict.reasoning}', 500),
                },
                slot=f'part:{pk}',
            )
            row['proposal'] = proposal.pk
            created.append(proposal.pk)
        matches.append(row)
    proposals.retire_others(ctx.job, 'part.relate', part.pk, keep=created)
    matches.sort(key=lambda row: (_ORDER[row['verdict']], -row['similarity'], row['part_id']))
    return {'summary': result.data.summary, 'matches': matches, 'proposals': created}


FEATURE = Feature(
    key='part_duplicates',
    title='Duplicates',
    description=(
        'Looks for parts that are the same item entered twice, and suggests linking them.'
    ),
    setting='FEATURE_PART_DUPLICATES',
    model_type='part',
    permission='change',
    run=run,
    view=VIEW_MATCHES,
    action='Check',
)
