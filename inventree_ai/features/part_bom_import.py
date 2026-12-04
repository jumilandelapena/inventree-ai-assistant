"""Feature 9: import a messy parts list as the BOM of an assembly.

The assistant only works out which line holds the column titles and which
column is what. Approving that mapping opens InvenTree's own import screen
with the columns already matched. The person checks every line there and
imports them. No BOM line is ever written by this plugin.
"""

from __future__ import annotations

from typing import Any

from .. import documents, files, proposals, tables
from ..models import AIDocument
from . import INPUT_UPLOAD, Feature, FeatureError

COMPONENT = proposals.BOM_COMPONENT
SAMPLE_LIMIT = 120


def applies(part: Any) -> bool:
    """Only an assembly has a BOM."""
    return bool(getattr(part, 'assembly', False))


def clean_params(params: dict[str, Any], user: Any, instance: Any) -> dict[str, Any]:
    """The file must have been uploaded by this very user."""
    document = documents.owned(params.get('document'), user, AIDocument.Kind.TABLE)
    return {'document': document.pk}


def _field_facts(fields: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {key: value for key, value in field.items() if value not in ('', [], False)}
        for field in fields.values()
    ]


def match_columns(
    answer: Any, header: list[str], fields: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Keep the pairs of the model's answer that are real: an existing column and field.

    Each column and each field is used once. The result holds the position of
    the column, so that samples can be read from it.
    """
    by_title: dict[str, int] = {}
    for position, title in enumerate(header):
        by_title.setdefault(title.lower(), position)
    matched: list[dict[str, Any]] = []
    used_fields: set[str] = set()
    used_columns: set[int] = set()
    for item in answer.columns:
        position = by_title.get(' '.join(item.column.split()).lower())
        field = fields.get(item.field)
        if position is None or field is None:
            continue
        if item.field in used_fields or position in used_columns:
            continue
        used_fields.add(item.field)
        used_columns.add(position)
        matched.append(
            {
                'field': item.field,
                'column': header[position],
                'lookup': item.lookup if item.lookup in field['lookup_fields'] else '',
                'position': position,
            }
        )
    return matched


def run(ctx: Any) -> dict[str, Any]:
    """Ask which column is what, check the answer against the file, and propose it."""
    part = ctx.instance
    document = AIDocument.objects.filter(
        pk=ctx.params.get('document'), kind=AIDocument.Kind.TABLE
    ).first()
    if document is None:
        raise FeatureError('gone', 'The file is no longer available. Upload it again.')
    rows = tables.read_rows(documents.read(document), files.extension(document.name))
    fields = proposals.bom_fields()

    result = ctx.ask(
        'bom_mapping',
        {
            'assembly': {'name': part.name, 'description': part.description},
            'file': {'name': document.name, 'lines': len(rows)},
            'rows': tables.preview(rows),
            'fields': _field_facts(fields),
        },
    )
    answer = result.data
    outcome: dict[str, Any] = {
        'proposal': None,
        'reasoning': answer.reasoning,
        'confidence': answer.confidence,
    }
    if not 0 <= answer.header_row < len(rows):
        raise FeatureError('bad_output', 'The line with the column titles could not be found.')
    header = tables.titles(rows, answer.header_row)
    matched = match_columns(answer, header, fields)
    component = next((item for item in matched if item['field'] == COMPONENT), None)
    if component is None:
        outcome['message'] = (
            'No column of this file could be matched to the component of a BOM line. '
            f'{answer.reasoning}'
        )
        return outcome

    kept = tables.data_rows(rows, answer.header_row, [component['position']])
    below = sum(1 for row in rows[answer.header_row + 1 :] if any(row))
    left_out = below - len(kept)
    if not kept:
        outcome['message'] = 'The file has no line with a part under its column titles.'
        return outcome

    summary = f'{len(kept)} line(s) with a part are ready for the import screen.'
    if left_out:
        summary += f' {left_out} line(s) without a part are left out.'
    proposal = proposals.create(
        job=ctx.job,
        kind='bom.import',
        model_id=part.pk,
        title=f'Import {document.name} as the BOM of {part.name}',
        summary=f'{summary} {answer.reasoning}',
        confidence=answer.confidence,
        payload={
            'document': document.pk,
            'file_name': document.name,
            'header_row': answer.header_row,
            'lines': len(kept),
            'columns': [
                {
                    'field': item['field'],
                    'column': item['column'],
                    'lookup': item['lookup'],
                    # A cell can hold commas itself ("R1, R2"), so cells are set apart by ";".
                    'sample': '; '.join(tables.samples(rows, answer.header_row, item['position']))[
                        :SAMPLE_LIMIT
                    ],
                }
                for item in matched
            ],
        },
    )
    outcome.update(proposal=proposal.pk, lines=len(kept), skipped_lines=left_out)
    return outcome


FEATURE = Feature(
    key='part_bom_import',
    title='BOM import',
    description=(
        'Reads a parts list (CSV or Excel), even an untidy one, and matches its '
        "columns for InvenTree's import screen."
    ),
    setting='FEATURE_BOM_IMPORT',
    model_type='part',
    permission='change',
    run=run,
    action='Read file',
    clean_params=clean_params,
    input=INPUT_UPLOAD,
    upload=AIDocument.Kind.TABLE.value,
    accept='.csv,.tsv,.xlsx',
    applies=applies,
)
