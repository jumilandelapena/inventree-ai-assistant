"""Feature 7: read parameter values from a PDF data sheet attached to the part."""

from __future__ import annotations

from typing import Any

from rest_framework.exceptions import ValidationError

from .. import facts, text
from ..llm import gateway
from . import INPUT_ATTACHMENT, Feature, FeatureError, part_parameters, reading

QUOTE_LIMIT = 200


def clean_params(params: dict[str, Any], user: Any, instance: Any) -> dict[str, Any]:
    """The attachment must be a PDF on this very part, and not too large."""
    row = reading.attached_file(instance, params.get('attachment'))
    if row is None:
        raise ValidationError({'attachment': 'Choose a PDF that is attached to this part.'})
    problem = reading.pdf_problem(row)
    if problem:
        raise ValidationError({'attachment': problem})
    return {'attachment': row.pk}


def _evidence(page: int, pages: int, quote: str) -> str:
    """Where a value was found: the page, and the words that state it."""
    quote = text.one_line(quote, QUOTE_LIMIT)
    # A page the document does not have is not shown as if it were real.
    known = page >= 1 and (pages == 0 or page <= pages)
    where = f'Page {page}' if known else 'In the document'
    return f'{where}: "{quote}"' if quote else where


def run(ctx: Any) -> dict[str, Any]:
    """Send the PDF with the open templates and store the values found as a proposal."""
    part = ctx.instance
    row = reading.attached_file(part, ctx.params.get('attachment'))
    if row is None:
        raise FeatureError('gone', 'The attachment is no longer there.')
    name, data, pages = reading.read_pdf(row)

    templates = {template.pk: template for template in part_parameters.open_templates(part, True)}
    if not templates:
        return {'proposal': None, 'message': 'Every parameter of this part already has a value.'}
    result = ctx.ask(
        'datasheet_values',
        {
            'part': facts.part_facts(part),
            'templates': [
                part_parameters.template_facts(template) for template in templates.values()
            ],
            'document': {'file_name': name, 'pages': pages},
        },
        files=(gateway.FilePart(gateway.FILE_PDF, 'application/pdf', data, name),),
    )
    answer = result.data
    document = {'name': name, 'pages': pages, 'title': text.one_line(answer.document_title, 200)}
    if answer.about_part == 'no':
        return {
            'proposal': None,
            'document': document,
            'reasoning': answer.reasoning,
            'confidence': answer.confidence,
            'message': f'This document does not seem to be about this part. {answer.reasoning}',
        }

    summary, confidence = answer.reasoning, answer.confidence
    if answer.about_part == 'unsure':
        summary = f'It is not certain that this document is about this part. {summary}'
        confidence = 'low'
    outcome = part_parameters.propose(
        ctx,
        part,
        templates,
        [
            (item.template_id, item.value, _evidence(item.page, pages, item.quote))
            for item in answer.parameters
        ],
        title=f'Parameters from {name}',
        summary=summary,
        confidence=confidence,
        nothing=f'No value for an open parameter was found in this document. {answer.reasoning}',
    )
    outcome['document'] = document
    return outcome


FEATURE = Feature(
    key='part_datasheet',
    title='Data sheet',
    description=(
        'Reads a PDF attached to this part and fills in parameters, with the page '
        'each value was found on.'
    ),
    setting='FEATURE_PART_DATASHEET',
    model_type='part',
    permission='change',
    run=run,
    action='Read',
    clean_params=clean_params,
    input=INPUT_ATTACHMENT,
    accept='.pdf',
)
