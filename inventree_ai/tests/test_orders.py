"""The order features (17 to 20), inside InvenTree."""

import shutil
import tempfile
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from common.models import Attachment
from company.models import Company, ManufacturerPart, SupplierPart
from django.core.files.base import ContentFile
from django.test import RequestFactory, override_settings
from InvenTree.cache import delete_session_cache
from InvenTree.unit_test import InvenTreeAPITestCase
from order.models import (
    PurchaseOrder,
    PurchaseOrderLineItem,
    ReturnOrder,
    ReturnOrderLineItem,
    SalesOrder,
    SalesOrderAllocation,
    SalesOrderLineItem,
    SalesOrderShipment,
)
from part.models import Part, PartCategory
from plugin import registry
from stock.models import StockItem, StockLocation

from inventree_ai import orders, queries
from inventree_ai.llm import mock_orders
from inventree_ai.models import AIJob, AIProposal, AIUsageLog

from .base import BASE, activate_plugin

# The day every test runs on.
ON = date(2026, 6, 15)
DEMO = Path(__file__).resolve().parent.parent.parent / 'demo'

EVERYTHING = [
    'part.view',
    'part.add',
    'stock.view',
    'purchase_order.view',
    'purchase_order.add',
    'sales_order.view',
    'sales_order.add',
    'return_order.view',
    'return_order.change',
]

QUOTE = """Acme Parts
Quote no: Q-2291
Date: 2026-06-10    Valid until: 2026-07-10
Prices in USD

Pos  Order code   Maker no.   Description     Qty    Unit price   Total
1    ACM-M3                   Screw M3        1,250  0.0042       5.25
2    X-77         NUT-0003    Hex nut         200    0.02         4.00
3    ACM-W3                   Washer M3       50     0.01         0.50
4    ACM-G1                   Gasket 3 mm     10     0.50         5.00

Total USD 14.75
"""

EMAIL = """From: Dana Whitfield <dana@zeta.example>
Subject: Order, our PO 4500018823

- 12 x Red Chair
- 4 x Blue Table (TB-200)
- 2 x standing desk frame
- 3 x Bracket

We need the goods by 2026-07-15.
"""


def days(count):
    return ON + timedelta(days=count)


@contextmanager
def answering(task, answer):
    """Let the mock backend give this answer for one task."""
    with mock.patch.object(mock_orders, task, lambda facts: answer):
        yield


def quote_answer(*lines, **more):
    return {
        'is_quote': True,
        'supplier_name': 'Acme Parts',
        'quote_number': 'Q-9',
        'quote_date': '',
        'valid_until': '',
        'currency': 'USD',
        'lines': [
            {
                'sku': sku,
                'mpn': mpn,
                'description': words,
                'quantity': quantity,
                'unit_price': price,
            }
            for sku, mpn, words, quantity, price in lines
        ],
        'reasoning': 'Read from the table.',
        'confidence': 'high',
        **more,
    }


def order_answer(*lines, **more):
    return {
        'is_order': True,
        'customer_name': 'Zeta Labs',
        'customer_reference': 'PO-1',
        'wanted_by': '',
        'currency': '',
        'lines': [
            {'item': item, 'part_number': number, 'quantity': quantity, 'unit_price': price}
            for item, number, quantity, price in lines
        ],
        'reasoning': 'Read from the list.',
        'confidence': 'high',
        **more,
    }


