"""Feature 24, inside InvenTree: a label or report template drafted from a request."""

from unittest import mock

from company.models import Company, SupplierPart
from django.apps import apps
from django.template import engines
from django.test import RequestFactory
from order.models import (
    PurchaseOrder,
    PurchaseOrderLineItem,
    SalesOrder,
    SalesOrderLineItem,
)
from part.models import Part, PartCategory
from report.models import LabelTemplate, ReportTemplate
from stock.models import StockItem, StockLocation

from inventree_ai.features import template_draft
from inventree_ai.llm import mock_templates
from inventree_ai.models import AIProposal, AIUsageLog

from .test_operations import OperationsTestCase

LABEL_HEAD = '{% extends "label/label_base.html" %}\n{% load barcode report %}\n'


def label(body):
    return f'{LABEL_HEAD}{{% block content %}}{body}{{% endblock content %}}'


def answer(text, **more):
    return {
        'can_draft': True,
        'template': text,
        'explanation': 'A label with what was asked.',
        'confidence': 'high',
        **more,
    }


class TemplateTestCase(OperationsTestCase):
    """InvenTree's own templates, and a member of staff who edits them."""

    def setUp(self):
        super().setUp()
        config = apps.get_app_config('report')
        config.create_default_labels()
        config.create_default_reports()
        self.part_label = LabelTemplate.objects.filter(model_type='part').first()
        self.order_report = ReportTemplate.objects.filter(model_type='purchaseorder').first()

    def draft(self, row=None, prompt='QR code with the name and the IPN', **more):
        row = row or self.part_label
        kind = 'label' if isinstance(row, LabelTemplate) else 'report'
        return self.read('template_draft', kind=kind, template=row.pk, prompt=prompt, **more)

    def answering(self, value):
        """Have the model answer with this, whatever it is asked."""
        patcher = mock.patch.object(mock_templates, 'template_draft', return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def editors(self, template_type='labeltemplate', model='part'):
        request = RequestFactory().get('/')
        request.user = self.user
        context = {'template_type': template_type, 'template_model': model}
        return self.plugin.get_ui_template_editors(request, context)


class TemplateDraftTests(TemplateTestCase):
    """What is asked, what comes back, and what never happens."""

    def test_a_label_is_drafted_and_nothing_is_saved(self):
        before = (self.part_label.revision, self.part_label.template.read())
        result = self.draft()
        self.assertTrue(result['drafted'], result)
        self.assertEqual((result['kind'], result['record_type']), ('label', 'part'))
        self.assertTrue(result['template'].startswith('{% extends "label/label_base.html" %}'))
        self.assertIn("src='{% qrcode qr_data %}'", result['template'])
        self.assertEqual(result['base'], 'label/label_base.html')
        self.assertEqual(result['reads'], ['height', 'qr_data', 'part.name', 'part.IPN'])
        self.assertEqual(result['warnings'], [])
        self.assertFalse(result['same'])
        self.assertEqual(result['lines'], result['template'].count('\n'))
        self.assertIn('A 50 x 20 mm label for a part', result['explanation'])

        # The assistant only hands over text. The template is as it was.
        row = LabelTemplate.objects.get(pk=self.part_label.pk)
        self.assertEqual((row.revision, row.template.read()), before)
        self.assertEqual(AIProposal.objects.count(), 0)
        self.assertEqual(AIUsageLog.objects.filter(feature='template_draft').count(), 1)

    def test_a_report_is_drafted(self):
        result = self.draft(self.order_report, 'Supplier and total, then the lines')
        self.assertTrue(result['drafted'], result)
        self.assertEqual(result['base'], 'report/inventree_report_base.html')
        self.assertIn('{% for line in lines.all %}', result['template'])
        self.assertIn('supplier.name', result['reads'])
        self.assertEqual(result['warnings'], [])

    def test_every_template_of_inventree_can_get_a_draft(self):
        rows = [*LabelTemplate.objects.all(), *ReportTemplate.objects.all()]
        self.assertGreaterEqual(len(rows), 10)
        for row in rows:
            with self.subTest(template=row.name):
                result = self.draft(row, 'name, quantity, reference, target date, total and lines')
                self.assertTrue(result['drafted'], result)
                self.assertEqual(result['warnings'], [])

    def test_the_model_is_told_the_size_and_the_names(self):
        seen = {}

        def remember(facts):
            seen.update(facts)
            return answer(label('{{ part.name }}'))

        with mock.patch.object(mock_templates, 'template_draft', side_effect=remember):
            self.draft(prompt='  the   name  ', code=label('old'))
        self.assertEqual(seen['kind'], 'label')
        self.assertEqual((seen['record_type'], seen['record_label']), ('part', 'Part'))
        self.assertEqual(seen['request'], 'the name')
        self.assertEqual(seen['size'], {'width_mm': 50.0, 'height_mm': 20.0})
        self.assertEqual(seen['current_template'], label('old'))
        names = {item['name']: item['about'] for item in seen['variables']}
        self.assertLessEqual({'part', 'qr_data', 'IPN', 'width', 'height', 'date'}, set(names))
        self.assertEqual(names['IPN'], 'internal part number')

        with mock.patch.object(mock_templates, 'template_draft', side_effect=remember):
            self.draft(self.order_report, 'supplier')
        self.assertEqual(seen['page'], {'size': 'A4', 'landscape': False})
        self.assertIn('lines', {item['name'] for item in seen['variables']})

    def test_the_same_template_again_is_said_to_be_the_same(self):
        first = self.draft()
        again = self.draft(code=first['template'])
        self.assertTrue(again['same'])

    def test_a_likely_mistake_comes_with_the_draft(self):
        self.answering(answer(label('{{ part.name }} {{ shelf_life }}')))
        result = self.draft()
        self.assertTrue(result['drafted'])
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn('"shelf_life"', result['warnings'][0])

    def test_no_draft_when_the_model_says_it_cannot(self):
        self.answering(
            {
                'can_draft': False,
                'template': '',
                'explanation': 'A template cannot send an email.',
                'confidence': 'low',
            }
        )
        result = self.draft(prompt='email the label to my boss')
        self.assertFalse(result['drafted'])
        self.assertEqual(result['message'], 'A template cannot send an email.')
        self.assertNotIn('template', result)


class TemplateGuardTests(TemplateTestCase):
    """A draft that breaks a rule is thrown away before anybody sees it."""

    def refused(self, text):
        self.answering(answer(text))
        result = self.draft()
        self.assertFalse(result['drafted'], result)
        self.assertNotIn('template', result)
        self.assertNotIn('explanation', result)
        self.assertIn('thrown away', result['message'])
        return result['problems']

    def test_a_draft_that_would_change_a_record(self):
        problems = self.refused(label('{{ part.name }} {{ part.delete }}'))
        self.assertEqual(len(problems), 1)
        self.assertIn('could change the record', problems[0])

    def test_a_draft_that_calls_a_method_of_a_record(self):
        # No word on the list of actions, but a method all the same.
        for name in ('part.full_clean', 'part.refresh_from_db', 'part.get_absolute_url'):
            with self.subTest(name=name):
                problems = self.refused(label('{{ ' + name + ' }}'))
                self.assertEqual(len(problems), 1)
                self.assertIn('would run', problems[0])
        loop = label('{% for line in part.bom_items.all %}{{ line.full_clean }}{% endfor %}')
        self.assertIn('"line.full_clean" would run "full_clean"', self.refused(loop)[0])

    def test_a_draft_that_sends_data_away(self):
        problems = self.refused(label("<img src='https://example.org/p.png?name={{ part.name }}'>"))
        self.assertTrue(any('address outside InvenTree' in text for text in problems))

    def test_a_draft_that_reads_the_database_or_a_file(self):
        problems = self.refused(
            label("{% filter_db_model 'auth.user' as people %}{% include 'x.html' %}")
        )
        self.assertEqual(len(problems), 2)

    def test_a_draft_django_cannot_read(self):
        # The barcode library is not loaded, so Django does not know the tag.
        text = (
            '{% extends "label/label_base.html" %}'
            "{% block content %}<img src='{% qrcode qr_data %}'>{% endblock %}"
        )
        problems = self.refused(text)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith('Django cannot read the draft:'), problems)

    def test_fields_and_properties_are_not_taken_for_methods(self):
        fine = [
            'part.full_name',
            'part.total_stock',
            'part.category.pathstring',
            'part.creation_date',
            'user.username',
            'part.bom_items.count',
        ]
        self.assertEqual(template_draft.method_calls(fine), [])


