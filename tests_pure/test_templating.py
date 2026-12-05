"""The rules a drafted template must keep, and the mock that writes one."""

import pytest

from inventree_ai import templating
from inventree_ai.llm import mock_templates
from inventree_ai.templating import LABEL, REPORT, check, variables

PART_LABEL = variables(LABEL, 'part')
ORDER_REPORT = variables(REPORT, 'purchaseorder')


def label(body, style='', load='l10n i18n barcode report'):
    return (
        '{% extends "label/label_base.html" %}\n'
        f'{{% load {load} %}}\n'
        f'{{% block style %}}{style}{{% endblock style %}}\n'
        f'{{% block content %}}{body}{{% endblock content %}}\n'
    )


def report(body):
    return (
        '{% extends "report/inventree_report_base.html" %}\n'
        '{% load report %}\n'
        f'{{% block page_content %}}{body}{{% endblock page_content %}}\n'
    )


def problems(text, kind=LABEL, known=PART_LABEL):
    return check(text, kind, known).problems


def one_problem(text, kind=LABEL, known=PART_LABEL):
    found = problems(text, kind, known)
    assert len(found) == 1, found
    return found[0]


# --- what is fine ---------------------------------------------------------------


def test_a_plain_label_passes_and_its_names_are_listed():
    found = check(
        label(
            "<img class='qr' src='{% qrcode qr_data %}'><b>{{ part.name }}</b> {{ part.IPN }}",
            '.qr { {% localize off %}height: {{ height }}mm;{% endlocalize %} }',
        ),
        LABEL,
        PART_LABEL,
    )
    assert (found.ok, found.warnings) == (True, [])
    assert found.base == 'label/label_base.html'
    assert found.reads == ['height', 'qr_data', 'part.name', 'part.IPN']
    assert {'extends', 'load', 'block', 'endblock', 'qrcode', 'localize'} <= set(found.tags)


def test_loops_conditions_and_filters_are_read():
    found = check(
        report(
            '{% for line in lines.all %}'
            '{% if line.quantity > 0 and not line.part.part.virtual %}'
            '<td>{{ line.part.part.full_name|default:"-"|truncatechars:40 }}</td>'
            '<td>{{ forloop.counter }} {{ line.quantity|floatformat:"-2" }}</td>'
            '{% elif line.notes %}{{ line.notes }}{% else %}-{% endif %}'
            '{% empty %}none{% endfor %}'
            '{% with total=order.total_price %}{% render_currency total %}{% endwith %}'
            '{% getkey parameters "Colour" as colour %}{{ colour }}'
            '{{ order.target_date|date:"Y-m-d" }}'
        ),
        REPORT,
        {**ORDER_REPORT, 'parameters': ''},
    )
    assert (found.problems, found.warnings) == ([], [])
    # What starts at a loop variable is not from InvenTree's list, but it is kept.
    assert 'line.quantity' in found.paths
    assert 'line.quantity' not in found.reads
    assert found.reads == ['lines.all', 'order.total_price', 'parameters', 'order.target_date']


def test_words_that_only_look_like_an_action_are_fine():
    text = report(
        '{{ order.issue_date }} {{ order.complete_date }} {{ order.received_by }} '
        '{{ order.created_by.get_full_name }} {{ lines.count }} {{ order.shipment_date }}'
    )
    assert problems(text, REPORT, ORDER_REPORT) == []


def test_what_is_in_a_comment_is_not_read():
    text = label(
        '{% comment %}{% include "secret.html" %}{{ user.password }}{% endcomment %}'
        '{# {% debug %} #}{{ part.name }}'
    )
    assert problems(text) == []


# --- what throws a draft away ---------------------------------------------------


def test_a_draft_must_build_on_a_base_of_its_kind():
    assert 'must start with an "extends"' in one_problem('<b>{{ part.name }}</b>')
    assert 'must extend "label/label_base.html"' in one_problem(
        report('{{ part.name }}'), LABEL, PART_LABEL
    )
    assert problems('{% load barcode %}{% extends "label/label_base.html" %}') == [
        '"extends" must be the first tag of a template.'
    ]
    assert 'in quotes' in one_problem('{% extends base %}')


@pytest.mark.parametrize(
    ('body', 'said'),
    [
        ('{% include "other.html" %}', 'pulls in another file'),
        ('{% debug %}', 'prints everything the server knows'),
        ("{% filter_db_model 'auth.user' as people %}", 'reads any table'),
        ("{% asset 'logo.png' %}", 'name of a file on the server'),
        ('{% autoescape off %}{{ part.name }}{% endautoescape %}', 'switches off the escaping'),
        ("{% settings_value 'SECRET' %}", 'reads the settings'),
        ('{% frobnicate part %}', 'The tag "frobnicate" is not on the list'),
    ],
)
def test_tags_that_are_not_for_a_draft(body, said):
    assert any(said in text for text in problems(label(body)))