class OrderTestCase(InvenTreeAPITestCase):
    """A supplier, a customer, and a few parts that are bought and sold."""

    roles = EVERYTHING
    # In a test the job runs inside the request that starts it.
    MAX_QUERY_TIME = 30

    @classmethod
    def setUpClass(cls):
        # Attachments must not land in the real media folder.
        cls._media = tempfile.mkdtemp(prefix='inventree-ai-tests-')
        cls._media_override = override_settings(MEDIA_ROOT=cls._media)
        cls._media_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._media_override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        hardware = PartCategory.objects.create(name='Hardware', description='x')
        cls.shelf = StockLocation.objects.create(name='Shelf A')

        def part(name, **more):
            values = {'purchaseable': True, 'component': True, 'category': hardware, **more}
            return Part.objects.create(name=name, description=f'{name} part', **values)

        cls.acme = Company.objects.create(name='Acme Parts', is_supplier=True, currency='USD')
        cls.zeta = Company.objects.create(name='Zeta Labs', is_customer=True, is_supplier=False)
        maker = Company.objects.create(name='Makers Inc', is_manufacturer=True, is_supplier=False)

        cls.screw = part('Screw M3', IPN='HW-001')
        cls.screw_source = SupplierPart.objects.create(
            part=cls.screw, supplier=cls.acme, SKU='ACM-M3'
        )
        cls.nut = part('Nut M3')
        made = ManufacturerPart.objects.create(part=cls.nut, manufacturer=maker, MPN='NUT-0003')
        cls.nut_source = SupplierPart.objects.create(
            part=cls.nut, supplier=cls.acme, SKU='ACM-N3', manufacturer_part=made
        )
        # In the catalogue, but Acme does not sell it to us yet.
        cls.washer = part('Washer M3', IPN='HW-003')

        def sold(name, quantity=0, **more):
            item = part(name, purchaseable=False, salable=True, **more)
            if quantity:
                StockItem.objects.create(part=item, quantity=quantity, location=cls.shelf)
            return item

        cls.chair = sold('Red Chair', 25)
        cls.table = sold('Blue Table', 2, IPN='TB-200')
        # Two parts nobody can tell apart by name.
        sold('Bracket', IPN='BR-1')
        sold('Bracket', IPN='BR-2')
        cls.widget = sold('Widget', trackable=True)

    def setUp(self):
        super().setUp()
        self.ensurePluginsLoaded()
        activate_plugin()
        self.plugin = registry.get_plugin('inventree-ai')
        for key, value in {'AI_ENABLED': True, 'BACKEND': 'mock', 'API_KEY': ''}.items():
            self.plugin.set_setting(key, value)
        patcher = mock.patch.object(queries, 'today', return_value=ON)
        patcher.start()
        self.addCleanup(patcher.stop)

    def only_roles(self, *roles):
        self.clearRoles()
        for role in roles:
            self.assignRole(role=role)
        delete_session_cache()
        for cached in ('_perm_cache', '_user_perm_cache', '_group_perm_cache'):
            vars(self.user).pop(cached, None)

    def without(self, *roles):
        self.only_roles(*[role for role in EVERYTHING if role not in roles])

    def start(self, feature, record, expected_code=201, **params):
        data = {'feature': feature, 'model_id': record.pk}
        if params:
            data['params'] = params
        return self.post(f'{BASE}jobs/', data, expected_code=expected_code, format='json').data

    def run_feature(self, feature, record, **params):
        """Run a feature and return its job."""
        job = self.start(feature, record, **params)
        self.assertEqual(job['status'], 'done', job)
        return job

    def read(self, feature, record, **params):
        """Run a feature and return its result."""
        return self.run_feature(feature, record, **params)['result']

    def approve(self, proposal, expected_code=200, **data):
        url = f'{BASE}proposals/{proposal.pk}/approve/'
        return self.post(url, data, expected_code=expected_code, format='json').data

    def pending(self, kind, record):
        return AIProposal.objects.filter(
            kind=kind, model_id=record.pk, status=AIProposal.Status.PENDING
        )

    def rows(self, proposal):
        listed = self.get(
            f'{BASE}proposals/', {'model_type': proposal.model_type, 'model_id': proposal.model_id}
        ).data
        return next(item for item in listed if item['pk'] == proposal.pk)['rows']

    def panel(self, model_type, record):
        request = RequestFactory().get('/')
        request.user = self.user
        context = {'target_model': model_type, 'target_id': record.pk}
        panels = self.plugin.get_ui_panels(request, context)
        return panels[0]['context']['features'] if panels else []

    @staticmethod
    def by_title(result):
        return {item['title']: item for item in result['findings']}

    @staticmethod
    def figures(item):
        return dict(item['figures'])


