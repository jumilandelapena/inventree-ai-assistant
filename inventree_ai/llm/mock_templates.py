"""Mock answer for the template task (feature 24).

The mock cannot understand a request. It looks for words it knows ("QR",
"serial", "location") and builds a plain template from fixed pieces: a code
and a few lines of text for a label, a table of details and a table of lines
for a report. What it writes passes the same checks as a draft of the model.
"""

from __future__ import annotations

import re
from typing import Any

from .mock import MOCK_NOTE

NUMBER = 'number'
DATE = 'date'
MONEY = 'money'

# Per record type: the words that ask for a field, its label, what the
# template reads, and how the value is written. The first two are the default.
FIELDS: dict[str, list[tuple[tuple[str, ...], str, str, str]]] = {
    'part': [
        (('name',), 'Name', 'part.name', ''),
        (('ipn', 'part number', 'internal number'), 'IPN', 'part.IPN', ''),
        (('description',), 'Description', 'part.description', ''),
        (('category',), 'Category', 'part.category.name', ''),
        (('revision',), 'Revision', 'part.revision', ''),
        (('unit',), 'Units', 'part.units', ''),
    ],
    'stockitem': [
        (('name', 'part'), 'Part', 'part.name', ''),
        (('quantity', 'qty', 'amount'), 'Quantity', 'quantity', NUMBER),
        (('ipn', 'part number'), 'IPN', 'ipn', ''),
        (('serial',), 'Serial', 'serial', ''),
        (('batch', 'lot'), 'Batch', 'batch', ''),
        (('location', 'where'), 'Location', 'item.location.name', ''),
        (('expiry', 'expires', 'best before'), 'Expires', 'item.expiry_date', DATE),
    ],
    'stocklocation': [
        (('name',), 'Name', 'location.name', ''),
        (('path',), 'Path', 'location.pathstring', ''),
        (('description',), 'Description', 'location.description', ''),
    ],
    'buildline': [
        (('name', 'part'), 'Part', 'part.name', ''),
        (('quantity', 'qty', 'amount'), 'Quantity', 'quantity', NUMBER),
        (('ipn', 'part number'), 'IPN', 'part.IPN', ''),
        (('allocated',), 'Allocated', 'allocated_quantity', NUMBER),
        (('build', 'order'), 'Build order', 'build.reference', ''),
    ],
    'build': [
        (('part', 'name'), 'Part', 'part.full_name', ''),
        (('quantity', 'qty', 'amount'), 'Quantity', 'quantity', NUMBER),
        (('reference', 'number'), 'Reference', 'reference', ''),
        (('target', 'due'), 'Target date', 'build.target_date', DATE),
        (('created', 'creation'), 'Created', 'build.creation_date', DATE),
        (('responsible', 'owner'), 'Responsible', 'build.responsible', ''),
    ],
    'purchaseorder': [
        (('supplier',), 'Supplier', 'supplier.name', ''),
        (('description',), 'Description', 'description', ''),
        (('reference', 'number'), 'Reference', 'reference', ''),
        (('target', 'due'), 'Target date', 'order.target_date', DATE),
        (('created', 'creation'), 'Created', 'order.creation_date', DATE),
        (('total', 'price', 'cost'), 'Total', 'order.total_price', MONEY),
    ],
    'salesorder': [
        (('customer',), 'Customer', 'customer.name', ''),
        (('description',), 'Description', 'description', ''),
        (('reference', 'number'), 'Reference', 'reference', ''),
        (('customer reference',), 'Customer reference', 'order.customer_reference', ''),
        (('target', 'due'), 'Target date', 'order.target_date', DATE),
        (('created', 'creation'), 'Created', 'order.creation_date', DATE),
        (('total', 'price'), 'Total', 'order.total_price', MONEY),
    ],
    'returnorder': [
        (('customer',), 'Customer', 'customer.name', ''),
        (('description',), 'Description', 'description', ''),
        (('reference', 'number'), 'Reference', 'reference', ''),
        (('target', 'due'), 'Target date', 'order.target_date', DATE),
        (('created', 'creation'), 'Created', 'order.creation_date', DATE),
    ],
    'salesordershipment': [
        (('order',), 'Order', 'order.reference', ''),
        (('tracking',), 'Tracking number', 'tracking_number', ''),
        (('reference', 'number'), 'Reference', 'reference', ''),
        (('shipped', 'date'), 'Shipped', 'shipment.shipment_date', DATE),
    ],
    'company': [
        (('name',), 'Name', 'name', ''),
        (('description',), 'Description', 'description', ''),
        (('email', 'mail'), 'Email', 'email', ''),
        (('phone',), 'Phone', 'phone', ''),
        (('website', 'web'), 'Website', 'website', ''),
    ],
    'transferorder': [
        (('from', 'source'), 'From', 'take_from.pathstring', ''),
        (('to', 'destination'), 'To', 'destination.pathstring', ''),
        (('description',), 'Description', 'description', ''),
        (('reference', 'number'), 'Reference', 'reference', ''),
    ],
}