def test_only_some_tag_libraries_may_be_loaded():
    assert one_problem(label('x', load='static')) == (
        'The tag library "static" may not be loaded in a draft.'
    )
    assert 'Load the whole library' in one_problem(label('x', load='qrcode from barcode'))


def test_text_of_a_record_is_never_printed_as_html():
    assert 'prints text from a record as HTML' in one_problem(label('{{ part.description|safe }}'))
    assert one_problem(label('{{ part.name|rot13 }}')) == (
        'The filter "rot13" is not on the list a draft may use.'
    )


@pytest.mark.parametrize(
    'body',
    [
        "<img src='https://example.org/pixel.png?d={{ part.name }}'>",
        "<img src='//example.org/pixel.png'>",
        '<a href="file:///etc/passwd">x</a>',
        "<img src='{% qrcode qr_data %}'><p>see http://example.org</p>",
    ],
)
def test_nothing_is_loaded_from_or_sent_to_another_computer(body):
    assert any('address outside InvenTree' in text for text in problems(label(body)))


@pytest.mark.parametrize(
    'body',
    [
        "<img src='{{ part.link }}'>",
        '<img src="{{ qr_url }}">',
        '<img src=logo.png>',
        "<img srcset='{{ part.link }} 2x'>",
    ],
)
def test_a_picture_comes_from_a_tag_that_draws_one(body):
    assert any('must come from a tag that draws one' in text for text in problems(label(body)))


def test_a_picture_from_an_image_tag_is_fine():
    body = (
        '<img src=\'{% barcode part.IPN barcode_class="code39" %}\'>'
        '<img src="{% part_image part %}"><img src=\'{% datamatrix qr_data %}\'>'
    )
    assert problems(label(body)) == []


def test_the_style_may_not_load_a_file():
    assert 'may not load a file' in one_problem(label('x', '.a { background: url(x.png); }'))
    assert 'may not load a file' in one_problem(label('x', '@import "x.css";'))


@pytest.mark.parametrize('element', ['script', 'iframe', 'object', 'link', 'form', 'image'])
def test_elements_that_run_or_load_something(element):
    assert f'<{element}>' in one_problem(label(f'<{element} x="1"></{element}>'))


@pytest.mark.parametrize(
    'name',
    [
        'order.complete_order',
        'order.place_order',
        'order.cancel_order',
        'part.delete',
        'item.save',
        'line.order.issue_order',
        'build.auto_allocate_stock',
        'item.splitStock'.lower(),
    ],
)
def test_a_name_that_reads_like_an_action_is_refused(name):
    found = problems(
        report('{{ ' + name + ' }}'), REPORT, {**ORDER_REPORT, 'item': '', 'build': ''}
    )
    if name == 'item.splitstock':
        # Not a word on the list: the feature catches it by looking at the records.
        assert found == []
        return
    assert len(found) == 1
    assert 'could change the record' in found[0]


def test_an_action_is_refused_wherever_it_is_named():
    body = '{% for line in lines.all %}{% if line.order.complete_order %}x{% endif %}{% endfor %}'
    assert 'could change the record' in one_problem(report(body), REPORT, ORDER_REPORT)
    tag = report('{% render_currency order.update_total_price %}')
    assert 'could change the record' in one_problem(tag, REPORT, ORDER_REPORT)


def test_secrets_and_hidden_names_are_refused():
    assert 'reads something secret' in one_problem(label('{{ user.password }}'))
    assert 'reads something secret' in one_problem(label('{{ user.api_tokens.first.key }}'))
    assert 'hidden name' in one_problem(label('{{ part._meta.app_label }}'))


def test_blocks_must_be_closed_in_order():
    assert problems(label('{% if part.active %}yes')) == ['"if" is never closed with "endif".']
    assert problems(label('{% endfor %}')) == ['"endfor" closes nothing here.']
    assert problems(label('{% else %}')) == ['"else" is not inside a block it belongs to.']
    assert 'A "for" needs the word "in".' in problems(label('{% for x %}{% endfor %}'))
    unfinished = '{% extends "label/label_base.html" %}{% block content %}{{ part.name }}'
    assert problems(unfinished) == ['"block" is never closed with "endblock".']


def test_an_empty_or_a_huge_draft_is_refused():
    assert problems('  ') == ['The draft is empty.']
    assert problems(label('x' * 20_001)) == ['The draft is longer than 20000 characters.']
    with pytest.raises(ValueError, match='unknown kind'):
        check('x', 'poster', {})


# --- what is only pointed out ---------------------------------------------------


def test_a_name_inventree_does_not_give_is_pointed_out():
    found = check(label('{{ part.name }} {{ supplier.name }} {{ stock }}'), LABEL, PART_LABEL)
    assert found.ok
    assert found.warnings == [
        'InvenTree does not give this template "supplier", "stock". '
        'What is not there prints as nothing.'
    ]


def test_a_block_the_base_does_not_have_is_pointed_out():
    text = (
        '{% extends "report/inventree_report_base.html" %}'
        '{% block content %}{{ reference }}{% endblock %}'
    )
    found = check(text, REPORT, ORDER_REPORT)
    assert found.ok
    assert found.warnings == [
        'The base template has no block "content", so what is in it would not be printed.'
    ]