class QuoteTests(OrderTestCase):
    """Feature 17: a supplier's quote becomes a suggested purchase order."""

    def read_quote(self, text=QUOTE):
        return self.read('supplier_quote', self.acme, text=text)

    def test_each_line_is_matched_by_exact_rules(self):
        result = self.read_quote()
        self.assertEqual(
            result['headline'],
            'Quote Q-2291 has 4 lines: 2 on the suggested order, '
            '2 that this supplier does not sell you yet.',
        )
        self.assertEqual(
            result['figures'],
            [
                ['Quote', 'Q-2291'],
                ['From', 'Acme Parts'],
                ['Date', '2026-06-10'],
                ['Valid until', '2026-07-10'],
                ['Currency', 'USD'],
            ],
        )
        found = self.by_title(result)
        self.assertEqual(list(found), ['Screw M3', 'Nut M3', 'Washer M3', 'Gasket 3 mm'])
        screw = found['Screw M3']
        self.assertEqual(screw['level'], 'low')
        self.assertEqual(screw['reason'], 'Found by its order code. It is on the suggested order.')
        self.assertEqual(screw['link'], {'model': 'part', 'pk': self.screw.pk})
        self.assertEqual(
            self.figures(screw),
            {'Order code': 'ACM-M3', 'Quantity': '1250', 'Unit price': '0.0042 USD'},
        )
        # Another order code, but the maker's number is that of a supplier part.
        self.assertIn('manufacturer part number', found['Nut M3']['reason'])
        washer = found['Washer M3']
        self.assertEqual(washer['level'], 'high')
        self.assertIn('This is Washer M3 in the catalogue, found by its name.', washer['reason'])
        self.assertIn('Acme Parts is not set as a supplier of it yet', washer['reason'])
        self.assertIn('Nothing in the catalogue matches', found['Gasket 3 mm']['reason'])
        self.assertIsNone(found['Gasket 3 mm']['link'])
        self.assertIn('looked up in the pasted text', ' '.join(result['basis']))

    def test_the_suggested_order_carries_prices_and_the_quote_number(self):
        job = self.run_feature('supplier_quote', self.acme, text=QUOTE)
        order = self.pending('purchase_order.create', self.acme).get()
        self.assertIn(order.pk, job['result']['proposals'])
        self.assertEqual(order.title, 'Purchase order from quote Q-2291')
        self.assertEqual(order.confidence, 'high')
        self.assertEqual(
            order.payload,
            {
                'currency': 'USD',
                'reference': 'Q-2291',
                'description': 'From a supplier quote, read by the AI assistant (Q-2291)',
                'lines': [
                    {
                        'supplier_part': self.screw_source.pk,
                        'quantity': 1250,
                        'note': 'Quote line: Screw M3',
                        'price': 0.0042,
                    },
                    {
                        'supplier_part': self.nut_source.pk,
                        'quantity': 200,
                        'note': 'Quote line: Hex nut',
                        'price': 0.02,
                    },
                ],
            },
        )
        rows = self.rows(order)
        self.assertEqual(rows[0]['label'], 'Screw M3 (ACM-M3)')
        self.assertEqual(rows[0]['proposed'], '1250')
        self.assertEqual(rows[0]['note'], 'Unit price 0.0042 USD. Quote line: Screw M3')
        self.assertTrue(rows[0]['editable'] and rows[0]['optional'])

    def test_approving_creates_a_draft_order_with_the_quoted_prices(self):
        self.read_quote()
        proposal = self.pending('purchase_order.create', self.acme).get()
        answer = self.approve(proposal, values={f'line-{self.nut_source.pk}': '300'})
        self.assertEqual(answer['status'], 'approved')
        order = PurchaseOrder.objects.get(pk=answer['applied']['purchase_order'])
        self.assertEqual((order.supplier, order.status), (self.acme, 10))
        self.assertEqual(order.supplier_reference, 'Q-2291')
        self.assertIn('From a supplier quote', order.description)
        self.assertEqual(order.created_by, self.user)
        lines = {line.part_id: line for line in order.lines.all()}
        screw, nut = lines[self.screw_source.pk], lines[self.nut_source.pk]
        self.assertEqual((float(screw.quantity), float(nut.quantity)), (1250, 300))
        self.assertAlmostEqual(float(screw.purchase_price.amount), 0.0042)
        self.assertEqual(str(screw.purchase_price.currency), 'USD')
        self.assertAlmostEqual(float(nut.purchase_price.amount), 0.02)

    def test_new_supplier_parts_first_then_the_order(self):
        self.read_quote()
        proposal = self.pending('supplier_part.create', self.acme).get()
        rows = self.rows(proposal)
        self.assertEqual(
            [(row['label'], row['proposed'], row['editable']) for row in rows],
            [
                ('ACM-W3', 'Supplier part of HW-003 | Washer M3', False),
                ('ACM-G1 (new part)', 'Gasket 3 mm', True),
            ],
        )
        parts = Part.objects.count()
        answer = self.approve(proposal, values={'item-1': 'Gasket 3 mm, rubber'})
        self.assertEqual(answer['status'], 'approved')
        self.assertEqual(Part.objects.count(), parts + 1)
        gasket = Part.objects.get(pk=answer['applied']['parts'][0])
        self.assertEqual(gasket.name, 'Gasket 3 mm, rubber')
        self.assertTrue(gasket.purchaseable and gasket.active)
        made = SupplierPart.objects.filter(pk__in=answer['applied']['supplier_parts'])
        self.assertEqual(
            sorted((source.SKU, source.part.name) for source in made),
            [('ACM-G1', 'Gasket 3 mm, rubber'), ('ACM-W3', 'Washer M3')],
        )
        self.assertTrue(all(source.supplier == self.acme for source in made))

        # Read again: now the supplier sells all four.
        result = self.read_quote()
        self.assertEqual(result['headline'], 'Quote Q-2291 has 4 lines: 4 on the suggested order.')
        self.assertFalse(self.pending('supplier_part.create', self.acme).exists())
        order = self.pending('purchase_order.create', self.acme).get()
        self.assertEqual(len(order.payload['lines']), 4)

    def test_a_new_part_needs_the_right_to_add_parts(self):
        self.read_quote()
        proposal = self.pending('supplier_part.create', self.acme).get()
        self.without('part.add')
        parts = Part.objects.count()
        self.approve(proposal, expected_code=403)
        self.assertEqual(Part.objects.count(), parts)
        # Without the new part, the rest can be approved.
        answer = self.approve(proposal, skip=['item-1'])
        self.assertEqual(answer['applied']['parts'], [])
        self.assertTrue(SupplierPart.objects.filter(supplier=self.acme, SKU='ACM-W3').exists())

    def test_an_order_code_that_was_added_in_the_meantime_stops_the_approval(self):
        self.read_quote()
        proposal = self.pending('supplier_part.create', self.acme).get()
        SupplierPart.objects.create(part=self.washer, supplier=self.acme, SKU='acm-w3')
        answer = self.approve(proposal, expected_code=400)
        self.assertIn('already has a part with this order code', str(answer['ACM-W3']))
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, AIProposal.Status.PENDING)
        # Nothing was written, also not the part of the other row.
        self.assertFalse(Part.objects.filter(name__startswith='Gasket').exists())

    def test_only_the_name_of_a_new_part_can_be_edited(self):
        self.read_quote()
        proposal = self.pending('supplier_part.create', self.acme).get()
        answer = self.approve(proposal, expected_code=400, values={'item-0': 'Something else'})
        self.assertIn('Only the name of a new part', str(answer))
        self.approve(proposal, expected_code=400, skip=['item-0', 'item-1'])

    def test_a_number_that_is_not_in_the_text_is_marked(self):
        answer = quote_answer(('ACM-M3', '', 'Screw M3', 1300, 0.0042))
        with answering('quote_read', answer):
            result = self.read_quote()
        screw = self.by_title(result)['Screw M3']
        self.assertEqual(screw['level'], 'medium')
        self.assertIn(
            'Check it against the document: the quantity is not in the text as a number.',
            screw['reason'],
        )
        # It is still on the order: a person decides.
        self.assertTrue(self.pending('purchase_order.create', self.acme).exists())

    def test_lines_that_cannot_be_used_are_left_out_and_say_why(self):
        answer = quote_answer(
            ('ACM-M3', '', 'Screw M3', 100, 0.01),
            ('ACM-M3', '', 'Screw M3 again', 50, 0.01),
            ('ACM-N3', '', 'Nut M3', 0, 0.02),
            ('ACM-B1', '', 'Bracket', 5, 1),
            ('', '', 'Something with no code', 5, 1),
        )
        Part.objects.filter(name='Bracket').update(purchaseable=True)
        with answering('quote_read', answer):
            result = self.read('supplier_quote', self.acme, text='anything')
        self.assertEqual(
            result['headline'], 'Quote Q-9 has 5 lines: 1 on the suggested order, 4 left out.'
        )
        reasons = [item['reason'] for item in result['findings']]
        self.assertIn('same supplier part is on an earlier line', reasons[1])
        self.assertIn('states no quantity', reasons[2])
        self.assertIn('Several parts match by name: Bracket', reasons[3])
        self.assertIn('no order code of its own', reasons[4])
        self.assertEqual(
            len(self.pending('purchase_order.create', self.acme).get().payload['lines']), 1
        )
        self.assertFalse(self.pending('supplier_part.create', self.acme).exists())

    def test_what_is_odd_about_the_quote_is_said_first(self):
        answer = quote_answer(
            ('ACM-M3', '', 'Screw M3', 100, 0.01),
            supplier_name='Bolt Bros',
            valid_until='2026-06-01',
            currency='XTS',
        )
        with answering('quote_read', answer):
            result = self.read('supplier_quote', self.acme, text='100 0.01 ACM-M3')
        found = self.by_title(result)
        self.assertEqual(
            list(found)[:3], ['Another supplier?', 'The quote has run out', 'Prices left out']
        )
        self.assertIn('names "Bolt Bros" as its supplier', found['Another supplier?']['reason'])
        self.assertIn(
            'valid until 2026-06-01, 14 days ago', found['The quote has run out']['reason']
        )
        self.assertIn('XTS', found['Prices left out']['reason'])
        payload = self.pending('purchase_order.create', self.acme).get().payload
        self.assertNotIn('currency', payload)
        self.assertNotIn('price', payload['lines'][0])

    def test_a_longer_name_of_the_same_company_is_fine(self):
        answer = quote_answer(
            ('ACM-M3', '', 'Screw M3', 100, 0.01), supplier_name='ACME Parts Ltd.'
        )
        with answering('quote_read', answer):
            result = self.read('supplier_quote', self.acme, text='100 0.01 ACM-M3')
        self.assertNotIn('Another supplier?', self.by_title(result))

    def test_text_that_is_not_a_quote_changes_nothing(self):
        self.read_quote()
        open_before = self.pending('purchase_order.create', self.acme).count()
        result = self.read_quote('Thank you for your enquiry. We will come back to you.')
        self.assertEqual(result['headline'], 'This does not look like a quote.')
        self.assertEqual(result['findings'], [])
        self.assertIn('No line with an item', result['summary'])
        self.assertEqual(self.pending('purchase_order.create', self.acme).count(), open_before)

    def test_a_new_reading_replaces_the_open_suggestions(self):
        self.read_quote()
        first = self.pending('purchase_order.create', self.acme).get()
        with answering('quote_read', quote_answer(('ACM-G1', '', 'Gasket', 10, 0.5))):
            self.read_quote()
        first.refresh_from_db()
        self.assertEqual(first.status, AIProposal.Status.SUPERSEDED)
        self.assertFalse(self.pending('purchase_order.create', self.acme).exists())
        self.assertEqual(self.pending('supplier_part.create', self.acme).count(), 1)

    def test_the_sample_pdf_is_read_from_an_attachment(self):
        sheet = Attachment.objects.create(
            model_type='company',
            model_id=self.acme.pk,
            attachment=ContentFile(
                (DEMO / 'quote-northfield.pdf').read_bytes(), name='quote-northfield.pdf'
            ),
            upload_user=self.user,
        )
        result = self.read('supplier_quote', self.acme, attachment=sheet.pk)
        self.assertEqual(
            result['headline'],
            'Quote NQ-48213 has 5 lines: 5 that this supplier does not sell you yet.',
        )
        # The quote is from another company than the one it is attached to.
        self.assertIn('Another supplier?', self.by_title(result))
        self.assertIn('A PDF cannot be searched this way', ' '.join(result['basis']))
        items = self.pending('supplier_part.create', self.acme).get().payload['items']
        self.assertEqual(items[3]['mpn'], 'MCP2561SN')

    def test_text_or_one_attached_pdf_and_nothing_else(self):
        other = Attachment.objects.create(
            model_type='company',
            model_id=self.zeta.pk,
            attachment=ContentFile(b'%PDF-1.4', name='q.pdf'),
            upload_user=self.user,
        )
        notes = Attachment.objects.create(
            model_type='company',
            model_id=self.acme.pk,
            attachment=ContentFile(b'notes', name='notes.txt'),
            upload_user=self.user,
        )
        answer = self.start('supplier_quote', self.acme, expected_code=400)
        self.assertIn('Paste the text', str(answer['text']))
        answer = self.start('supplier_quote', self.acme, expected_code=400, text='   ')
        self.assertIn('Paste the text', str(answer['text']))
        answer = self.start(
            'supplier_quote', self.acme, expected_code=400, text='x', attachment=notes.pk
        )
        self.assertIn('not both', str(answer['text']))
        answer = self.start('supplier_quote', self.acme, expected_code=400, attachment=other.pk)
        self.assertIn('attached to this record', str(answer['attachment']))
        answer = self.start('supplier_quote', self.acme, expected_code=400, attachment=notes.pk)
        self.assertIn('not a PDF', str(answer['attachment']))
        answer = self.start('supplier_quote', self.acme, expected_code=400, text='x' * 20001)
        self.assertIn('The limit is 20000', str(answer['text']))
        self.assertFalse(AIJob.objects.exists())

    def test_the_panel_follows_the_kind_of_company_and_the_rights(self):
        features = self.panel('company', self.acme)
        self.assertEqual([feature['key'] for feature in features], ['supplier_quote'])
        quote = features[0]
        self.assertEqual(
            (quote['view'], quote['input'], quote['accept']), ('advice', 'text', '.pdf')
        )
        self.assertTrue(quote['can_run'])
        self.assertIn('Paste the quote here', quote['hint'])
        self.assertEqual(
            [feature['key'] for feature in self.panel('company', self.zeta)], ['customer_order']
        )
        Company.objects.filter(pk=self.acme.pk).update(is_customer=True)
        self.assertEqual(
            [feature['key'] for feature in self.panel('company', self.acme)],
            ['supplier_quote', 'customer_order'],
        )
        # A customer is not sent quotes by us to read.
        self.start('supplier_quote', self.zeta, expected_code=400, text=QUOTE)

        self.without('purchase_order.add')
        self.assertFalse(self.panel('company', self.acme)[0]['can_run'])
        self.start('supplier_quote', self.acme, expected_code=403, text=QUOTE)
        self.plugin.set_setting('FEATURE_SUPPLIER_QUOTE', False)
        self.assertEqual(
            [feature['key'] for feature in self.panel('company', self.acme)], ['customer_order']
        )
        self.start('supplier_quote', self.acme, expected_code=404, text=QUOTE)

    def test_viewing_the_company_is_not_enough_to_see_the_suggestions(self):
        self.read_quote()
        url, query = f'{BASE}proposals/', {'model_type': 'company', 'model_id': self.acme.pk}
        self.assertEqual(len(self.get(url, query).data), 2)
        # The sales role brings companies, but neither purchase orders nor supplier parts.
        self.only_roles('sales_order.view')
        self.assertEqual(self.get(url, query).data, [])
        proposal = AIProposal.objects.filter(kind='purchase_order.create').get()
        self.approve(proposal, expected_code=403)


