"""Feature 1: suggest a better description and search keywords for a part."""

from __future__ import annotations

from typing import Any

from .. import config, proposals, text
from ..llm import gateway, guard
from . import Feature

MAX_TEXT = 250
FLAGS = ('assembly', 'component', 'purchaseable', 'salable', 'trackable', 'virtual', 'is_template')


def gather(part: Any) -> dict[str, Any]:
    """The facts InvenTree holds about a part, as plain data for the model."""
    parameters = part.parameters_list.select_related('template').order_by('template__name')
    suppliers = part.supplier_parts.select_related('supplier').order_by('pk')
    manufacturers = part.manufacturer_parts.select_related('manufacturer').order_by('pk')
    notes, _cut = guard.clip(str(part.notes or ''), 2000)
    facts: dict[str, Any] = {
        'name': part.name,
        'ipn': part.IPN or '',
        'revision': part.revision or '',
        'current_description': part.description or '',
        'current_keywords': part.keywords or '',
        'category': part.category.pathstring if part.category else '',
        'units': part.units or '',
        'variant_of': part.variant_of.name if part.variant_of else '',
        'flags': [flag for flag in FLAGS if getattr(part, flag, False)],
        'parameters': [
            {'name': p.template.name, 'value': str(p.data), 'units': p.template.units or ''}
            for p in parameters[:40]
        ],
        'suppliers': [
            {'supplier': s.supplier.name, 'sku': s.SKU, 'description': s.description or ''}
            for s in suppliers[:5]
        ],
        'manufacturers': [
            {
                'manufacturer': m.manufacturer.name if m.manufacturer else '',
                'mpn': m.MPN or '',
                'description': m.description or '',
            }
            for m in manufacturers[:5]
        ],
        'notes': notes,
    }
    return {key: value for key, value in facts.items() if value not in ('', [], None)}


def build(part: Any, params: dict[str, Any]) -> gateway.Request:
    """The model request for one part."""
    return gateway.Request(
        task='part_copy',
        facts=gather(part),
        instruction=f'Write in this language: {config.output_language()}.',
    )


def finish(job: Any, part: Any, result: gateway.Result) -> dict[str, Any]:
    """Turn the model's answer into a proposal the user can approve."""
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
        job=job,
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
    build=build,
    finish=finish,
)
