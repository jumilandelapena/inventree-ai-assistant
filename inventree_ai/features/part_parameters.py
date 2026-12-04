"""Feature 3: suggest values for parameters that are empty or still a default."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .. import compat, facts, proposals
from . import Feature

# Templates sent to the model, and example values shown for each.
MAX_TEMPLATES = 60
EXAMPLES = 4
SIBLINGS = 500

_TRUE = {'true', 'yes', 'y', '1'}
_FALSE = {'false', 'no', 'n', '0'}


def open_templates(part: Any, wide: bool = False) -> list[Any]:
    """Parameter templates worth filling in for this part, most relevant first.

    A template is open when the part has no parameter for it, an empty one, or
    one that still holds the default InvenTree copied from the category when
    the part was created. Of those, the relevant ones are kept: set on the
    part's category (or a parent), or used by other parts in the category.
    Only when the category gives no hint at all is every template that applies
    to parts offered. ``wide`` offers every open template in any case: a data
    sheet can state values nobody has entered for this category yet. Each
    returned template carries ``current``, ``category_default`` and
    ``examples``.
    """
    from common.models import Parameter, ParameterTemplate
    from django.contrib.contenttypes.models import ContentType
    from django.db.models import Q
    from part.models import Part, PartCategoryParameterTemplate

    part_type = ContentType.objects.get_for_model(type(part))
    defaults: dict[int, str] = {}
    used: Counter[int] = Counter()
    siblings: list[int] = []
    if part.category_id:
        lineage = part.category.get_ancestors(include_self=True)
        for row in PartCategoryParameterTemplate.objects.filter(category__in=lineage):
            defaults[row.template_id] = str(row.default_value or '').strip()
        siblings = list(
            Part.objects.filter(category_id=part.category_id)
            .exclude(pk=part.pk)
            .values_list('pk', flat=True)[:SIBLINGS]
        )
        used.update(
            Parameter.objects.filter(model_type=part_type, model_id__in=siblings)
            .exclude(data='')
            .values_list('template_id', flat=True)
        )

    have = {p.template_id: str(p.data or '').strip() for p in part.parameters_list.all()}
    settled = {
        template_id
        for template_id, value in have.items()
        if value and value != defaults.get(template_id)
    }
    templates = list(
        ParameterTemplate.objects.filter(enabled=True)
        .filter(Q(model_type__isnull=True) | Q(model_type=part_type))
        .exclude(pk__in=settled)
        .order_by('name')
    )

    hinted = not wide and (bool(defaults) or bool(used))
    chosen = [t for t in templates if not hinted or t.pk in defaults or used[t.pk] or t.pk in have]
    chosen.sort(key=lambda t: (t.pk not in defaults, -used[t.pk], t.name.lower()))
    chosen = chosen[:MAX_TEMPLATES]
    for template in chosen:
        template.current = have.get(template.pk, '')
        template.category_default = defaults.get(template.pk, '')
        values = Parameter.objects.filter(template=template, model_type=part_type).exclude(data='')
        if used[template.pk]:
            values = values.filter(model_id__in=siblings)
        template.examples = list(
            values.order_by('data').values_list('data', flat=True).distinct()[:EXAMPLES]
        )
    return chosen


def template_facts(template: Any) -> dict[str, Any]:
    """One template as plain data for the model."""
    entry = {
        'id': template.pk,
        'name': template.name,
        'units': template.units or '',
        'description': template.description or '',
        'choices': template.get_choices() or [],
        'checkbox': bool(template.checkbox),
        'category_default': template.category_default,
        # Set only when the part still holds the category's default value.
        'current_value': template.current,
        'examples': [str(value) for value in template.examples],
    }
    return {key: value for key, value in entry.items() if value not in ('', [], False)}


def _normalise(template: Any, value: str) -> str:
    """The value as InvenTree stores it, or '' when it cannot be valid."""
    value = ' '.join(str(value or '').split())
    if template.checkbox:
        return 'True' if value.lower() in _TRUE else 'False' if value.lower() in _FALSE else ''
    if choices := template.get_choices():
        return next((choice for choice in choices if choice.lower() == value.lower()), '')
    return value[: proposals.VALUE_LIMIT]


def propose(
    ctx: Any,
    part: Any,
    templates: dict[int, Any],
    items: list[tuple[int, str, str]],
    *,
    title: str,
    summary: str,
    confidence: str,
    nothing: str,
) -> dict[str, Any]:
    """Check suggested values and store the valid ones as one proposal.

    ``items`` holds ``(template id, value, evidence)``. A value InvenTree
    cannot read (a unit it does not know, a choice that is not listed) is
    left out and named in the result. ``nothing`` is the message shown when
    no value is left.
    """
    accepted: list[dict[str, Any]] = []
    refused: list[str] = []
    seen: set[int] = set()
    for template_id, raw, evidence in items:
        template = templates.get(template_id)
        if template is None or template.pk in seen:
            continue
        seen.add(template.pk)
        value = _normalise(template, raw)
        if value == template.current:
            # The value in place is already the right one.
            continue
        if not value or compat.parameter_error(part, template, value):
            refused.append(template.name)
            continue
        accepted.append({'template': template.pk, 'value': value, 'evidence': evidence})

    outcome: dict[str, Any] = {'reasoning': summary, 'confidence': confidence, 'proposal': None}
    if refused:
        outcome['left_out'] = sorted(refused)
    if not accepted:
        outcome['message'] = nothing
        if refused:
            outcome['message'] += (
                f' {len(refused)} suggested value(s) were left out because InvenTree '
                f'cannot read them ({", ".join(sorted(refused))}).'
            )
        return outcome
    proposal = proposals.create(
        job=ctx.job,
        kind='part.parameters',
        model_id=part.pk,
        title=title,
        summary=summary,
        confidence=confidence,
        payload={'parameters': accepted},
        current={
            str(entry['template']): templates[entry['template']].current for entry in accepted
        },
    )
    outcome['proposal'] = proposal.pk
    return outcome


def run(ctx: Any) -> dict[str, Any]:
    """Ask for parameter values and store the valid ones as one proposal."""
    part = ctx.instance
    templates = {template.pk: template for template in open_templates(part)}
    if not templates:
        return {'proposal': None, 'message': 'Every parameter that applies already has a value.'}
    result = ctx.ask(
        'parameter_values',
        {
            'part': facts.part_facts(part),
            'templates': [template_facts(template) for template in templates.values()],
        },
    )
    answer = result.data
    return propose(
        ctx,
        part,
        templates,
        [(item.template_id, item.value, item.evidence) for item in answer.parameters],
        title=f'Parameters for {part.name}',
        summary=answer.reasoning,
        confidence=answer.confidence,
        nothing="No value could be read from this part's facts.",
    )


FEATURE = Feature(
    key='part_parameters',
    title='Parameters',
    description='Fills in empty parameters from what is known about this part.',
    setting='FEATURE_PART_PARAMETERS',
    model_type='part',
    permission='change',
    run=run,
)
