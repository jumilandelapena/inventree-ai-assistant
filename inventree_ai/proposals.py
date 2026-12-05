"""Proposals: the only way the AI changes anything.

A feature never writes to InvenTree. It stores an :class:`AIProposal` with the
suggested values. A person looks at it, may edit it, and approves or rejects
it. The change is written inside the approval request, through InvenTree's own
serializers, so the usual validation runs and InvenTree's audit log names the
person who approved it.

Each kind of change (:class:`Kind`) knows four things: how to check a payload,
how to show it as rows a person can read, how to take that person's edits, and
how to write it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.serializers import as_serializer_error

from . import compat, records
from .models import AIJob, AIProposal
from .text import money

Status = AIProposal.Status

Payload = dict[str, Any]


class Conflict(APIException):
    """The proposal can no longer be decided."""

    status_code = 409
    default_code = 'conflict'
    default_detail = 'This proposal has already been decided.'


@dataclass(frozen=True)
class Row:
    """One line of a proposal as a person sees it: what is there now, what is suggested."""

    key: str
    label: str
    # ``None`` when there is no "now" to compare with (a new link, a column).
    current: str | None
    proposed: str
    # The person may change the suggested text before approving.
    editable: bool = False
    limit: int | None = None
    # Why the AI suggests this value.
    note: str = ''
    # The person may leave this row out and approve the rest.
    optional: bool = False


@dataclass(frozen=True)
class Kind:
    """One kind of change a proposal can carry."""

    key: str
    model_type: str
    # Permission the deciding user needs on the record's model.
    permission: str
    # Check a payload before it is stored or written. Raises ValidationError.
    clean: Callable[[Any], Payload]
    # (payload, current) -> the rows to show.
    rows: Callable[[Payload, Payload], list[Row]]
    # (payload, edited values by row key, row keys to leave out) -> new payload.
    revise: Callable[[Payload, dict[str, str], set[str]], Payload]
    # (record, payload, request, current) -> write the change as the requesting
    # user. ``current`` holds the values the record had when it was suggested.
    # It may return what it made (such as the id of an import session), which
    # is kept with the applied values.
    apply: Callable[[Any, Payload, Any, Payload], Payload | None]
    # (payload) -> let go of what a rejected proposal held, such as an upload.
    release: Callable[[Payload], None] | None = None
    # Record type the permission is checked on, when it is not the record's
    # own: a purchase order is suggested for a supplier, and the person needs
    # the right to add purchase orders.
    access: str = ''


def _fail(message: str, field: str = 'payload') -> ValidationError:
    return ValidationError({field: message})


def _text(value: Any, name: str, limit: int, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise _fail('Must be text.', name)
    value = value.strip()
    if required and not value:
        raise _fail('May not be empty.', name)
    if len(value) > limit:
        raise _fail(f'At most {limit} characters.', name)
    return value


def _positive_id(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _fail('Must be the id of a record.', name)
    return value


def _unknown_rows(keys: set[str], allowed: set[str]) -> None:
    extra = sorted(keys - allowed)
    if extra:
        raise _fail(f'Not part of this proposal: {", ".join(extra)}.', 'values')


def _some_left(items: Any) -> None:
    if not items:
        raise _fail('Nothing would be left to apply. Reject the suggestion instead.', 'skip')


# --- part.update: description, keywords, category, default location ---------

PART_TEXT = {'description': ('Description', 250), 'keywords': ('Keywords', 250)}
PART_LINKS = {'category': 'Category', 'default_location': 'Default location'}
PART_FIELDS = (*PART_TEXT, *PART_LINKS)


def _clean_part_update(payload: Any) -> Payload:
    if not isinstance(payload, dict) or not payload:
        raise _fail('Expected an object with the fields to change.')
    unknown = sorted(set(payload) - set(PART_FIELDS))
    if unknown:
        raise _fail(f'Fields not allowed here: {", ".join(unknown)}.')
    data: Payload = {}
    for name, value in payload.items():
        if name in PART_TEXT:
            data[name] = _text(value, name, PART_TEXT[name][1])
        else:
            data[name] = _positive_id(value, name)
    return data


def _category_name(category_id: Any) -> str:
    from part.models import PartCategory

    if not category_id:
        return '(none)'
    category = PartCategory.objects.filter(pk=category_id).first()
    return category.pathstring if category else '(this category no longer exists)'


def _location_name(location_id: Any) -> str:
    from stock.models import StockLocation

    if not location_id:
        return '(none)'
    location = StockLocation.objects.filter(pk=location_id).first()
    return location.pathstring if location else '(this location no longer exists)'


def _rows_part_update(payload: Payload, current: Payload) -> list[Row]:
    rows: list[Row] = []
    optional = len(payload) > 1
    for name in PART_FIELDS:
        if name not in payload:
            continue
        if name in PART_TEXT:
            label, limit = PART_TEXT[name]
            rows.append(
                Row(
                    key=name,
                    label=label,
                    current=str(current.get(name) or ''),
                    proposed=payload[name],
                    editable=True,
                    limit=limit,
                    optional=optional,
                )
            )
        else:
            named = _category_name if name == 'category' else _location_name
            rows.append(
                Row(
                    key=name,
                    label=PART_LINKS[name],
                    current=named(current.get(name)),
                    proposed=named(payload[name]),
                    optional=optional,
                )
            )
    return rows


def _revise_part_update(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    _unknown_rows(set(values) | skip, set(payload))
    if not_text := sorted(set(values) - set(PART_TEXT)):
        raise _fail(f'Cannot be edited here: {", ".join(not_text)}.', 'values')
    kept = {name: values.get(name, value) for name, value in payload.items() if name not in skip}
    _some_left(kept)
    return kept


def _apply_part_update(part: Any, data: Payload, request: Any, current: Payload) -> None:
    from part.serializers import PartSerializer

    serializer = PartSerializer(part, data=data, partial=True, context={'request': request})
    serializer.is_valid(raise_exception=True)
    serializer.save()


# --- part.parameters: values for parameters that are empty or still a default --

MAX_PARAMETERS = 50
VALUE_LIMIT = 500


def _clean_parameters(payload: Any) -> Payload:
    entries = payload.get('parameters') if isinstance(payload, dict) else None
    if not isinstance(entries, list) or not entries:
        raise _fail('Expected a list of parameters.')
    if len(entries) > MAX_PARAMETERS:
        raise _fail(f'At most {MAX_PARAMETERS} parameters.')
    cleaned: list[Payload] = []
    seen: set[int] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise _fail('Each parameter must be an object.')
        template = _positive_id(entry.get('template'), 'template')
        if template in seen:
            raise _fail('A parameter is listed twice.')
        seen.add(template)
        cleaned.append(
            {
                'template': template,
                'value': _text(entry.get('value'), 'value', VALUE_LIMIT, required=True),
                'evidence': str(entry.get('evidence') or '').strip()[:300],
            }
        )
    return {'parameters': cleaned}


def _template_labels(ids: list[int]) -> dict[int, str]:
    from common.models import ParameterTemplate

    return {
        template.pk: f'{template.name} ({template.units})' if template.units else template.name
        for template in ParameterTemplate.objects.filter(pk__in=ids)
    }


def _rows_parameters(payload: Payload, current: Payload) -> list[Row]:
    entries = payload.get('parameters') or []
    labels = _template_labels([entry['template'] for entry in entries])
    return [
        Row(
            key=f'p{entry["template"]}',
            label=labels.get(entry['template'], '(this parameter no longer exists)'),
            current=str(current.get(str(entry['template'])) or ''),
            proposed=entry['value'],
            editable=True,
            limit=VALUE_LIMIT,
            note=entry.get('evidence', ''),
            optional=len(entries) > 1,
        )
        for entry in entries
    ]


def _revise_parameters(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    entries = payload.get('parameters') or []
    _unknown_rows(set(values) | skip, {f'p{entry["template"]}' for entry in entries})
    kept = [
        {**entry, 'value': values.get(f'p{entry["template"]}', entry['value'])}
        for entry in entries
        if f'p{entry["template"]}' not in skip
    ]
    _some_left(kept)
    return {'parameters': kept}


def _apply_parameters(part: Any, data: Payload, request: Any, current: Payload) -> None:
    from common.serializers import ParameterSerializer

    entries = data['parameters']
    labels = _template_labels([entry['template'] for entry in entries])
    model_type = f'{part._meta.app_label}.{part._meta.model_name}'
    for entry in entries:
        label = labels.get(entry['template'], f'parameter {entry["template"]}')
        existing = part.parameters_list.filter(template_id=entry['template']).first()
        if existing is None:
            serializer = ParameterSerializer(
                data={
                    'template': entry['template'],
                    'model_type': model_type,
                    'model_id': part.pk,
                    'data': entry['value'],
                },
                context={'request': request},
            )
        elif str(existing.data or '') == str(current.get(str(entry['template'])) or ''):
            serializer = ParameterSerializer(
                existing, data={'data': entry['value']}, partial=True, context={'request': request}
            )
        else:
            # Somebody set it after the suggestion was made. Their value wins.
            raise _fail(
                f'Was set to "{existing.data}" in the meantime. Leave it out, or reject '
                'the suggestion.',
                label,
            )
        try:
            serializer.is_valid(raise_exception=True)
            serializer.save()
        except (ValidationError, DjangoValidationError) as exc:
            # Name the row, so the person knows which value to fix.
            raise ValidationError({label: _messages(exc)}) from exc


def _messages(exc: Exception) -> list[str]:
    detail = as_serializer_error(exc) if isinstance(exc, DjangoValidationError) else exc.detail
    if isinstance(detail, dict):
        return [str(item) for items in detail.values() for item in _as_list(items)]
    return [str(item) for item in _as_list(detail)]


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else [value]


# --- part.relate: link two parts as related ---------------------------------

NOTE_LIMIT = 500


def _clean_relate(payload: Any) -> Payload:
    if not isinstance(payload, dict):
        raise _fail('Expected the part to link and a note.')
    return {
        'part': _positive_id(payload.get('part'), 'part'),
        'note': _text(payload.get('note', ''), 'note', NOTE_LIMIT),
    }


def _rows_relate(payload: Payload, current: Payload) -> list[Row]:
    from part.models import Part

    other = Part.objects.filter(pk=payload['part']).first()
    return [
        Row(
            'part',
            'Related part',
            '(not linked)',
            other.full_name if other else '(this part no longer exists)',
        ),
        Row('note', 'Note on the link', '', payload.get('note', ''), True, NOTE_LIMIT),
    ]


def _revise_relate(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    _unknown_rows(set(values) | skip, {'note'})
    note = '' if 'note' in skip else values.get('note', payload['note'])
    return {'part': payload['part'], 'note': note}


def related(part_id: int, other_id: int) -> bool:
    """Are the two parts already linked as related, in either direction?"""
    from part.models import PartRelated

    return (
        PartRelated.objects.filter(part_1_id=part_id, part_2_id=other_id).exists()
        or PartRelated.objects.filter(part_1_id=other_id, part_2_id=part_id).exists()
    )


def _apply_relate(part: Any, data: Payload, request: Any, current: Payload) -> None:
    from part.serializers import PartRelationSerializer

    if related(part.pk, data['part']):
        raise _fail('These two parts are already linked.', 'part')
    serializer = PartRelationSerializer(
        data={'part_1': part.pk, 'part_2': data['part'], 'note': data['note']},
        context={'request': request},
    )
    serializer.is_valid(raise_exception=True)
    serializer.save()


# --- bom.import: open InvenTree's importer with the columns matched -------------

BOM_MODEL = 'bomitem'
# The field of a BOM line that names the component. Without it there is no line.
BOM_COMPONENT = 'sub_part'
# The field that names the assembly. It is set to the part the import is for.
BOM_ASSEMBLY = 'part'
MAX_COLUMNS = 40


def bom_fields() -> dict[str, dict[str, Any]]:
    """The fields a BOM line can be imported with, as InvenTree's importer describes them."""
    from importer.models import DataImportSession

    described: dict[str, dict[str, Any]] = {}
    for name, info in DataImportSession(model_type=BOM_MODEL).available_fields().items():
        if name == BOM_ASSEMBLY:
            continue
        described[name] = {
            'field': name,
            'label': str(info.get('label') or name),
            'description': str(info.get('help_text') or ''),
            'required': bool(info.get('required')),
            'type': str(info.get('type') or ''),
            'lookup_fields': [str(option) for option in info.get('lookup_fields') or []],
        }
    return described