class CustomerOrderTests(OrderTestCase):
    """Feature 18: a customer's message becomes a suggested sales order."""

    def read_order(self, text=EMAIL):
        return self.read('customer_order', self.zeta, text=text)

    def test_only_exact_matches_go_on_the_order(self):
        result = self.read_order()
        self.assertEqual(
            result['headline'],
            'The message asks for 4 items: 2 on the suggested order, 2 left out.',
        )
        self.assertEqual(
            result['figures'],
            [
                ['From', 'Dana Whitfield'],
                ['Their reference', '4500018823'],
                ['Wanted by', '2026-07-15'],
            ],
        )
        found = self.by_title(result)
        chair = found['Red Chair']
        self.assertEqual(chair['level'], 'low')
        self.assertEqual(chair['reason'], 'Found by its name. It is on the suggested order.')
        self.assertEqual(
            self.figures(chair), {'They wrote': 'Red Chair', 'Quantity': '12', 'In stock': '25'}
        )
        table = found['Blue Table']
        self.assertEqual(table['level'], 'medium')
        self.assertEqual(
            table['reason'],
            'Found by its internal part number. It is on the suggested order. Only 2 in stock.',
        )
        self.assertIn('Nothing among the parts you sell', found['standing desk frame']['reason'])
        self.assertIn('Several parts match by name: Bracket', found['Bracket']['reason'])
        self.assertEqual(result['left_out'], [])

    def test_approving_creates_a_draft_sales_order(self):
        self.read_order()
        proposal = self.pending('sales_order.create', self.zeta).get()
        self.assertEqual(proposal.title, 'Sales order for Zeta Labs (their reference 4500018823)')
        self.assertIn('2 could not be matched and are not on it', proposal.summary)
        rows = self.rows(proposal)
        self.assertEqual(
            [(row['label'], row['proposed'], row['note']) for row in rows],
            [
                ('Red Chair', '12', 'The customer wrote: Red Chair'),
                ('TB-200 | Blue Table', '4', 'The customer wrote: Blue Table'),
            ],
        )
        answer = self.approve(
            proposal, values={f'line-{self.chair.pk}': '10'}, skip=[f'line-{self.table.pk}']
        )
        self.assertEqual(answer['status'], 'approved')
        order = SalesOrder.objects.get(pk=answer['applied']['sales_order'])
        self.assertEqual(answer['applied']['reference'], order.reference)
        self.assertEqual((order.customer, order.status), (self.zeta, 10))
        self.assertEqual(order.customer_reference, '4500018823')
        self.assertEqual(order.target_date, date(2026, 7, 15))
        self.assertEqual(order.description, 'From a customer message, read by the AI assistant')
        self.assertEqual(order.created_by, self.user)
        line = order.lines.get()
        self.assertEqual((line.part, float(line.quantity)), (self.chair, 10))
        self.assertEqual(line.notes, 'The customer wrote: Red Chair')

    def test_a_price_the_customer_names_goes_on_the_line(self):
        with answering('order_read', order_answer(('Red Chair', '', 3, 49.5), currency='USD')):
            self.read_order('3 Red Chair 49.5')
        proposal = self.pending('sales_order.create', self.zeta).get()
        self.assertEqual(self.rows(proposal)[0]['note'].split('.')[0], 'Unit price 49')
        answer = self.approve(proposal)
        line = SalesOrder.objects.get(pk=answer['applied']['sales_order']).lines.get()
        self.assertAlmostEqual(float(line.sale_price.amount), 49.5)
        self.assertEqual(str(line.sale_price.currency), 'USD')

    def test_a_loose_name_gets_the_closest_part_named_but_is_left_out(self):
        result = self.read_order('- 5 x big red chairs')
        self.assertEqual(result['headline'], 'The message asks for 1 item: 1 left out.')
        line = result['findings'][0]
        self.assertEqual(line['level'], 'high')
        self.assertIn('The closest is Red Chair.', line['reason'])
        self.assertIn('add it to the draft order by hand', line['reason'])
        self.assertEqual(line['link'], {'model': 'part', 'pk': self.chair.pk})
        self.assertFalse(self.pending('sales_order.create', self.zeta).exists())

    def test_a_date_that_has_passed_is_not_set(self):
        answer = order_answer(('Red Chair', '', 1, 0), wanted_by='2026-06-01')
        with answering('order_read', answer):
            result = self.read_order('1 Red Chair')
        self.assertIn(
            'which is in the past', self.by_title(result)['The date has passed']['reason']
        )
        payload = self.pending('sales_order.create', self.zeta).get().payload
        self.assertNotIn('target_date', payload)

    def test_without_the_right_to_view_stock_no_stock_is_shown(self):
        self.without('stock.view')
        result = self.read_order()
        self.assertNotIn('In stock', self.figures(self.by_title(result)['Blue Table']))
        self.assertEqual(self.by_title(result)['Blue Table']['level'], 'low')
        self.assertIn('you may not view stock', result['left_out'][0])

    def test_a_question_is_not_an_order(self):
        result = self.read_order('Could you tell me when my chairs will arrive?')
        self.assertEqual(result['headline'], 'This does not look like an order.')
        self.assertFalse(AIProposal.objects.exists())

    def test_a_part_that_is_no_longer_sold_stops_the_approval(self):
        self.read_order()
        proposal = self.pending('sales_order.create', self.zeta).get()
        Part.objects.filter(pk=self.table.pk).update(salable=False)
        orders_before = SalesOrder.objects.count()
        answer = self.approve(proposal, expected_code=400)
        self.assertIn('can no longer be sold', str(answer['skip']))
        self.assertEqual(SalesOrder.objects.count(), orders_before)
        self.approve(proposal, skip=[f'line-{self.table.pk}'])

    def test_it_needs_the_right_to_add_sales_orders(self):
        self.read_order()
        proposal = self.pending('sales_order.create', self.zeta).get()
        self.without('sales_order.add')
        self.assertFalse(self.panel('company', self.zeta)[0]['can_run'])
        self.start('customer_order', self.zeta, expected_code=403, text=EMAIL)
        self.approve(proposal, expected_code=403)
        # A supplier does not send us orders.
        self.only_roles(*EVERYTHING)
        self.start('customer_order', self.acme, expected_code=400, text=EMAIL)


