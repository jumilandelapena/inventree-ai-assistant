"""The form a question is turned into, and the checks on it."""

from datetime import date
from decimal import Decimal

import pytest

from inventree_ai import specs
from inventree_ai.llm import schemas

TODAY = date(2026, 12, 5)


def form(entity='part', **rest):
    return {'entity': entity, 'conditions': [], **rest}


def where(field, op, value=''):
    return {'field': field, 'op': op, 'value': value}


def refused(raw, report=False):
    check = specs.check_report if report else specs.check_query
    with pytest.raises(specs.SpecError) as caught:
        check(raw, TODAY)
    return caught.value.message


# --- the catalogue of fields ----------------------------------------------------


def test_every_entity_is_consistent():
    for entity in specs.ENTITIES.values():
        keys = [item.key for item in entity.fields]
        assert len(keys) == len(set(keys)), entity.key
        assert set(entity.columns) <= set(keys), entity.key
        assert entity.order[0] in keys, entity.key
        for item in entity.fields:
            assert item.kind in specs.OPS
            assert item.label
            if item.kind == specs.CHOICE:
                assert item.choices
            if item.measure:
                assert item.kind == specs.NUMBER


def test_the_schema_knows_every_entity_and_comparison():
    entities = set(schemas.QuestionSpec.model_json_schema()['properties']['entity']['enum'])
    assert entities == {*specs.ENTITIES, ''}
    ops = schemas.SpecCondition.model_json_schema()['properties']['op']['enum']
    assert set(ops) == set(specs.ALL_OPS)
    report = schemas.ReportSpec.model_json_schema()['properties']
    assert set(report['measure']['enum']) == set(specs.MEASURES)
    assert set(report['chart']['enum']) == set(specs.CHARTS)
    assert set(report['order']['enum']) == set(specs.ORDERS)
    assert set(report['bucket']['enum']) == {*specs.BUCKETS, ''}


def test_the_catalogue_text_lists_every_field_and_never_changes():
    text = specs.catalogue()
    for entity in specs.ENTITIES.values():
        assert f'{entity.key}:' in text
        for item in entity.fields:
            assert f'- {item.key} (' in text
    # Nothing in it depends on the day or the data: it is cached with the prompt.
    assert text == specs.catalogue()
    assert 'can group' in text and 'can add up' in text
    for kind, ops in specs.OPS.items():
        assert f'{kind}: {", ".join(ops)}' in specs.operators()


# --- list forms -------------------------------------------------------------------


def test_a_good_form_is_read_with_typed_values():
    query = specs.check_query(
        form(
            conditions=[
                where('category', 'under', '/Electronics/Passives/'),
                where('in_stock', 'lt', '1,000'),
                where('active', 'is', 'Yes'),
                where('created', 'after', '2026-01-31'),
            ],
            sort=[{'field': 'in_stock', 'direction': 'asc'}],
            limit=20,
        ),
        TODAY,
    )
    assert query.entity.key == 'part'
    assert [c.value for c in query.conditions] == [
        'Electronics/Passives',
        Decimal(1000),
        True,
        date(2026, 1, 31),
    ]
    assert query.sort == ((query.entity.by_key['in_stock'], False),)
    assert query.limit == 20


def test_the_usual_order_and_columns_are_used_when_none_are_given():
    query = specs.check_query(form('purchase_order'), TODAY)
    # The usual columns, then what the list is ordered by.
    assert [item.key for item in query.columns] == [*query.entity.columns, 'created']
    assert query.sort == ((query.entity.by_key['created'], True),)
    assert query.limit == specs.DEFAULT_LIMIT


def test_what_a_condition_is_about_becomes_a_column():
    query = specs.check_query(form(conditions=[where('keywords', 'contains', 'smd')]), TODAY)
    assert query.columns[-1].key == 'keywords'
    assert len(query.columns) <= specs.MAX_COLUMNS


def test_unknown_columns_and_sorts_are_dropped_not_refused():
    query = specs.check_query(
        form(columns=['name', 'password', 'name'], sort=[{'field': 'nope', 'direction': 'desc'}]),
        TODAY,
    )
    assert [item.key for item in query.columns] == ['name']
    assert query.sort[0][0].key == 'name'


def test_the_limit_is_kept_in_bounds():
    assert specs.check_query(form(limit=100000), TODAY).limit == specs.MAX_LIMIT
    assert specs.check_query(form(limit=0), TODAY).limit == specs.DEFAULT_LIMIT
    assert specs.check_query(form(limit='5'), TODAY).limit == specs.DEFAULT_LIMIT
    assert specs.check_query(form(limit=True), TODAY).limit == specs.DEFAULT_LIMIT