class TemplateAccessTests(TemplateTestCase):
    """Who gets the tab, and what a request must hold."""

    def test_staff_get_the_tab_for_labels_and_reports(self):
        found = self.editors()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['title'], 'Draft with AI')
        self.assertTrue(found[0]['source'].endswith('TemplateEditor.js:getTemplateEditor'))
        self.assertEqual(found[0]['context']['kind'], 'label')
        self.assertEqual(found[0]['context']['feature']['key'], 'template_draft')
        self.assertEqual(self.editors('reporttemplate', 'build')[0]['context']['kind'], 'report')
        self.assertEqual(self.editors('something'), [])

    def test_only_staff_may_draft(self):
        self.user.is_staff = False
        self.user.save()
        self.assertEqual(self.editors(), [])
        self.start(
            'template_draft',
            expected_code=403,
            kind='label',
            template=self.part_label.pk,
            prompt='name',
        )
        self.assertEqual(AIUsageLog.objects.count(), 0)

    def test_the_feature_can_be_switched_off(self):
        self.plugin.set_setting('FEATURE_TEMPLATE_DRAFT', False)
        self.assertEqual(self.editors(), [])
        self.start(
            'template_draft',
            expected_code=404,
            kind='label',
            template=self.part_label.pk,
            prompt='name',
        )

    def test_the_request_is_checked(self):
        good = {'kind': 'label', 'template': self.part_label.pk, 'prompt': 'the name'}
        for change, field in (
            ({'kind': 'poster'}, 'kind'),
            ({'template': 987654}, 'template'),
            ({'template': 'x'}, 'template'),
            # A report id is not a label id.
            ({'kind': 'report', 'template': 987654}, 'template'),
            ({'prompt': ' '}, 'prompt'),
            ({'prompt': 'x' * 601}, 'prompt'),
            ({'code': 'x' * 30_001}, 'code'),
        ):
            with self.subTest(change=change):
                data = self.start('template_draft', expected_code=400, **{**good, **change})
                self.assertIn(field, str(data))
        self.assertEqual(AIUsageLog.objects.count(), 0)