class StatusTestCase(OrderTestCase):
    """Orders in different states."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.purchase = PurchaseOrder.objects.create(
            reference=PurchaseOrder.generate_reference(), supplier=cls.acme, status=20
        )
        PurchaseOrderLineItem.objects.create(
            order=cls.purchase, part=cls.screw_source, quantity=100, received=100
        )
        cls.late_line = PurchaseOrderLineItem.objects.create(
            order=cls.purchase, part=cls.nut_source, quantity=50, received=20
        )
        # After the lines: saving a line saves its order too.
        PurchaseOrder.objects.filter(pk=cls.purchase.pk).update(
            issue_date=days(-20), target_date=days(-4)
        )
        cls.purchase.refresh_from_db()

        cls.sale = SalesOrder.objects.create(
            reference=SalesOrder.generate_reference(), customer=cls.zeta, status=15
        )
        cls.chair_line = SalesOrderLineItem.objects.create(
            order=cls.sale, part=cls.chair, quantity=10
        )
        SalesOrderLineItem.objects.create(order=cls.sale, part=cls.table, quantity=5)
        SalesOrder.objects.filter(pk=cls.sale.pk).update(target_date=days(2))
        cls.sale.refresh_from_db()

        cls.returned = ReturnOrder.objects.create(
            reference=ReturnOrder.generate_reference(),
            customer=cls.zeta,
            status=20,
            description='Some units came back from the field',
        )

        def unit(serial):
            return StockItem.objects.create(part=cls.widget, quantity=1, serial=serial)

        cls.smoked = ReturnOrderLineItem.objects.create(
            order=cls.returned,
            item=unit('25'),
            quantity=1,
            received_date=days(-2),
            notes='Apparently let out the magic smoke',
        )
        cls.wrong = ReturnOrderLineItem.objects.create(
            order=cls.returned, item=unit('33'), quantity=1, notes='Wrong color'
        )
        cls.silent = ReturnOrderLineItem.objects.create(
            order=cls.returned, item=unit('40'), quantity=1, notes='see email'
        )


class OrderStatusTests(StatusTestCase):
    """Feature 19: where an order stands."""

    def test_a_purchase_order_that_is_late(self):
        result = self.read('order_status_purchaseorder', self.purchase)
        self.assertEqual(
            result['headline'], 'Placed 20 days ago. 1 of 2 lines are received in full.'
        )
        self.assertEqual(result['level'], 'high')
        self.assertEqual(
            result['figures'],
            [
                ['Status', 'Placed'],
                ['Target', '2026-06-11 (4 days ago)'],
                ['Lines', '2'],
                ['Received', '1'],
            ],
        )
        order, line = result['findings']
        self.assertEqual(order['reason'], 'The target date 2026-06-11 passed 4 days ago.')
        self.assertEqual(order['note'], 'Ask the supplier for a new delivery date.')
        self.assertEqual(line['title'], 'Nut M3 (ACM-N3)')
        self.assertEqual(line['reason'], '20 of 50 received. It was due 4 days ago.')
        self.assertEqual(line['link'], {'model': 'part', 'pk': self.nut.pk})
        # One paragraph, and every number in it is a number of the order.
        self.assertIn('The target date 2026-06-11 passed 4 days ago.', result['summary'])
        self.assertEqual(result['dropped'], 0)
        self.assertEqual((result['found'], result['checked']), (2, 2))

    def test_a_sales_order_is_checked_against_free_stock(self):
        shipment = SalesOrderShipment.objects.create(order=self.sale, reference='1')
        item = StockItem.objects.filter(part=self.chair).get()
        SalesOrderAllocation.objects.create(
            line=self.chair_line, shipment=shipment, item=item, quantity=4
        )
        result = self.read('order_status_salesorder', self.sale)
        self.assertEqual(result['headline'], 'In progress. 0 of 2 lines are shipped in full.')
        found = self.by_title(result)
        self.assertEqual(
            found['TB-200 | Blue Table']['reason'],
            '0 of 5 shipped. 5 still to set aside, but only 2 are free in stock: short by 3.',
        )
        self.assertEqual(found['TB-200 | Blue Table']['level'], 'high')
        # 25 in stock, 4 of them set aside for this very order.
        self.assertEqual(
            found['Red Chair']['reason'],
            '0 of 10 shipped. 6 still to set aside. 21 are free in stock.',
        )
        self.assertEqual(found['The order']['reason'], 'The target date 2026-06-17 is in 2 days.')
        self.assertIn(['Shipments waiting', '1'], result['figures'])

    def test_without_the_right_to_view_stock_nothing_is_called_short(self):
        self.without('stock.view')
        result = self.read('order_status_salesorder', self.sale)
        table = self.by_title(result)['TB-200 | Blue Table']
        self.assertEqual(table['reason'], '0 of 5 shipped. 5 still to set aside.')
        self.assertEqual(table['level'], 'medium')
        self.assertIn('you may not view stock', result['left_out'][0])

    def test_a_return_order_says_what_is_back_and_what_is_decided(self):
        result = self.read('order_status_returnorder', self.returned)
        self.assertEqual(
            result['headline'], 'In progress. 1 of 3 items are back, 0 of 3 have an outcome.'
        )
        first = result['findings'][0]
        self.assertEqual(first['title'], 'Widget (serial 25)')
        self.assertEqual(first['reason'], 'Received back, but what happens with it is not decided.')
        self.assertIn('Decide what happens with the item', first['note'])

    def test_a_closed_order_needs_no_model_call(self):
        PurchaseOrder.objects.filter(pk=self.purchase.pk).update(status=30, complete_date=days(-1))
        calls = AIUsageLog.objects.count()
        result = self.read('order_status_purchaseorder', self.purchase)
        self.assertEqual(
            result['headline'],
            'Complete since 2026-06-14. That was 3 days after the target date.',
        )
        self.assertEqual((result['findings'], result['summary'], result['basis']), ([], '', []))
        self.assertEqual(AIUsageLog.objects.count(), calls)

    def test_a_sentence_with_a_number_from_nowhere_is_dropped(self):
        def invented(facts):
            keys = [item['key'] for item in facts['findings']]
            return {
                'summary': 'It will arrive in 9 days.',
                'notes': [
                    {'key': keys[0], 'note': 'The supplier is 4 days late.'},
                    {'key': keys[1], 'note': 'About 60 percent is still missing.'},
                ],
            }

        with mock.patch.object(mock_orders, 'order_status_notes', invented):
            result = self.read('order_status_purchaseorder', self.purchase)
        self.assertEqual(result['summary'], '')
        self.assertEqual(result['findings'][0]['note'], 'The supplier is 4 days late.')
        self.assertEqual(result['findings'][1]['note'], '')
        self.assertEqual(result['dropped'], 2)
        # What the software states stands on its own.
        self.assertEqual(
            result['findings'][1]['reason'], '20 of 50 received. It was due 4 days ago.'
        )

    def test_the_panel_is_on_each_kind_of_order_and_a_reader_may_use_it(self):
        self.only_roles('purchase_order.view', 'sales_order.view', 'return_order.view')
        for model_type, record in (
            ('purchaseorder', self.purchase),
            ('salesorder', self.sale),
            ('returnorder', self.returned),
        ):
            features = {feature['key']: feature for feature in self.panel(model_type, record)}
            status = features[f'order_status_{model_type}']
            self.assertEqual((status['view'], status['can_run']), ('advice', True))
            self.read(f'order_status_{model_type}', record)
        self.only_roles('part.view')
        self.assertEqual(self.panel('purchaseorder', self.purchase), [])
        self.start('order_status_purchaseorder', self.purchase, expected_code=403)
        self.only_roles(*EVERYTHING)
        self.plugin.set_setting('FEATURE_ORDER_STATUS', False)
        keys = [feature['key'] for feature in self.panel('salesorder', self.sale)]
        self.assertEqual(keys, ['history_salesorder'])
        self.start('order_status_salesorder', self.sale, expected_code=404)
        self.plugin.set_setting('FEATURE_HISTORY', False)
        self.assertEqual(self.panel('salesorder', self.sale), [])

    def test_orders_as_the_rules_get_them(self):
        state = orders.order_state('purchaseorder', self.purchase)
        self.assertEqual(
            (state.kind, state.status, state.partner), ('purchase', 'placed', 'Acme Parts')
        )
        self.assertEqual(state.target, days(-4))
        self.assertEqual(
            [(line.quantity, line.done) for line in state.lines], [(100, 100), (50, 20)]
        )
        back = orders.order_state('returnorder', self.returned)
        self.assertEqual(
            [(line.done, line.outcome) for line in back.lines], [(1, ''), (0, ''), (0, '')]
        )
        ReturnOrderLineItem.objects.filter(pk=self.wrong.pk).update(outcome=40)
        back = orders.order_state('returnorder', self.returned)
        self.assertEqual(back.lines[1].outcome, 'replace')


class ReturnTriageTests(StatusTestCase):
    """Feature 20: what to do with each returned item."""

    def sort(self):
        return self.run_feature('return_triage', self.returned)

    def test_the_notes_give_the_outcomes(self):
        job = self.sort()
        proposal = AIProposal.objects.get(pk=job['result']['proposal'])
        self.assertEqual(proposal.kind, 'return_order.triage')
        self.assertEqual(proposal.title, f'Outcomes for {self.returned.reference}')
        self.assertIn('No outcome is suggested for Widget (serial 40)', proposal.summary)
        self.assertEqual(
            [(line['line'], line['outcome'], line['reason']) for line in proposal.payload['lines']],
            [(self.smoked.pk, 'repair', 'defective'), (self.wrong.pk, 'replace', 'wrong_item')],
        )
        rows = self.rows(proposal)
        self.assertEqual(
            [(row['label'], row['current'], row['proposed']) for row in rows],
            [
                ('Widget (serial 25)', 'Not decided', 'Repair'),
                ('Widget (serial 33)', 'Not decided', 'Replace'),
            ],
        )
        self.assertEqual(
            rows[0]['note'], 'The item does not work. The notes on the line say "smoke".'
        )
        self.assertFalse(rows[0]['editable'])
        self.assertTrue(rows[0]['optional'])

    def test_approving_sets_the_outcomes_and_a_line_can_be_left_out(self):
        proposal = AIProposal.objects.get(pk=self.sort()['result']['proposal'])
        answer = self.approve(proposal, skip=[f'line-{self.wrong.pk}'])
        self.assertEqual(answer['status'], 'approved')
        self.assertEqual(answer['applied']['decided'], 1)
        self.smoked.refresh_from_db()
        self.wrong.refresh_from_db()
        self.assertEqual((self.smoked.outcome, self.wrong.outcome), (30, 10))
        # What is decided is not asked again.
        again = AIProposal.objects.get(pk=self.sort()['result']['proposal'])
        self.assertEqual([line['line'] for line in again.payload['lines']], [self.wrong.pk])

    def test_an_outcome_cannot_be_typed_in(self):
        proposal = AIProposal.objects.get(pk=self.sort()['result']['proposal'])
        answer = self.approve(
            proposal, expected_code=400, values={f'line-{self.smoked.pk}': 'Refund'}
        )
        self.assertIn('cannot be changed here', str(answer['values']))

    def test_a_line_decided_in_the_meantime_is_not_overwritten(self):
        proposal = AIProposal.objects.get(pk=self.sort()['result']['proposal'])
        ReturnOrderLineItem.objects.filter(pk=self.smoked.pk).update(outcome=50)
        answer = self.approve(proposal, expected_code=400)
        self.assertIn('An outcome was set in the meantime', str(answer['Widget (serial 25)']))
        self.wrong.refresh_from_db()
        self.assertEqual(self.wrong.outcome, 10)
        self.approve(proposal, skip=[f'line-{self.smoked.pk}'])
        self.smoked.refresh_from_db()
        self.wrong.refresh_from_db()
        self.assertEqual((self.smoked.outcome, self.wrong.outcome), (50, 40))

    def test_notes_that_say_nothing_give_no_suggestion(self):
        ReturnOrderLineItem.objects.filter(order=self.returned).update(notes='')
        ReturnOrder.objects.filter(pk=self.returned.pk).update(description='')
        result = self.sort()['result']
        self.assertIsNone(result['proposal'])
        self.assertIn('The notes do not say why the items came back', result['message'])
        self.assertFalse(AIProposal.objects.exists())

    def test_nothing_left_to_decide_makes_no_model_call(self):
        ReturnOrderLineItem.objects.filter(order=self.returned).update(outcome=30)
        calls = AIUsageLog.objects.count()
        result = self.sort()['result']
        self.assertEqual(
            result['message'], 'Every line of this return order already has an outcome.'
        )
        self.assertEqual(AIUsageLog.objects.count(), calls)

    def test_an_answer_for_a_line_that_was_not_asked_about_is_ignored(self):
        answer = {
            'lines': [
                {
                    'key': 'line-999999',
                    'reason': 'defective',
                    'outcome': 'refund',
                    'reasoning': 'x',
                },
                {
                    'key': f'line-{self.wrong.pk}',
                    'reason': 'wrong_item',
                    'outcome': 'replace',
                    'reasoning': 'The notes say "Wrong color".',
                },
            ],
            'summary': 'One line is clear.',
            'confidence': 'medium',
        }
        with answering('return_triage', answer):
            proposal = AIProposal.objects.get(pk=self.sort()['result']['proposal'])
        self.assertEqual([line['line'] for line in proposal.payload['lines']], [self.wrong.pk])

    def test_a_closed_return_order_is_not_sorted(self):
        proposal = AIProposal.objects.get(pk=self.sort()['result']['proposal'])
        ReturnOrder.objects.filter(pk=self.returned.pk).update(status=30)
        keys = [feature['key'] for feature in self.panel('returnorder', self.returned)]
        self.assertEqual(keys, ['order_status_returnorder', 'history_returnorder'])
        self.start('return_triage', self.returned, expected_code=400)
        answer = self.approve(proposal, expected_code=400)
        self.assertIn('This return order is closed', str(answer))

    def test_a_reader_sees_the_suggestion_but_cannot_start_or_approve(self):
        proposal = AIProposal.objects.get(pk=self.sort()['result']['proposal'])
        self.only_roles('return_order.view')
        features = {f['key']: f for f in self.panel('returnorder', self.returned)}
        self.assertFalse(features['return_triage']['can_run'])
        self.start('return_triage', self.returned, expected_code=403)
        self.approve(proposal, expected_code=403)
        self.assertEqual(len(self.rows(proposal)), 2)