def test_keys_are_read_loosely_but_only_from_the_list():
    query = specs.check_query(
        {'entity': 'Purchase Order', 'conditions': [where('Target Date', 'IS_EMPTY')]}, TODAY
    )
    assert query.entity.key == 'purchase_order'
    assert query.conditions[0].field.key == 'target_date'
    assert query.conditions[0].value is None


@pytest.mark.parametrize(
    ('raw', 'said'),
    [
        (form('user'), 'Questions can be about'),
        (form(''), 'Questions can be about'),
        (form(conditions=[where('password', 'is', 'x')]), 'not something parts can be filtered by'),
        (form(conditions=[where('name', 'gt', '5')]), 'cannot be compared with "gt"'),
        (form(conditions=[where('in_stock', 'lt', 'many')]), 'is not a number'),
        (form(conditions=[where('in_stock', 'lt', '')]), 'has no value'),
        (form(conditions=[where('active', 'is', 'maybe')]), 'is yes or no'),
        (form(conditions=[where('created', 'after', 'last week')]), 'is not a date'),
        (form(conditions=[where('created', 'in_last_days', '0')]), 'not a number of days'),
        (form(conditions=[where('created', 'in_last_days', '99999')]), 'not a number of days'),
        (form('stock', conditions=[where('status', 'is', 'shiny')]), 'is one of: ok'),
        (form(conditions=[where('name', 'contains', 'x' * 300)]), 'too long'),
        (form(conditions=[where('name', 'is', 'x')] * 13), 'At most 12 conditions'),
    ],
)
def test_a_form_that_cannot_be_run_is_refused(raw, said):
    assert said in refused(raw)


def test_a_condition_is_never_dropped():
    # Dropping the bad condition would answer a different, wider question.
    raw = form(conditions=[where('in_stock', 'lt', '10'), where('salary', 'gt', '1')])
    assert 'salary' in refused(raw)


@pytest.mark.parametrize(
    'value',
    ["x' OR 1=1 --", 'name__startswith', '%', '{{ user.password }}', 'a; DROP TABLE part_part'],
)
def test_strange_text_is_only_ever_a_value(value):
    # Text is never a field name or a comparison: it can only be matched against.
    query = specs.check_query(form(conditions=[where('name', 'contains', value)]), TODAY)
    assert query.conditions[0].value == ' '.join(value.split())
    assert 'not something' in refused(form(conditions=[where(value, 'is', 'x')]))
    assert 'cannot be compared' in refused(form(conditions=[where('name', value, 'x')]))


def test_a_parsed_model_answer_is_read_like_a_dict():
    answer = schemas.QuestionSpec(
        answerable=True,
        entity='stock',
        conditions=[schemas.SpecCondition(field='quantity', op='gte', value='5')],
        sort=[schemas.SpecSort(field='quantity', direction='desc')],
        limit=10,
        columns=[],
        interpretation='',
        reasoning='',
        confidence='high',
    )
    query = specs.check_query(answer, TODAY)
    assert query.entity.key == 'stock'
    assert query.conditions[0].value == Decimal(5)
    assert query.sort[0] == (query.entity.by_key['quantity'], True)
    assert specs.check_query(answer.model_dump(), TODAY) == query


# --- report forms -----------------------------------------------------------------


def test_a_count_by_group():
    report = specs.check_report(form(group_by='category', measure='count', chart='share'), TODAY)
    assert report.group.key == 'category'
    assert (report.measure, report.measure_field, report.bucket) == ('count', None, '')
    assert (report.chart, report.order, report.limit) == (
        'share',
        'value_desc',
        specs.DEFAULT_GROUPS,
    )


def test_a_sum_needs_a_field_that_adds_up():
    report = specs.check_report(
        form('stock', group_by='location', measure='sum', measure_field='value'), TODAY
    )
    assert report.measure_field.key == 'value'
    assert report.measure_field.caution
    assert 'cannot be added up' in refused(
        form('stock', measure='sum', measure_field='batch'), report=True
    )
    assert 'cannot be added up' in refused(form('stock', measure='sum'), report=True)
    assert 'A report can show' in refused(form(measure='median'), report=True)


def test_only_some_fields_can_group():
    assert 'cannot be grouped by "description"' in refused(
        form(group_by='description'), report=True
    )
    assert 'cannot be grouped by "secret"' in refused(form(group_by='secret'), report=True)