# The heading of a report.
TITLES = {
    'part': 'part.full_name',
    'stockitem': 'part.full_name',
    'stocklocation': 'location.name',
    'buildline': 'part.full_name',
    'company': 'name',
}

# Per record type: the list a report can show as a table, what it is called,
# and the columns (heading, what is read, how it is written).
LINES: dict[str, tuple[str, str, list[tuple[str, str, str]]]] = {
    'purchaseorder': (
        'lines.all',
        'Lines',
        [
            ('Part', 'line.part.part.full_name', ''),
            ('SKU', 'line.part.SKU', ''),
            ('Quantity', 'line.quantity', NUMBER),
            ('Received', 'line.received', NUMBER),
        ],
    ),
    'salesorder': (
        'lines.all',
        'Lines',
        [
            ('Part', 'line.part.full_name', ''),
            ('Quantity', 'line.quantity', NUMBER),
            ('Shipped', 'line.shipped', NUMBER),
        ],
    ),
    'returnorder': (
        'lines.all',
        'Returned items',
        [
            ('Part', 'line.item.part.full_name', ''),
            ('Serial', 'line.item.serial', ''),
            ('Reference', 'line.reference', ''),
        ],
    ),
    'stocklocation': (
        'stock_items.all',
        'Stock',
        [
            ('Part', 'line.part.full_name', ''),
            ('IPN', 'line.part.IPN', ''),
            ('Quantity', 'line.quantity', NUMBER),
            ('Batch', 'line.batch', ''),
        ],
    ),
    'part': (
        'bom_items.all',
        'Bill of materials',
        [
            ('Part', 'line.sub_part.full_name', ''),
            ('Quantity', 'line.quantity', NUMBER),
            ('Reference', 'line.reference', ''),
        ],
    ),
    'build': (
        'line_items.all',
        'Lines',
        [
            ('Part', 'line.bom_item.sub_part.full_name', ''),
            ('Quantity', 'line.quantity', NUMBER),
        ],
    ),
}

_NO_CODE = re.compile(
    r'\b(?:no|without)(?: an?| the| any)? (?:qr|bar ?code|code|data ?matrix)|text only'
)
_NO_LINES = re.compile(r'\b(?:no|without)(?: the| any)? (?:lines|items|table)|summary only')
_BIG = re.compile(r'\b(?:big|large|huge)')


def _asks(request: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf'\b{re.escape(word)}', request) for word in words)


def _value(expression: str, how: str) -> str:
    """One value, written the way its kind needs."""
    if how == NUMBER:
        return f'{{{{ {expression}|floatformat:"-2" }}}}'
    if how == DATE:
        return f'{{{{ {expression}|date:"Y-m-d" }}}}'
    if how == MONEY:
        return f'{{% if {expression} %}}{{% render_currency {expression} %}}{{% endif %}}'
    # A field that is not filled in prints as nothing, not as the word "None".
    return f'{{{{ {expression}|default_if_none:"" }}}}'


