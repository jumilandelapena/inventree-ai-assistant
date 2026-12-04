"""Read InvenTree records into plain data for the model.

Every feature sends facts, never database objects. The functions here decide
what leaves the database: a full picture of the one record a person is looking
at, and a short one for each record in a list of candidates.
"""

from __future__ import annotations

import re
from typing import Any

from .llm import guard

FLAGS = ('assembly', 'component', 'purchaseable', 'salable', 'trackable', 'virtual', 'is_template')

_NUMERIC = re.compile(r'^[\d./\s-]+$')


def _drop_empty(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value not in ('', [], {}, None)}


def parameter_text(value: Any, units: str) -> str:
    """A parameter value with its unit: "10" and "mm" give "10 mm".

    A value that already carries a unit ("100nF") is left alone.
    """
    value = str(value if value is not None else '').strip()
    units = str(units or '').strip()
    if value and units and _NUMERIC.match(value):
        return f'{value} {units}'
    return value


def part_parameters(part: Any) -> list[Any]:
    """The part's parameters that have a value, ordered by template name.

    InvenTree creates empty parameters on a new part for every template of its
    category. Those say nothing, so they are left out. Uses rows already
    loaded by ``prefetch_related`` when there are any.
    """
    parameters = [
        p for p in part.parameters_list.all() if p.template_id and str(p.data or '').strip()
    ]
    return sorted(parameters, key=lambda p: (p.template.name.lower(), p.pk))


def part_facts(part: Any) -> dict[str, Any]:
    """Everything InvenTree holds about one part that helps describe it."""
    suppliers = part.supplier_parts.select_related('supplier').order_by('pk')
    manufacturers = part.manufacturer_parts.select_related('manufacturer').order_by('pk')
    notes, _cut = guard.clip(str(part.notes or ''), 2000)
    return _drop_empty(
        {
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
                for p in part_parameters(part)[:40]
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
    )


def part_brief(part: Any, *, stock: bool = False) -> dict[str, Any]:
    """A short description of a part, for lists of candidates.

    ``id`` is the part's primary key. The model answers with these ids, and
    the plugin accepts only ids it sent.
    """
    brief: dict[str, Any] = {
        'name': part.name,
        'ipn': part.IPN or '',
        'description': part.description or '',
        'keywords': part.keywords or '',
        'category': part.category.pathstring if part.category else '',
        'parameters': {
            p.template.name: parameter_text(p.data, p.template.units)
            for p in part_parameters(part)[:20]
        },
        'manufacturer_parts': [
            ' '.join(filter(None, [m.manufacturer.name if m.manufacturer else '', m.MPN or '']))
            for m in part.manufacturer_parts.all()[:3]
        ],
    }
    if not part.active:
        brief['inactive'] = True
    if stock:
        brief['in_stock'] = float(part.total_stock or 0)
        brief['suppliers'] = sorted({s.supplier.name for s in part.supplier_parts.all()})[:5]
    return {'id': part.pk, **_drop_empty(brief)}


def part_card(part: Any) -> dict[str, Any]:
    """What the user interface needs to show a part in a result list."""
    return {
        'part_id': part.pk,
        'name': part.full_name,
        'description': part.description or '',
        'category': part.category.pathstring if part.category else '',
        'active': bool(part.active),
    }
