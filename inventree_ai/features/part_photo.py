"""Feature 8: find a part from a photo of its label, or start a new part from it."""

from __future__ import annotations

from typing import Any

from .. import compat, documents, facts, index, records, text
from ..llm import gateway
from ..models import AIDocument
from . import INPUT_UPLOAD, VIEW_PAGE, Feature, FeatureError, part_search

MAX_PART_NUMBERS = 5
PER_NUMBER = 5


def clean_params(params: dict[str, Any], user: Any, instance: Any) -> dict[str, Any]:
    """The photo must have been uploaded by this very user."""
    document = documents.owned(params.get('document'), user, AIDocument.Kind.PHOTO)
    return {'document': document.pk}


def exact_matches(part_numbers: list[str]) -> list[dict[str, Any]]:
    """Parts that carry one of these numbers: as name, internal number, MPN or SKU.

    This is a plain database lookup. A number read from a label either is in
    the inventory or is not.
    """
    from company.models import ManufacturerPart, SupplierPart
    from django.db.models import Q
    from part.models import Part

    found: dict[int, str] = {}
    for number in part_numbers:
        names = Part.objects.filter(Q(name__iexact=number) | Q(IPN__iexact=number))
        for pk in names.values_list('pk', flat=True)[:PER_NUMBER]:
            found.setdefault(pk, f'{number} is the name or internal part number of this part.')
        makers = ManufacturerPart.objects.filter(MPN__iexact=number)
        for pk in makers.values_list('part_id', flat=True)[:PER_NUMBER]:
            found.setdefault(pk, f'{number} is a manufacturer part number of this part.')
        suppliers = SupplierPart.objects.filter(SKU__iexact=number)
        for pk in suppliers.values_list('part_id', flat=True)[:PER_NUMBER]:
            found.setdefault(pk, f'{number} is a supplier order number of this part.')
    parts = index.parts_by_id(pk for pk in found if pk)
    return [
        {
            **facts.part_card(parts[pk]),
            'reason': reason,
            'in_stock': float(parts[pk].total_stock or 0),
        }
        for pk, reason in found.items()
        if pk in parts
    ]


def _numbers(raw: list[str]) -> list[str]:
    cleaned: list[str] = []
    for number in raw:
        number = text.one_line(number, 100)
        if len(number) >= 3 and number not in cleaned:
            cleaned.append(number)
    return cleaned[:MAX_PART_NUMBERS]


def run(ctx: Any) -> dict[str, Any]:
    """Read the photo, then look the part up: by its numbers first, then by its description."""
    document = AIDocument.objects.filter(
        pk=ctx.params.get('document'), kind=AIDocument.Kind.PHOTO
    ).first()
    if document is None:
        raise FeatureError('gone', 'The photo is no longer available. Upload it again.')
    try:
        photo = gateway.FilePart(
            gateway.FILE_IMAGE,
            document.content_type,
            documents.read(document),
            document.name,
            sha256=document.sha256,
        )
        answer = ctx.ask('label_reading', {'attached': {'photos': 1}}, files=(photo,)).data
    finally:
        # The photo has been read (or could not be). It is not kept.
        documents.discard(document)

    read = {
        'shows': text.one_line(answer.shows, 200),
        'part_numbers': _numbers(answer.part_numbers),
        'manufacturer': text.one_line(answer.manufacturer, 100),
        'quantity': text.one_line(answer.quantity, 50),
        'notes': text.one_line(answer.notes, 300),
        'confidence': answer.confidence,
    }
    outcome: dict[str, Any] = {
        'read': read,
        'exact': [],
        'results': [],
        'interpretation': '',
        'new_part': None,
        'can_create': False,
    }
    if not answer.readable:
        outcome['message'] = read['notes'] or 'Nothing could be read from this photo.'
        return outcome

    outcome['exact'] = exact_matches(read['part_numbers'])
    known = {card['part_id'] for card in outcome['exact']}
    query = text.one_line(answer.search_text, part_search.MAX_QUERY)
    if len(query) >= 2:
        found = part_search.find(ctx, query)
        outcome['query'] = query
        outcome['interpretation'] = found.get('interpretation', '')
        outcome['results'] = [hit for hit in found['results'] if hit['part_id'] not in known]
    if not outcome['exact'] and not outcome['results']:
        outcome['message'] = 'No part in the inventory matches what the photo shows.'

    name = text.one_line(answer.name, 100)
    if name:
        outcome['new_part'] = {
            'name': name,
            'description': text.one_line(answer.description, 250),
            'keywords': text.join_keywords(answer.keywords, 250),
        }
        outcome['can_create'] = compat.user_can(ctx.job.user, records.model_class('part'), 'add')
    return outcome


FEATURE = Feature(
    key='part_photo',
    title='Find a part by photo',
    description='Reads the label in a photo and looks the part up in the inventory.',
    setting='FEATURE_PART_PHOTO',
    model_type='',
    access='part',
    permission='view',
    run=run,
    view=VIEW_PAGE,
    action='Read photo',
    clean_params=clean_params,
    input=INPUT_UPLOAD,
    upload=AIDocument.Kind.PHOTO.value,
    accept='image/jpeg,image/png,image/webp',
)