def _code(request: str, given: set[str]) -> str:
    """Which code the request asks for: 'qrcode', 'barcode', 'datamatrix' or ''."""
    if 'qr_data' not in given or _NO_CODE.search(request):
        return ''
    if re.search(r'data ?matrix', request):
        return 'datamatrix'
    if re.search(r'\bbar ?code|code ?128', request):
        return 'barcode'
    if re.search(r'\bqr\b', request):
        return 'qrcode'
    return ''


def _fields(request: str, model: str) -> tuple[list[tuple[str, str, str]], bool]:
    """The fields the request names, or the default two. Says whether any was named."""
    table = FIELDS[model]
    picked = [
        (label, expression, how) for words, label, expression, how in table if _asks(request, words)
    ]
    if picked:
        return picked, True
    return [(label, expression, how) for _words, label, expression, how in table[:2]], False


def _plain(label: str) -> str:
    """A label inside a sentence: "Part" becomes "part", "IPN" stays as it is."""
    return label if label.isupper() else label.lower()


_CODE_NAMES = {'qrcode': 'a QR code', 'barcode': 'a barcode', 'datamatrix': 'a Data Matrix code'}


def _label(request: str, model: str, given: set[str]) -> tuple[str, str, bool]:
    """A label: a code when there is one to draw, and a few lines of text."""
    fields, named = _fields(request, model)
    # A label without a word on the code gets a QR code, as InvenTree's own do.
    code = _code(request, given) or (
        'qrcode' if 'qr_data' in given and not _NO_CODE.search(request) else ''
    )
    wide = code == 'barcode'
    main = '12pt' if _BIG.search(request) else '10pt'

    style = []
    if code and wide:
        style.append(
            '.code {\n    position: absolute;\n    left: 5%;\n    bottom: 1mm;\n'
            '    width: 90%;\n    height: 8mm;\n}'
        )
    elif code:
        style.append(
            '.code {\n    position: absolute;\n    left: 0mm;\n    top: 0mm;\n'
            '    {% localize off %}\n    height: {{ height }}mm;\n    width: {{ height }}mm;\n'
            '    {% endlocalize %}\n}'
        )
    left = (
        '    {% localize off %}\n    left: {{ height }}mm;\n    {% endlocalize %}'
        if code and not wide
        else '    left: 1mm;'
    )
    style.append(
        f'.text {{\n    position: absolute;\n{left}\n    top: 1mm;\n    padding-left: 1mm;\n'
        '    font-family: Arial, Helvetica, sans-serif;\n    font-size: 8pt;\n'
        '    line-height: 1.3;\n}'
    )
    style.append(f'.main {{\n    font-size: {main};\n    font-weight: bold;\n}}')

    rows = []
    for index, (label, expression, how) in enumerate(fields):
        if index == 0:
            rows.append(f"    <div class='main'>{_value(expression, how)}</div>")
        else:
            rows.append(f'    <div>{label}: {_value(expression, how)}</div>')
    body = []
    if code:
        body.append(f"<img class='code' alt='Code' src='{{% {code} qr_data %}}'>")
    body.append("<div class='text'>\n" + '\n'.join(rows) + '\n</div>')

    libraries = 'l10n i18n barcode'
    if any(how == MONEY for _label_, _expression, how in fields):
        libraries += ' report'
    text = (
        '{% extends "label/label_base.html" %}\n\n'
        f'{{% load {libraries} %}}\n\n'
        '{% block style %}\n\n' + '\n\n'.join(style) + '\n\n{% endblock style %}\n\n'
        '{% block content %}\n\n' + '\n\n'.join(body) + '\n\n{% endblock content %}\n'
    )
    shown = ', '.join(_plain(label) for label, _expression, _how in fields)
    where = 'under the text' if wide else 'on the left'
    what = f'with {_CODE_NAMES[code]} {where} and' if code else 'with'
    return text, f'{what} these fields: {shown}', named