def _clean_bom_import(payload: Any) -> Payload:
    if not isinstance(payload, dict):
        raise _fail('Expected the file and its columns.')
    columns = payload.get('columns')
    if not isinstance(columns, list) or not columns:
        raise _fail('Expected a list of columns.')
    if len(columns) > MAX_COLUMNS:
        raise _fail(f'At most {MAX_COLUMNS} columns.')
    cleaned: list[Payload] = []
    fields: set[str] = set()
    titles: set[str] = set()
    for entry in columns:
        if not isinstance(entry, dict):
            raise _fail('Each column must be an object.')
        field = _text(entry.get('field'), 'field', 100, required=True)
        column = _text(entry.get('column'), 'column', 100, required=True)
        if field in fields or column in titles:
            raise _fail('A field or a column is used twice.')
        fields.add(field)
        titles.add(column)
        cleaned.append(
            {
                'field': field,
                'column': column,
                'lookup': _text(entry.get('lookup', ''), 'lookup', 100),
                'sample': str(entry.get('sample') or '')[:200],
            }
        )
    if BOM_COMPONENT not in fields:
        raise _fail('The column that names the component is needed.')
    header_row, lines = payload.get('header_row'), payload.get('lines', 0)
    for name, value in (('header_row', header_row), ('lines', lines)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise _fail('Must be a whole number.', name)
    return {
        'document': _positive_id(payload.get('document'), 'document'),
        'file_name': _text(payload.get('file_name', ''), 'file_name', 255),
        'header_row': header_row,
        'lines': lines,
        'columns': cleaned,
    }


def _rows_bom_import(payload: Payload, current: Payload) -> list[Row]:
    fields = bom_fields()
    shown: list[Row] = []
    for entry in payload.get('columns') or []:
        label = fields.get(entry['field'], {}).get('label') or entry['field']
        if entry.get('lookup'):
            label = f'{label} (found by {entry["lookup"]})'
        shown.append(
            Row(
                key=entry['field'],
                label=label,
                current=None,
                proposed=f'Column "{entry["column"]}"',
                note=f'For example: {entry["sample"]}' if entry.get('sample') else '',
                optional=entry['field'] != BOM_COMPONENT,
            )
        )
    return shown


def _revise_bom_import(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    columns = payload.get('columns') or []
    _unknown_rows(skip, {entry['field'] for entry in columns})
    if values:
        raise _fail(
            'The columns cannot be edited here. Change them on the import screen.', 'values'
        )
    if BOM_COMPONENT in skip:
        raise _fail('The column that names the component is needed.', 'skip')
    return {**payload, 'columns': [entry for entry in columns if entry['field'] not in skip]}


def _apply_bom_import(part: Any, data: Payload, request: Any, current: Payload) -> Payload:
    """Start an import session in InvenTree with the approved columns matched.

    Nothing is imported here. The session is opened on InvenTree's own import
    screen, where the person checks each line and imports it.
    """
    from django.core.files.base import ContentFile
    from importer.models import DataImportSession
    from part.models import BomItem

    from . import documents, files, tables
    from .models import AIDocument

    if not part.assembly:
        raise _fail('This part is not an assembly, so it has no BOM.', 'part')
    if not compat.user_can(request.user, BomItem, 'add'):
        raise PermissionDenied('You do not have permission to add BOM lines.')
    document = AIDocument.objects.filter(pk=data['document'], kind=AIDocument.Kind.TABLE).first()
    if document is None:
        raise _fail('The uploaded file is no longer available. Upload it again.', 'file')

    try:
        rows = tables.read_rows(documents.read(document), files.extension(document.name))
    except files.FileProblem as exc:
        raise _fail(exc.message, 'file') from exc
    if data['header_row'] >= len(rows):
        raise _fail('The file changed since the suggestion was made.', 'file')
    header = tables.titles(rows, data['header_row'])
    missing = [entry['column'] for entry in data['columns'] if entry['column'] not in header]
    if missing:
        raise _fail(f'The file has no column named {", ".join(missing)}.', 'file')
    wanted = {entry['field']: entry for entry in data['columns']}
    component = header.index(wanted[BOM_COMPONENT]['column'])
    lines = tables.data_rows(rows, data['header_row'], [component])
    if not lines:
        raise _fail('The file has no line with a part.', 'file')

    session = DataImportSession(
        model_type=BOM_MODEL,
        user=request.user,
        # Every line belongs to this assembly, whatever the file says.
        field_overrides={BOM_ASSEMBLY: part.pk},
    )
    if not session.check_import_permission(request.user):
        raise PermissionDenied('You do not have permission to import BOM lines.')
    session.data_file.save(
        f'bom-{part.pk}.csv', ContentFile(tables.to_csv(header, lines)), save=False
    )
    session.save()

    # InvenTree guessed a mapping from the titles. Replace it with the approved one.
    session.column_mappings.update(column='', lookup_field=None)
    for mapping in session.column_mappings.all():
        entry = wanted.get(mapping.field)
        if entry is None:
            continue
        mapping.column = entry['column']
        mapping.lookup_field = entry['lookup'] or None
        mapping.save()

    documents.discard(document)
    return {'import_session': session.pk, 'lines': len(lines)}


def _release_bom_import(payload: Payload) -> None:
    """A rejected import has no use for the uploaded file any more."""
    from . import documents
    from .models import AIDocument

    documents.discard(
        AIDocument.objects.filter(pk=payload.get('document'), kind=AIDocument.Kind.TABLE).first()
    )


# --- purchase_order.create: a draft purchase order for one supplier ---------

MAX_ORDER_LINES = 50
ORDER_DESCRIPTION = 'Suggested by the reorder advice of the AI assistant'


def _amount(value: Any, name: str) -> float:
    """A quantity above zero, from a number or from text a person typed."""
    try:
        number = float(str(value).strip().replace(',', '.'))
    except (TypeError, ValueError):
        raise _fail('Must be a number above zero.', name) from None
    if not 0 < number < 1e9:
        raise _fail('Must be a number above zero.', name)
    return int(number) if number == int(number) else round(number, 5)


def _price(value: Any, name: str) -> float:
    """The price of one unit: a number above zero."""
    try:
        number = float(str(value).strip().replace(',', '.'))
    except (TypeError, ValueError):
        raise _fail('Must be a price above zero.', name) from None
    if not 0 < number < 1e12:
        raise _fail('Must be a price above zero.', name)
    return round(number, 6)


def _day(value: Any, name: str) -> str:
    """A date written as YYYY-MM-DD."""
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        raise _fail('Must be a date written as YYYY-MM-DD.', name) from None


_CURRENCY = re.compile('^[A-Z]{3}$')
REFERENCE_LIMIT = 64
DESCRIPTION_LIMIT = 250


def _order_head(payload: Payload) -> Payload:
    """What an order carries besides its lines. Only what was given is kept.

    ``reference`` is the other side's number for the order: the supplier's
    quote number, or the customer's purchase order number.
    """
    head: Payload = {}
    if payload.get('currency'):
        currency = _text(payload['currency'], 'currency', 3).upper()
        if not _CURRENCY.match(currency):
            raise _fail('Must be a currency code of three letters.', 'currency')
        head['currency'] = currency
    for name, limit in (('reference', REFERENCE_LIMIT), ('description', DESCRIPTION_LIMIT)):
        if payload.get(name):
            head[name] = _text(payload[name], name, limit)
    if payload.get('target_date'):
        head['target_date'] = _day(payload['target_date'], 'target_date')
    return head


def _line_note(line: Payload, currency: str) -> str:
    """The note of an order line as a person reads it: the price first."""
    price = f'Unit price {money(line["price"], currency)}.' if line.get('price') else ''
    return ' '.join(piece for piece in (price, line.get('note', '')) if piece)


def _created_by(order: Any, user: Any) -> None:
    """Name the approving person as the creator, where InvenTree left it open."""
    if getattr(order, 'created_by_id', True) is None:
        order.created_by = user
        order.save()


def _clean_purchase_order(payload: Any) -> Payload:
    lines = payload.get('lines') if isinstance(payload, dict) else None
    if not isinstance(lines, list) or not lines:
        raise _fail('Expected the lines of the order.')
    if len(lines) > MAX_ORDER_LINES:
        raise _fail(f'At most {MAX_ORDER_LINES} lines.')
    cleaned = []
    seen: set[int] = set()
    for line in lines:
        if not isinstance(line, dict):
            raise _fail('Each line must be an object.')
        supplier_part = _positive_id(line.get('supplier_part'), 'supplier_part')
        if supplier_part in seen:
            raise _fail('The same supplier part is on two lines.')
        seen.add(supplier_part)
        entry = {
            'supplier_part': supplier_part,
            'quantity': _amount(line.get('quantity'), 'quantity'),
            'note': _text(line.get('note', ''), 'note', NOTE_LIMIT),
        }
        if line.get('price'):
            # A line from a quote carries the quoted price.
            entry['price'] = _price(line['price'], 'price')
        cleaned.append(entry)
    return {**_order_head(payload), 'lines': cleaned}


def _order_key(line: Payload) -> str:
    return f'line-{line["supplier_part"]}'


def _rows_purchase_order(payload: Payload, current: Payload) -> list[Row]:
    from company.models import SupplierPart

    from .forecast import n

    lines = payload.get('lines') or []
    known = {
        row.pk: row
        for row in SupplierPart.objects.filter(
            pk__in=[line['supplier_part'] for line in lines]
        ).select_related('part')
    }
    rows = []
    for line in lines:
        source = known.get(line['supplier_part'])
        if source is None:
            label = '(this supplier part no longer exists)'
        else:
            label = f'{source.part.name} ({source.SKU})'
            pack = float(getattr(source, 'pack_quantity_native', 1) or 1)
            if pack != 1:
                label += f', packs of {n(pack)}'
        rows.append(
            Row(
                key=_order_key(line),
                label=label,
                current=None,
                proposed=n(line['quantity']),
                editable=True,
                limit=12,
                note=_line_note(line, payload.get('currency', '')),
                optional=len(lines) > 1,
            )
        )
    return rows


def _revise_purchase_order(payload: Payload, values: dict[str, str], skip: set[str]) -> Payload:
    lines = payload.get('lines') or []
    _unknown_rows(set(values) | skip, {_order_key(line) for line in lines})
    kept = []
    for line in lines:
        key = _order_key(line)
        if key in skip:
            continue
        quantity = _amount(values[key], 'values') if key in values else line['quantity']
        kept.append({**line, 'quantity': quantity})
    _some_left(kept)
    return {**payload, 'lines': kept}


def _apply_purchase_order(supplier: Any, data: Payload, request: Any, current: Payload) -> Payload:
    """Create the purchase order, as a draft that is not yet placed."""
    from company.models import SupplierPart
    from order.serializers import PurchaseOrderLineItemSerializer, PurchaseOrderSerializer

    wanted = [line['supplier_part'] for line in data['lines']]
    valid = set(
        SupplierPart.objects.filter(pk__in=wanted, supplier=supplier, active=True).values_list(
            'pk', flat=True
        )
    )
    if len(valid) != len(wanted):
        raise _fail(
            'A line of this suggestion can no longer be ordered from this supplier. '
            'Leave it out, or run the reorder advice again.',
            'skip',
        )
    context = {'request': request}
    head = {'supplier': supplier.pk, 'description': data.get('description') or ORDER_DESCRIPTION}
    if data.get('reference'):
        head['supplier_reference'] = data['reference']
    if data.get('currency'):
        head['order_currency'] = data['currency']
    order = PurchaseOrderSerializer(data=head, context=context)
    order.is_valid(raise_exception=True)
    made = order.save()
    _created_by(made, request.user)
    for line in data['lines']:
        values = {'order': made.pk, 'part': line['supplier_part'], 'quantity': line['quantity']}
        if line.get('price'):
            values['purchase_price'] = line['price']
            if data.get('currency'):
                values['purchase_price_currency'] = data['currency']
        row = PurchaseOrderLineItemSerializer(data=values, context=context)
        row.is_valid(raise_exception=True)
        row.save()
    return {'purchase_order': made.pk, 'reference': made.reference}


KINDS: dict[str, Kind] = {
    kind.key: kind
    for kind in (
        Kind(
            key='part.update',
            model_type='part',
            permission='change',
            clean=_clean_part_update,
            rows=_rows_part_update,
            revise=_revise_part_update,
            apply=_apply_part_update,
        ),
        Kind(
            key='part.parameters',
            model_type='part',
            permission='change',
            clean=_clean_parameters,
            rows=_rows_parameters,
            revise=_revise_parameters,
            apply=_apply_parameters,
        ),
        Kind(
            key='part.relate',
            model_type='part',
            permission='change',
            clean=_clean_relate,
            rows=_rows_relate,
            revise=_revise_relate,
            apply=_apply_relate,
        ),
        Kind(
            key='bom.import',
            model_type='part',
            permission='change',
            clean=_clean_bom_import,
            rows=_rows_bom_import,
            revise=_revise_bom_import,
            apply=_apply_bom_import,
            release=_release_bom_import,
        ),
        Kind(
            key='purchase_order.create',
            model_type='company',
            permission='add',
            clean=_clean_purchase_order,
            rows=_rows_purchase_order,
            revise=_revise_purchase_order,
            apply=_apply_purchase_order,
            access='purchaseorder',
        ),
    )
}


def rows(proposal: AIProposal) -> list[dict[str, Any]]:
    """The proposal as rows for the user interface."""
    kind = KINDS.get(proposal.kind)
    if kind is None:
        return []
    return [asdict(row) for row in kind.rows(proposal.payload or {}, proposal.current or {})]


def create(
    *,
    job: AIJob,
    kind: str,
    model_id: int,
    title: str,
    payload: Payload,
    current: Payload | None = None,
    summary: str = '',
    confidence: str = '',
    slot: str = '',
) -> AIProposal:
    """Store a suggestion. An older undecided one in the same slot is retired."""
    spec = KINDS[kind]
    data = spec.clean(payload)
    same = {
        'feature': job.feature,
        'kind': kind,
        'model_type': spec.model_type,
        'model_id': model_id,
        'slot': slot,
    }
    with transaction.atomic():
        AIProposal.objects.filter(status=Status.PENDING, **same).update(
            status=Status.SUPERSEDED, decided=timezone.now()
        )
        return AIProposal.objects.create(
            job=job,
            title=title[:200],
            summary=summary,
            confidence=confidence,
            payload=data,
            current=current or {},
            created_by=job.user,
            **same,
        )


def retire_others(job: AIJob, kind: str, model_id: int, keep: list[int]) -> int:
    """Retire the undecided proposals an earlier run of this feature left on a record.

    Used by features that make several proposals per run (one per matching
    part): a new check replaces the open suggestions of the previous check.
    Returns how many were retired.
    """
    return (
        AIProposal.objects.filter(
            status=Status.PENDING,
            feature=job.feature,
            kind=kind,
            model_type=KINDS[kind].model_type,
            model_id=model_id,
        )
        .exclude(pk__in=keep)
        .update(status=Status.SUPERSEDED, decided=timezone.now())
    )


def retire_stale(job: AIJob, kind: str, keep: list[int]) -> int:
    """Retire every undecided proposal of this feature and kind that a new run did not make.

    Used by a feature that looks at everything at once (the reorder advice):
    its new run replaces all open suggestions of the run before.
    """
    return (
        AIProposal.objects.filter(status=Status.PENDING, feature=job.feature, kind=kind)
        .exclude(pk__in=keep)
        .update(status=Status.SUPERSEDED, decided=timezone.now())
    )


def hidden_kinds(user: Any) -> list[str]:
    """Kinds of proposal this user may not see.

    A kind can hang on one record and be about another: a suggested purchase
    order hangs on its supplier. Viewing the supplier is not enough to see it.
    """
    return [
        kind.key
        for kind in KINDS.values()
        if kind.access and not compat.user_can(user, records.model_class(kind.access), 'view')
    ]


def can_decide(user: Any, proposal: AIProposal) -> bool:
    """May this user approve or reject the proposal?"""
    kind = KINDS.get(proposal.kind)
    if kind is None:
        return False
    model = records.model_class(kind.access or kind.model_type)
    return compat.user_can(user, model, kind.permission)


def _locked(proposal_id: Any, user: Any) -> tuple[AIProposal, Kind]:
    proposal = AIProposal.objects.select_for_update().filter(pk=proposal_id).first()
    if proposal is None or proposal.kind not in KINDS:
        raise NotFound('No such proposal.')
    if not can_decide(user, proposal):
        raise PermissionDenied('You do not have permission to decide this proposal.')
    if proposal.status != Status.PENDING:
        raise Conflict()
    return proposal, KINDS[proposal.kind]


def approve(
    proposal_id: Any,
    request: Any,
    values: dict[str, str] | None = None,
    skip: list[str] | None = None,
) -> AIProposal:
    """Write the change as the requesting user and mark the proposal approved.

    ``values`` holds the person's edits by row key, and ``skip`` the rows to
    leave out. If InvenTree rejects a value, the error is raised, nothing is
    written and the proposal stays pending. If the record is gone, the
    proposal is marked failed and returned.
    """
    with transaction.atomic():
        proposal, kind = _locked(proposal_id, request.user)
        data = proposal.payload
        if values or skip:
            data = kind.revise(data, dict(values or {}), set(skip or []))
        data = kind.clean(data)
        model = records.model_class(kind.model_type)
        instance = model.objects.filter(pk=proposal.model_id).first()
        proposal.decided_by = request.user
        proposal.decided = timezone.now()
        if instance is None:
            proposal.status = Status.FAILED
            proposal.error = 'The record no longer exists.'
        else:
            try:
                made = kind.apply(instance, data, request, proposal.current or {})
            except DjangoValidationError as exc:
                raise ValidationError(as_serializer_error(exc)) from exc
            proposal.status = Status.APPROVED
            proposal.applied = {**data, **made} if made else data
        proposal.save()
        return proposal


def reject(proposal_id: Any, request: Any) -> AIProposal:
    """Mark the proposal rejected. Nothing is written to the record."""
    with transaction.atomic():
        proposal, kind = _locked(proposal_id, request.user)
        proposal.status = Status.REJECTED
        proposal.decided_by = request.user
        proposal.decided = timezone.now()
        proposal.save()
    if kind.release is not None:
        kind.release(proposal.payload or {})
    return proposal


# The kinds of the order features are written in a module of their own, which
# builds on the helpers above. It is imported here, at the end, for that reason.
from . import order_proposals  # noqa: E402

KINDS.update({kind.key: kind for kind in order_proposals.KINDS})