class TemplateRenderTests(TemplateTestCase):
    """What the mock drafts prints for a real record, without an error."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        category = PartCategory.objects.create(name='Widgets', description='x')
        cls.part = Part.objects.create(
            name='Widget',
            description='A widget',
            IPN='W-1',
            category=category,
            salable=True,
            purchaseable=True,
        )
        cls.shelf = StockLocation.objects.create(name='Shelf 9', description='Top shelf')
        cls.item = StockItem.objects.create(
            part=cls.part, quantity=5, location=cls.shelf, batch='B7'
        )
        supplier = Company.objects.create(name='ACME Parts', is_supplier=True)
        supplier_part = SupplierPart.objects.create(part=cls.part, supplier=supplier, SKU='AC-1')
        cls.purchase = PurchaseOrder.objects.create(
            reference='PO-9001', supplier=supplier, description='Widgets for the shop'
        )
        PurchaseOrderLineItem.objects.create(order=cls.purchase, part=supplier_part, quantity=3)
        customer = Company.objects.create(name='Blue Ltd', is_customer=True)
        cls.sale = SalesOrder.objects.create(reference='SO-9001', customer=customer)
        SalesOrderLineItem.objects.create(order=cls.sale, part=cls.part, quantity=2)

    def printed(self, row, record, prompt):
        result = self.draft(row, prompt)
        self.assertTrue(result['drafted'], result)
        self.assertEqual(result['warnings'], [])
        context = row.get_context(record, user=self.user)
        return engines['django'].from_string(result['template']).render(context)

    def label_for(self, model):
        return LabelTemplate.objects.filter(model_type=model).first()

    def report_for(self, model):
        return ReportTemplate.objects.filter(model_type=model).first()

    def test_a_part_label(self):
        html = self.printed(self.label_for('part'), self.part, 'QR code, name, IPN and category')
        self.assertIn("<div class='main'>Widget</div>", html)
        self.assertIn('IPN: W-1', html)
        self.assertIn('Category: Widgets', html)
        self.assertIn('data:image', html)
        self.assertIn('height: 20.0mm', html)

    def test_a_stock_item_label(self):
        html = self.printed(
            self.label_for('stockitem'),
            self.item,
            'barcode, part name, quantity, batch, location and expiry',
        )
        self.assertIn('Widget', html)
        self.assertIn('Quantity: 5', html)
        self.assertIn('Batch: B7', html)
        self.assertIn('Location: Shelf 9', html)
        # No expiry date is set: nothing is printed for it, not the word "None".
        self.assertIn('Expires: \n', html.replace('</div>', '\n'))
        self.assertNotIn('None', html)

    def test_a_stock_location_label(self):
        html = self.printed(self.label_for('stocklocation'), self.shelf, 'name and description')
        self.assertIn('Shelf 9', html)
        self.assertIn('Description: Top shelf', html)

    def test_a_purchase_order_report(self):
        html = self.printed(
            self.report_for('purchaseorder'), self.purchase, 'supplier, description and the lines'
        )
        self.assertIn('<td>ACME Parts</td>', html)
        self.assertIn('<td>Widgets for the shop</td>', html)
        self.assertIn('<td>W-1 | Widget</td><td>AC-1</td><td>3</td><td>0</td>', html)
        self.assertNotIn('Nothing to show.', html)

    def test_a_sales_order_report(self):
        html = self.printed(self.report_for('salesorder'), self.sale, 'customer, total and lines')
        self.assertIn('<td>Blue Ltd</td>', html)
        self.assertIn('<td>W-1 | Widget</td><td>2</td><td>0</td>', html)

    def test_a_stock_location_report(self):
        html = self.printed(self.report_for('stocklocation'), self.shelf, 'name, path and stock')
        self.assertIn('<h2>Shelf 9</h2>', html)
        self.assertIn('<td>W-1 | Widget</td><td>W-1</td><td>5</td><td>B7</td>', html)

    def test_a_part_report_without_a_bom(self):
        html = self.printed(self.report_for('part'), self.part, 'QR code, name and description')
        self.assertIn('<h2>W-1 | Widget</h2>', html)
        self.assertIn('Nothing to show.', html)
        self.assertIn('data:image', html)

    def test_a_stock_item_report(self):
        html = self.printed(self.report_for('stockitem'), self.item, 'serial, batch and quantity')
        self.assertIn('<tr><th>Quantity</th><td>5</td></tr>', html)
        self.assertIn('<tr><th>Batch</th><td>B7</td></tr>', html)