def _report(request: str, model: str, given: set[str]) -> tuple[str, str, bool]:
    """A report: a heading, a table of details and, where there is one, a table of lines."""
    fields, named = _fields(request, model)
    code = _code(request, given)
    title = TITLES.get(model, 'title')
    lines = None if _NO_LINES.search(request) else LINES.get(model)

    style = [
        'h2 {\n    margin-bottom: 4mm;\n}',
        'table {\n    width: 100%;\n    border-collapse: collapse;\n    margin-bottom: 6mm;\n}',
        'th, td {\n    text-align: left;\n    padding: 1.5mm 2mm;\n'
        '    border-bottom: 0.2mm solid #999;\n}',
        '.details th {\n    width: 35%;\n}',
    ]
    if code:
        style.append('.code {\n    float: right;\n    width: 25mm;\n    height: 25mm;\n}')

    body = []
    if code:
        body.append(f"<img class='code' alt='Code' src='{{% {code} qr_data %}}'>")
    body.append(f'<h2>{{{{ {title} }}}}</h2>')
    details = '\n'.join(
        f'    <tr><th>{label}</th><td>{_value(expression, how)}</td></tr>'
        for label, expression, how in fields
    )
    body.append(f"<table class='details'>\n{details}\n</table>")
    if lines:
        source, heading, columns = lines
        head = ''.join(f'<th>{name}</th>' for name, _expression, _how in columns)
        cells = ''.join(f'<td>{_value(expression, how)}</td>' for _name, expression, how in columns)
        body.append(
            f'<h3>{heading}</h3>\n'
            "<table class='lines'>\n"
            f'    <thead><tr>{head}</tr></thead>\n'
            '    <tbody>\n'
            f'    {{% for line in {source} %}}\n'
            f'    <tr>{cells}</tr>\n'
            '    {% empty %}\n'
            f"    <tr><td colspan='{len(columns)}'>Nothing to show.</td></tr>\n"
            '    {% endfor %}\n'
            '    </tbody>\n'
            '</table>'
        )

    libraries = 'i18n report' + (' barcode' if code else '')
    text = (
        '{% extends "report/inventree_report_base.html" %}\n\n'
        f'{{% load {libraries} %}}\n\n'
        '{% block style %}\n\n' + '\n\n'.join(style) + '\n\n{% endblock style %}\n\n'
        '{% block page_content %}\n\n' + '\n\n'.join(body) + '\n\n{% endblock page_content %}\n'
    )
    shown = ', '.join(_plain(label) for label, _expression, _how in fields)
    said = f'with a heading and these details: {shown}'
    if lines:
        said += f', then a table of {lines[1].lower()}'
    if code:
        said += f', and {_CODE_NAMES[code]} in the corner'
    return text, said, named


def template_draft(facts: dict[str, Any]) -> dict[str, Any]:
    """A plain label or report built from the words of the request."""
    kind = str(facts.get('kind') or '')
    model = str(facts.get('record_type') or '')
    name = str(facts.get('record_label') or model)
    request = ' '.join(str(facts.get('request') or '').lower().split())
    if kind not in ('label', 'report') or model not in FIELDS or len(request) < 3:
        return {
            'can_draft': False,
            'template': '',
            'explanation': (f'The mock has no pieces to build this template from. {MOCK_NOTE}'),
            'confidence': 'low',
        }
    given = {str(item.get('name') or '') for item in facts.get('variables') or []}
    build = _label if kind == 'label' else _report
    text, said, named = build(request, model, given)

    size = facts.get('size') or {}
    if kind == 'label' and size.get('width_mm') and size.get('height_mm'):
        what = f'A {size["width_mm"]:g} x {size["height_mm"]:g} mm label for a {name.lower()}'
    else:
        what = f'A {kind} for a {name.lower()}'
    explanation = f'{what}, {said}.'
    if not named:
        explanation += ' The request names no field the mock knows, so it shows the usual ones.'
    if str(facts.get('current_template') or '').strip():
        explanation += ' It is a new template: the mock does not change the one in the editor.'
    return {
        'can_draft': True,
        'template': text,
        'explanation': f'{explanation} {MOCK_NOTE}',
        'confidence': 'medium' if named else 'low',
    }