def test_a_date_group_gets_time_steps_and_reads_left_to_right():
    report = specs.check_report(
        form('purchase_order', group_by='created', chart='share', order='value_desc'), TODAY
    )
    assert (report.bucket, report.chart, report.order) == ('month', 'line', 'label_asc')
    yearly = specs.check_report(form('purchase_order', group_by='created', bucket='year'), TODAY)
    assert yearly.bucket == 'year'
    # A bucket means nothing for a group that is not a date.
    assert specs.check_report(form(group_by='category', bucket='month'), TODAY).bucket == ''


def test_one_number_is_not_a_chart():
    report = specs.check_report(form(measure='count', chart='bar'), TODAY)
    assert report.group is None and report.chart == 'table'


def test_the_number_of_groups_is_capped():
    assert specs.check_report(form(group_by='category', limit=999), TODAY).limit == specs.MAX_GROUPS


# --- saying what ran --------------------------------------------------------------


def test_a_list_is_described_in_a_sentence():
    query = specs.check_query(
        form(
            conditions=[
                where('category', 'under', 'Electronics/Passives/Resistors'),
                where('in_stock', 'lt', '100'),
                where('active', 'is', 'yes'),
                where('description', 'is_empty'),
            ],
            sort=[{'field': 'in_stock', 'direction': 'asc'}],
            limit=20,
        ),
        TODAY,
    )
    assert specs.describe_query(query) == (
        'Parts where Category is in or under "Electronics/Passives/Resistors" and '
        'In stock is less than 100 and Active and Description is empty, '
        'sorted by In stock (lowest first). At most 20 lines.'
    )


def test_dates_and_flags_read_naturally():
    query = specs.check_query(
        form(
            'purchase_order',
            conditions=[
                where('open', 'is', 'no'),
                where('created', 'in_last_days', '30'),
                where('target_date', 'before', 'today'),
            ],
        ),
        TODAY,
    )
    assert specs.describe_query(query) == (
        'Purchase orders where not open and Created is in the last 30 days and '
        'Target date is before 2026-12-05, sorted by Created (latest first). At most 50 lines.'
    )


def test_a_report_is_described_in_a_sentence():
    by_month = specs.check_report(
        form(
            'purchase_order',
            conditions=[where('supplier', 'is', 'DigiKey')],
            group_by='created',
            bucket='quarter',
            measure='sum',
            measure_field='total_price',
        ),
        TODAY,
    )
    assert specs.measure_label(by_month) == 'Total value'
    assert specs.group_label(by_month) == 'Quarter (created)'
    assert specs.describe_report(by_month) == (
        'Total value of purchase orders where Supplier is "DigiKey", by quarter (created). '
        'The newest 60 quarters at most.'
    )
    assert specs.describe_report(by_month, limits=False).endswith('by quarter (created).')
    # How far back a time line goes is a condition on the date, not a limit.
    assert by_month.limit == specs.MAX_STEPS
    one = specs.check_report(form(conditions=[where('in_stock', 'is', '0')]), TODAY)
    assert specs.describe_report(one) == 'Number of parts where In stock is 0.'
    assert specs.group_label(one) == ''
    by_ipn = specs.check_report(
        form(group_by='units', measure='max', measure_field='in_stock'), TODAY
    )
    assert specs.measure_label(by_ipn) == 'Highest in stock'


def test_the_form_that_ran_can_be_shown_and_read_back():
    raw = form(
        'stock',
        conditions=[where('quantity', 'gte', '2.50'), where('expiry_date', 'in_next_days', '30')],
        sort=[{'field': 'expiry_date', 'direction': 'asc'}],
        limit=5,
    )
    query = specs.check_query(raw, TODAY)
    shown = specs.query_form(query)
    assert shown['conditions'] == [
        {'field': 'quantity', 'op': 'gte', 'value': '2.5'},
        {'field': 'expiry_date', 'op': 'in_next_days', 'value': '30'},
    ]
    assert shown['sort'] == [{'field': 'expiry_date', 'direction': 'asc'}]
    assert specs.check_query(shown, TODAY) == query

    report = specs.check_report(
        form('stock', group_by='location', measure='sum', measure_field='quantity', limit=3), TODAY
    )
    assert specs.check_report(specs.report_form(report), TODAY) == report


def test_values_are_shown_plainly():
    assert specs.show(Decimal('100.000')) == '100'
    assert specs.show(Decimal('2.50')) == '2.5'
    assert specs.show(Decimal('1000')) == '1000'
    assert specs.show(True) == 'yes' and specs.show(False) == 'no'
    assert specs.show(None) == ''
    assert specs.show(date(2026, 1, 2)) == '2026-01-02'


def test_a_moving_period_includes_today():
    assert specs.window('in_last_days', 30, TODAY) == (date(2026, 11, 5), TODAY)
    assert specs.window('in_next_days', 7, TODAY) == (TODAY, date(2026, 12, 12))
