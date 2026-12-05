"""Rules for a drafted label or report template. Pure Python, no Django.

Feature 24 lets a person ask for a template in plain words. A template is
code: InvenTree runs it on the server every time a label or a report is
printed. So a draft is read here before anybody sees it.

A draft may build on InvenTree's own base templates, use the tags on a fixed
list and read fields of the record. It may not pull in files, look around the
database, send anything to another computer, or name something that changes a
record. Whatever breaks one of these rules is a *problem* and the draft is
not shown. Whatever is only likely to be a mistake is a *warning* and is
shown with it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LABEL = 'label'
REPORT = 'report'
KINDS = (LABEL, REPORT)

# Longest draft that is accepted, in characters.
MAX_TEMPLATE = 20_000

LABEL_BASE = 'label/label_base.html'
REPORT_BASE = 'report/inventree_report_base.html'
ORDER_BASE = 'report/inventree_order_report_base.html'

# What a draft may extend, and the blocks each base has. A block with another
# name is ignored by Django without a word, so its content would never print.
_REPORT_BLOCKS = (
    'page_style',
    'page_size',
    'page_margin',
    'top_left',
    'top_center',
    'top_right',
    'bottom_left',
    'bottom_center',
    'bottom_right',
    'body_style',
    'header_style',
    'content_style',
    'footer_style',
    'style',
    'header_content',
    'page_content',
    'footer_content',
)
BLOCKS = {
    LABEL_BASE: ('page_style', 'body_style', 'style', 'content'),
    REPORT_BASE: _REPORT_BLOCKS,
    ORDER_BASE: _REPORT_BLOCKS,
}
BASES = {LABEL: (LABEL_BASE,), REPORT: (REPORT_BASE, ORDER_BASE)}

# Tag libraries a draft may load.
LIBRARIES = ('l10n', 'i18n', 'barcode', 'report', 'inventree_extras')

# Tags that open a block, and the tag that closes each.
PAIRS = {
    'if': 'endif',
    'for': 'endfor',
    'block': 'endblock',
    'with': 'endwith',
    'localize': 'endlocalize',
    'comment': 'endcomment',
    'spaceless': 'endspaceless',
    'ifchanged': 'endifchanged',
}
_MIDDLE = {'elif': 'if', 'else': ('if', 'for', 'ifchanged'), 'empty': 'for'}

# Tags that draw a picture. Only these may fill the ``src`` of an image.
IMAGE_TAGS = (
    'qrcode',
    'barcode',
    'datamatrix',
    'part_image',
    'company_image',
    'logo_image',
)

# Every tag a draft may use, apart from the block tags above.
SIMPLE_TAGS = (
    'extends',
    'load',
    'trans',
    'translate',
    'now',
    'cycle',
    'firstof',
    *IMAGE_TAGS,
    'clean_barcode',
    'parameter',
    'parameter_value',
    'part_parameter',
    'render_currency',
    'format_number',
    'format_date',
    'format_datetime',
    'decimal',
    'render_date',
    'add',
    'subtract',
    'multiply',
    'divide',
    'modulo',
    'getindex',
    'getkey',
    'uppercase',
    'lowercase',
    'titlecase',
    'strip',
    'replace',
    'truncate',
    'join',
    'split',
    'length',
    'first',
    'last',
    'reverse',
    'order_queryset',
    'filter_queryset',
    'internal_link',
    'icon',
    'include_icon_fonts',
)
TAGS = frozenset(
    [*SIMPLE_TAGS, *PAIRS, *PAIRS.values(), *_MIDDLE],
)

# Tags that exist but are not for a draft, with the reason a person is given.
BLOCKED_TAGS = {
    'include': 'it pulls in another file',
    'ssi': 'it pulls in another file',
    'debug': 'it prints everything the server knows',
    'filter_db_model': 'it reads any table of the database',
    'raise_error': 'it stops the print on purpose',
    'asset': 'it needs the name of a file on the server',
    'uploaded_image': 'it needs the name of a file on the server',
    'encode_svg_image': 'it needs the name of a file on the server',
    'autoescape': 'it switches off the escaping of text',
    'render_html_text': 'it prints text from a record as HTML',
    'verbatim': 'a draft has no use for it',
    'setting_object': 'it reads the settings of the server',
    'settings_value': 'it reads the settings of the server',
    'csrf_token': 'a draft has no use for it',
    'url': 'a draft has no use for it',
    'static': 'it needs the name of a file on the server',
}

FILTERS = frozenset(
    [
        'add',
        'capfirst',
        'center',
        'cut',
        'date',
        'default',
        'default_if_none',
        'escape',
        'first',
        'floatformat',
        'join',
        'last',
        'length',
        'linebreaksbr',
        'ljust',
        'lower',
        'pluralize',
        'rjust',
        'slice',
        'stringformat',
        'striptags',
        'time',
        'title',
        'truncatechars',
        'truncatewords',
        'unlocalize',
        'localize',
        'upper',
        'yesno',
    ],
)

# Names InvenTree gives every template, and the ones only a label or a report has.
COMMON = {
    'base_url': 'address of this InvenTree site',
    'date': 'today, as a date',
    'datetime': 'now, as date and time',
    'template_name': 'name of this template',
    'template_description': 'description of this template',
    'template_revision': 'how often this template was changed',
    'user': 'the person who prints',
    'internal_company': 'the company that runs this InvenTree, when one is set',
}
EXTRA = {
    LABEL: {
        'width': 'width of the label in mm',
        'height': 'height of the label in mm',
        'page_style': 'the page rule for the label size, used by the base template',
    },
    REPORT: {
        'page_size': 'paper size, such as A4',
        'landscape': 'true when the page is turned on its side',
        'merge': 'true when one report covers several records',
    },
}

# Names InvenTree gives a template of each record type (version 1.7). The
# feature adds what the running InvenTree says it gives, so a newer version
# is not held back by this table.
VARIABLES: dict[str, dict[str, str]] = {
    'part': {
        'part': 'the part',
        'name': 'name of the part',
        'IPN': 'internal part number',
        'description': 'description of the part',
        'revision': 'revision code',
        'category': 'category of the part, may be empty',
        'parameters': 'parameters by name, as a dictionary',
        'bom_items': 'lines of its bill of materials (use .all)',
        'qr_data': 'text for a QR code or barcode of the part',
        'qr_url': 'web address of the part, for a QR code',
        'test_templates': 'test templates by key, as a dictionary',
        'test_template_list': 'test templates, as a list',
    },
    'stockitem': {
        'item': 'the stock item',
        'stock_item': 'the stock item (same as item)',
        'part': 'the part of the stock item',
        'name': 'name of the part',
        'ipn': 'internal part number of the part',
        'quantity': 'quantity of the stock item',
        'serial': 'serial number, may be empty',
        'batch': 'batch code, may be empty',
        'barcode_data': 'barcode that was assigned to the item, may be empty',
        'barcode_hash': 'hash of that barcode',
        'qr_data': 'text for a QR code or barcode of the item',
        'qr_url': 'web address of the item, for a QR code',
        'parameters': 'parameters of the part by name, as a dictionary',
        'child_items': 'stock items split off this one (use .all)',
        'installed_items': 'stock items installed in this one',
        'tests': 'test results by key, as a dictionary',
        'results': 'test results by key, as a dictionary',
        'result_list': 'test results, as a list',
        'test_keys': 'keys of all tests',
        'test_templates': 'test templates by key, as a dictionary',
        'test_template_list': 'test templates, as a list',
    },
    'stocklocation': {
        'location': 'the stock location',
        'stock_location': 'the stock location (same as location)',
        'parent': 'the location above it, may be empty',
        'stock_items': 'stock items in the location (use .all)',
        'qr_data': 'text for a QR code or barcode of the location',
    },
    'build': {
        'build': 'the build order',
        'part': 'the part that is built',
        'reference': 'reference of the build order',
        'title': 'title of the build order',
        'quantity': 'quantity to build',
        'bom_items': 'lines of the bill of materials (use .all)',
        'line_items': 'lines of the build order (use .all)',
        'build_outputs': 'outputs of the build order (use .all)',
    },
    'buildline': {
        'build_line': 'the line of the build order',
        'build': 'the build order',
        'part': 'the part the line needs',
        'bom_item': 'the line of the bill of materials',
        'quantity': 'quantity the line needs',
        'allocated_quantity': 'quantity allocated so far',
        'allocations': 'stock allocated to the line',
    },
    'company': {
        'company': 'the company',
        'name': 'name of the company',
        'description': 'description of the company',
        'address': 'primary address, may be empty',
        'email': 'email address',
        'phone': 'phone number',
        'website': 'web address',
    },
    'purchaseorder': {
        'order': 'the purchase order',
        'reference': 'reference of the order',
        'title': 'title of the order',
        'description': 'description of the order',
        'supplier': 'the supplier, may be empty',
        'lines': 'lines of the order (use .all)',
        'extra_lines': 'extra lines such as shipping (use .all)',
    },
    'salesorder': {
        'order': 'the sales order',
        'reference': 'reference of the order',
        'title': 'title of the order',
        'description': 'description of the order',
        'customer': 'the customer, may be empty',
        'lines': 'lines of the order (use .all)',
        'extra_lines': 'extra lines such as shipping (use .all)',
    },
    'returnorder': {
        'order': 'the return order',
        'reference': 'reference of the order',
        'title': 'title of the order',
        'description': 'description of the order',
        'customer': 'the customer, may be empty',
        'lines': 'returned items (use .all)',
        'extra_lines': 'extra lines such as shipping (use .all)',
    },
    'salesordershipment': {
        'shipment': 'the shipment',
        'order': 'the sales order',
        'reference': 'reference of the shipment',
        'title': 'title of the shipment',
        'address': 'address it is sent to, may be empty',
        'tracking_number': 'tracking number, may be empty',
        'allocations': 'stock in the shipment (use .all)',
    },
    'transferorder': {
        'order': 'the transfer order',
        'reference': 'reference of the order',
        'title': 'title of the order',
        'description': 'description of the order',
        'take_from': 'location the stock is taken from',
        'destination': 'location the stock goes to',
        'consume': 'true when the stock is used up',
        'lines': 'lines of the order (use .all)',
        'extra_lines': 'extra lines (use .all)',
    },
}

# Names Django itself puts in a template.
_BUILT_IN = frozenset(['forloop', 'block', 'True', 'False', 'None'])

# A field whose name holds one of these words is not for a label.
SECRETS = ('password', 'passwd', 'secret', 'token', 'session', 'api_key', 'apikey', 'credential')

# Django calls whatever a name points at. A name that reads like an order
# ("complete_order") may be a method that changes the record when the
# template is printed, so a draft may not use one. Fields that only carry
# such a word with a date or a person ("issue_date", "received_by") are fine.
_VERBS = (
    'delete',
    'save',
    'remove',
    'cancel',
    'complete',
    'issue',
    'place',
    'hold',
    'receive',
    'ship',
    'allocate',
    'deallocate',
    'unallocate',
    'auto_allocate',
    'install',
    'uninstall',
    'split',
    'merge',
    'move',
    'transfer',
    'convert',
    'assign',
    'approve',
    'reject',
    'lock',
    'unlock',
    'mark',
    'reset',
    'send',
    'scrap',
    'rebuild',
    'create',
    'update',
    'clear',
    'trim',
    'schedule',
    'run',
    'execute',
    'trigger',
    'notify',
    'import',
    'validate',
)
_ACTION = re.compile(
    r'^(?:' + '|'.join(_VERBS) + r')(?:_(?!date$|by$|at$|on$)\w*)?$',
    re.IGNORECASE,
)
# Methods of a list of records that only read.
SAFE_CALLS = frozenset(
    ['all', 'count', 'first', 'last', 'exists', 'items', 'keys', 'values', 'get_full_name'],
)

_TOKEN = re.compile(r'(\{%.*?%\}|\{\{.*?\}\}|\{#.*?#\})')
# Splits on spaces, but keeps a quoted text in one piece (as Django does).
_BIT = re.compile(r"""((?:[^\s'"]*(?:(?:"[^"]*"|'[^']*')[^\s'"]*)+)|\S+)""")
_NAME = re.compile(r'^[A-Za-z_][\w.]*$')
_NUMBER = re.compile(r'^-?\d+(\.\d+)?$')
_OPERATORS = frozenset(['and', 'or', 'not', 'in', 'is', '==', '!=', '<', '>', '<=', '>='])
_ELEMENTS = re.compile(
    r'<\s*(script|iframe|object|embed|link|form|meta|base|frame|applet|image|use)\b',
    re.IGNORECASE,
)
_SOURCE = re.compile(
    r"""\b(?:src|srcset|background|poster)\s*=\s*(["']?)(.*?)(?:\1)(?=[\s>/]|$)""",
    re.IGNORECASE,
)
_ADDRESS = re.compile(
    r'(?:[a-z][a-z0-9+.-]*:)?//|\b(?:file|ftp|javascript|vbscript):', re.IGNORECASE
)
_STYLE_LOAD = re.compile(r'url\s*\(|@import', re.IGNORECASE)


@dataclass
class Check:
    """What reading a draft found."""

    # Reasons the draft is not shown.
    problems: list[str] = field(default_factory=list)
    # Likely mistakes, shown with the draft.
    warnings: list[str] = field(default_factory=list)
    # Names it reads from what InvenTree provides, such as "part.name".
    reads: list[str] = field(default_factory=list)
    # Every name it reads, also those that start at a loop variable ("line.quantity").
    paths: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    base: str = ''

    @property
    def ok(self) -> bool:
        """No rule is broken."""
        return not self.problems


def variables(kind: str, model: str, more: tuple[str, ...] = ()) -> dict[str, str]:
    """Every name a template of this kind and record type may read, with what it is."""
    known = {**VARIABLES.get(model, {})}
    for name in more:
        known.setdefault(name, '')
    return {**known, **COMMON, **EXTRA.get(kind, {})}


def _quoted(bit: str) -> bool:
    return len(bit) >= 2 and bit[0] == bit[-1] and bit[0] in '"\''


def _split_filters(expression: str) -> list[str]:
    """Cut "a.b|default:'x'" at the bars that are not inside quotes."""
    parts, start, quote = [], 0, ''
    for index, char in enumerate(expression):
        if quote:
            if char == quote:
                quote = ''
        elif char in '"\'':
            quote = char
        elif char == '|':
            parts.append(expression[start:index])
            start = index + 1
    parts.append(expression[start:])
    return [part.strip() for part in parts]


class _Reader:
    """Walks over the tags of one draft and notes what it finds."""

    def __init__(self, kind: str, known: dict[str, str]) -> None:
        self.kind = kind
        self.known = known
        self.check = Check()
        self.paths: list[str] = []
        self.defined: set[str] = set()
        self.blocks: list[str] = []
        self.open: list[str] = []
        self.loaded: list[str] = []
        self.seen_tags: list[str] = []

    def problem(self, text: str) -> None:
        if text not in self.check.problems:
            self.check.problems.append(text)

    def warn(self, text: str) -> None:
        if text not in self.check.warnings:
            self.check.warnings.append(text)

    # --- expressions -----------------------------------------------------------

    def value(self, bit: str) -> None:
        """One value: a literal, or a name with filters."""
        parts = _split_filters(bit)
        self.name(parts[0])
        for part in parts[1:]:
            filter_name, _, argument = part.partition(':')
            filter_name = filter_name.strip()
            if filter_name in ('safe', 'safeseq'):
                self.problem(
                    f'The filter "{filter_name}" prints text from a record as HTML, '
                    'which a draft may not do.'
                )
            elif filter_name not in FILTERS:
                self.problem(f'The filter "{filter_name}" is not on the list a draft may use.')
            if argument:
                self.name(argument.strip())

    def name(self, bit: str) -> None:
        """Note a name, unless the bit is a text, a number or empty."""
        if not bit or _quoted(bit) or _NUMBER.match(bit):
            return
        if not _NAME.match(bit):
            self.problem(f'"{bit}" is not something a template can read.')
            return
        self.paths.append(bit)

    # --- tags --------------------------------------------------------------------

    def tag(self, content: str, first: bool) -> None:
        bits = _BIT.findall(content)
        if not bits:
            self.problem('The draft has an empty tag.')
            return
        name, args = bits[0], bits[1:]
        self.seen_tags.append(name)
        if name in BLOCKED_TAGS:
            self.problem(f'The tag "{name}" may not be used in a draft: {BLOCKED_TAGS[name]}.')
            return
        if name not in TAGS:
            self.problem(f'The tag "{name}" is not on the list a draft may use.')
            return
        if name == 'extends':
            self.extends(args, first)
        elif name == 'load':
            self.load(args)
        elif name in PAIRS:
            self.open.append(name)
            self.opening(name, args)
        elif name in PAIRS.values():
            self.closing(name)
        elif name in _MIDDLE:
            self.middle(name, args)
        else:
            self.simple(args)

    def extends(self, args: list[str], first: bool) -> None:
        if not first:
            self.problem('"extends" must be the first tag of a template.')
        if len(args) != 1 or not _quoted(args[0]):
            self.problem('"extends" must name one base template in quotes.')
            return
        base = args[0][1:-1]
        if base not in BASES[self.kind]:
            allowed = ' or '.join(f'"{name}"' for name in BASES[self.kind])
            self.problem(f'A {self.kind} template must extend {allowed}, not "{base}".')
            return
        self.check.base = base

    def load(self, args: list[str]) -> None:
        if 'from' in args:
            self.problem('"load ... from ..." is not used in a draft. Load the whole library.')
            return
        for library in args:
            if library not in LIBRARIES:
                self.problem(f'The tag library "{library}" may not be loaded in a draft.')
            else:
                self.loaded.append(library)

    def opening(self, name: str, args: list[str]) -> None:
        if name == 'block':
            if len(args) != 1 or not _NAME.match(args[0]):
                self.problem('A block needs one name.')
            else:
                self.blocks.append(args[0])
        elif name == 'for':
            self.loop(args)
        elif name == 'if':
            self.condition(args)
        elif name == 'with':
            self.assign(args)
        elif name == 'localize':
            if args not in (['on'], ['off'], []):
                self.problem('"localize" takes "on" or "off".')
        elif name == 'ifchanged':
            for bit in args:
                self.value(bit)

    def closing(self, name: str) -> None:
        opener = next(start for start, end in PAIRS.items() if end == name)
        if opener not in self.open:
            self.problem(f'"{name}" closes nothing here.')
            return
        while self.open[-1] != opener:
            inner = self.open.pop()
            self.problem(f'"{inner}" is never closed with "{PAIRS[inner]}".')
        self.open.pop()

    def middle(self, name: str, args: list[str]) -> None:
        inside = self.open[-1] if self.open else ''
        allowed = _MIDDLE[name]
        if inside != allowed and inside not in allowed:
            self.problem(f'"{name}" is not inside a block it belongs to.')
        if name == 'elif':
            self.condition(args)

    def loop(self, args: list[str]) -> None:
        if 'in' not in args:
            self.problem('A "for" needs the word "in".')
            return
        at = args.index('in')
        for bit in args[:at]:
            for name in bit.split(','):
                if name:
                    self.defined.add(name)
        for bit in args[at + 1 :]:
            if bit != 'reversed':
                self.value(bit)

    def condition(self, args: list[str]) -> None:
        for bit in args:
            if bit not in _OPERATORS:
                self.value(bit.strip('()'))

    def assign(self, args: list[str]) -> None:
        """``with a=b c=d`` or ``with b as a``."""
        if len(args) == 3 and args[1] == 'as':
            self.value(args[0])
            self.defined.add(args[2])
            return
        for bit in args:
            name, equals, value = bit.partition('=')
            if not equals:
                self.problem('"with" needs name=value pairs.')
                return
            self.defined.add(name)
            self.value(value)

    def simple(self, args: list[str]) -> None:
        """A tag that takes values, maybe as name=value, maybe with "as name"."""
        if len(args) >= 2 and args[-2] == 'as':
            self.defined.add(args[-1])
            args = args[:-2]
        for bit in args:
            if bit in ('noop', 'context'):
                continue
            name, equals, value = bit.partition('=')
            if equals and _NAME.match(name) and not _quoted(bit):
                self.value(value)
            else:
                self.value(bit)

    # --- the text between the tags -------------------------------------------------

    def text(self, text: str) -> None:
        if found := _ELEMENTS.search(text):
            self.problem(f'The element <{found.group(1).lower()}> may not be used in a draft.')
        if _ADDRESS.search(text):
            self.problem(
                'The draft names an address outside InvenTree. A template may not load '
                'or link anything from another computer.'
            )
        if _STYLE_LOAD.search(text):
            self.problem('The style of a draft may not load a file ("url(" or "@import").')

    # --- after the last tag ----------------------------------------------------------

    def finish(self) -> Check:
        check = self.check
        for name in reversed(self.open):
            self.problem(f'"{name}" is never closed with "{PAIRS[name]}".')
        if not check.base and not any('extend' in text for text in check.problems):
            allowed = ' or '.join(f'"{name}"' for name in BASES[self.kind])
            self.problem(f'The draft must start with an "extends" of {allowed}.')
        if check.base:
            for block in dict.fromkeys(self.blocks):
                if block not in BLOCKS[check.base]:
                    self.warn(
                        f'The base template has no block "{block}", so what is in it '
                        'would not be printed.'
                    )
        self.names()
        check.tags = sorted(set(self.seen_tags))
        return check

    def names(self) -> None:
        reads, unknown = [], []
        for path in dict.fromkeys(self.paths):
            segments = path.split('.')
            root = segments[0]
            for index, segment in enumerate(segments):
                low = segment.lower()
                if segment.startswith('_'):
                    self.problem(f'"{path}" reads a hidden name, which a template may not do.')
                elif any(word in low for word in SECRETS):
                    self.problem(f'"{path}" reads something secret, which a draft may not do.')
                elif index and low not in SAFE_CALLS and _ACTION.match(segment):
                    self.problem(
                        f'"{path}" could change the record when the template is printed '
                        f'("{segment}" reads like an action). A draft may only read.'
                    )
            if root in self.defined or root in _BUILT_IN:
                continue
            if root in self.known:
                reads.append(path)
            elif root not in unknown:
                unknown.append(root)
        if unknown:
            names = ', '.join(f'"{name}"' for name in unknown)
            self.warn(
                f'InvenTree does not give this template {names}. '
                'What is not there prints as nothing.'
            )
        self.check.reads = reads
        self.check.paths = list(dict.fromkeys(self.paths))


def _image_sources(text: str, reader: _Reader) -> None:
    """The ``src`` of an image must come from a tag that draws one."""
    for found in _SOURCE.finditer(text):
        source = found.group(2).strip()
        tag = re.match(r'^\{%\s*(\w+)', source)
        if not tag or tag.group(1) not in IMAGE_TAGS:
            reader.problem(
                'An image in a draft must come from a tag that draws one (such as '
                '"qrcode" or "part_image"), not from an address or a field.'
            )


def check(text: str, kind: str, known: dict[str, str]) -> Check:
    """Read a draft and say what is wrong with it.

    ``known`` holds the names InvenTree gives a template of this kind and
    record type (see :func:`variables`).
    """
    if kind not in KINDS:
        raise ValueError(f'unknown kind of template: {kind}')
    reader = _Reader(kind, known)
    if not text.strip():
        reader.problem('The draft is empty.')
        return reader.check
    if len(text) > MAX_TEMPLATE:
        reader.problem(f'The draft is longer than {MAX_TEMPLATE} characters.')
        return reader.check

    _image_sources(text, reader)
    first, in_comment = True, False
    for piece in _TOKEN.split(text):
        if not piece:
            continue
        if piece.startswith('{%') and piece.endswith('%}'):
            content = piece[2:-2].strip()
            word = content.split(' ', 1)[0]
            if in_comment:
                if word == 'endcomment':
                    in_comment = False
                    reader.closing(word)
                continue
            reader.tag(content, first)
            first = False
            in_comment = word == 'comment'
        elif in_comment or (piece.startswith('{#') and piece.endswith('#}')):
            continue
        elif piece.startswith('{{') and piece.endswith('}}'):
            reader.value(piece[2:-2].strip())
            first = False
        else:
            reader.text(piece)
    return reader.finish()