def test_the_names_of_a_template():
    known = variables(LABEL, 'stockitem', ('extra_thing', 'serial'))
    assert {'item', 'serial', 'extra_thing', 'width', 'height', 'date', 'user'} <= set(known)
    assert 'page_size' not in known
    assert known['serial'] == 'serial number, may be empty'
    assert 'page_size' in variables(REPORT, 'unknown-type')


# --- the mock ---------------------------------------------------------------------


def facts(kind, model, request, **more):
    return {
        'kind': kind,
        'record_type': model,
        'record_label': model,
        'request': request,
        'variables': [
            {'name': name, 'about': about} for name, about in variables(kind, model).items()
        ],
        **more,
    }


@pytest.mark.parametrize('kind', templating.KINDS)
@pytest.mark.parametrize('model', sorted(mock_templates.FIELDS))
@pytest.mark.parametrize(
    'request_text',
    ['a simple one', 'QR code, name, quantity, total price, target date and the lines'],
)
def test_every_draft_of_the_mock_keeps_the_rules(kind, model, request_text):
    answer = mock_templates.template_draft(facts(kind, model, request_text))
    assert answer['can_draft']
    found = check(answer['template'], kind, variables(kind, model))
    assert (found.problems, found.warnings) == ([], [])


def test_the_mock_builds_a_label_from_the_words_of_the_request():
    answer = mock_templates.template_draft(
        facts(
            LABEL,
            'stockitem',
            'Big part name with serial, batch and a QR code',
            size={'width_mm': 50.0, 'height_mm': 20.0},
        )
    )
    text = answer['template']
    assert text.startswith('{% extends "label/label_base.html" %}')
    assert "src='{% qrcode qr_data %}'" in text
    assert '<div class=\'main\'>{{ part.name|default_if_none:"" }}</div>' in text
    assert '<div>Serial: {{ serial|default_if_none:"" }}</div>' in text
    assert '<div>Batch: {{ batch|default_if_none:"" }}</div>' in text
    assert 'font-size: 12pt' in text
    assert answer['explanation'].startswith(
        'A 50 x 20 mm label for a stockitem, with a QR code on the left and these '
        'fields: part, serial, batch.'
    )
    assert answer['confidence'] == 'medium'


def test_the_mock_picks_the_code_that_is_asked_for():
    def code(request_text, model='part'):
        return mock_templates.template_draft(facts(LABEL, model, request_text))['template']

    assert '{% barcode qr_data %}' in code('Code128 barcode under the name')
    assert '{% datamatrix qr_data %}' in code('data matrix and IPN')
    assert '{% qrcode qr_data %}' in code('name and IPN')
    assert '<img' not in code('name and IPN, no QR code')
    assert '<img' not in code('text only: name')
    # A build line has nothing to make a code from.
    assert '<img' not in code('QR code and part', 'buildline')


def test_the_mock_falls_back_to_the_usual_fields():
    answer = mock_templates.template_draft(facts(LABEL, 'part', 'make it look nice'))
    assert '{{ part.name|default_if_none:"" }}' in answer['template']
    assert 'IPN: {{ part.IPN|default_if_none:"" }}' in answer['template']
    assert 'names no field the mock knows' in answer['explanation']
    assert answer['confidence'] == 'low'


def test_the_mock_builds_a_report_with_details_and_lines():
    answer = mock_templates.template_draft(
        facts(REPORT, 'purchaseorder', 'Supplier, target date and total, then the lines')
    )
    text = answer['template']
    assert text.startswith('{% extends "report/inventree_report_base.html" %}')
    assert '<h2>{{ title }}</h2>' in text
    assert '<tr><th>Supplier</th><td>{{ supplier.name|default_if_none:"" }}</td></tr>' in text
    assert '{{ order.target_date|date:"Y-m-d" }}' in text
    assert '{% if order.total_price %}{% render_currency order.total_price %}{% endif %}' in text
    assert '{% for line in lines.all %}' in text
    assert '<td>{{ line.quantity|floatformat:"-2" }}</td>' in text
    assert 'then a table of lines' in answer['explanation']

    short = mock_templates.template_draft(
        facts(REPORT, 'purchaseorder', 'Supplier and target date, summary only')
    )
    assert '{% for' not in short['template']


def test_the_mock_says_when_it_writes_over_the_code_in_the_editor():
    answer = mock_templates.template_draft(
        facts(LABEL, 'part', 'name', current_template='{% extends "label/label_base.html" %}')
    )
    assert 'the mock does not change the one in the editor' in answer['explanation']


def test_the_mock_cannot_draft_what_it_has_no_pieces_for():
    for bad in (facts(LABEL, 'spaceship', 'name'), facts('poster', 'part', 'name'), {}):
        answer = mock_templates.template_draft(bad)
        assert (answer['can_draft'], answer['template']) == (False, '')
