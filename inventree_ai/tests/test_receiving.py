"""Feature 21, inside InvenTree: a packing slip against a placed purchase order."""

from company.models import SupplierPart
from order.models import PurchaseOrder, PurchaseOrderLineItem
from stock.models import StockItem, StockLocation

from inventree_ai.models import AIProposal

from .base import BASE
from .test_orders import OrderTestCase, answering

PLACED = 20
KIND = 'purchase_order.receive'

SLIP = """Acme Parts
Packing slip PS-7781
Date: 2026-06-14
Your order: {reference}

ACM-M3 | Screw M3 | 60 | Lot L-42
ACM-N3 | Hex nut | 40
X-99 | Mystery item | 5
"""


def slip_answer(*lines, **more):
    return {
        'is_delivery': True,
        'supplier_name': 'Acme Parts',
        'order_reference': '',
        'document_number': 'PS-1',
        'document_date': '',
        'lines': [
            {'sku': sku, 'mpn': '', 'description': words, 'quantity': quantity, 'batch': batch}
            for sku, words, quantity, batch in lines
        ],
        'reasoning': 'Read from the table.',
        'confidence': 'high',
        **more,
    }


class ReceiveTests(OrderTestCase):
    """A delivery is booked in from its packing slip."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.dock = StockLocation.objects.create(name='Goods in')
        cls.order = PurchaseOrder.objects.create(
            reference=PurchaseOrder.generate_reference(),
            supplier=cls.acme,
            status=PLACED,
            destination=cls.dock,
        )
        cls.screw_line = PurchaseOrderLineItem.objects.create(
            order=cls.order, part=cls.screw_source, quantity=100
        )
        cls.nut_line = PurchaseOrderLineItem.objects.create(
            order=cls.order, part=cls.nut_source, quantity=50, received=20, destination=cls.shelf
        )
        cls.slip = SLIP.format(reference=cls.order.reference)

    def read_slip(self, text=None, order=None):
        return self.read('receive_items', order or self.order, text=text or self.slip)

    def suggestion(self, order=None):
        return self.pending(KIND, order or self.order).get()

    def test_each_line_is_matched_to_a_line_of_the_order(self):
        result = self.read_slip()
        self.assertEqual(
            result['headline'], 'Document PS-7781 has 3 lines: 2 to receive, 1 left out.'
        )
        self.assertEqual(
            result['figures'],
            [
                ['Document', 'PS-7781'],
                ['From', 'Acme Parts'],
                ['Date', '2026-06-14'],
                ['For order', self.order.reference],
            ],
        )
        found = self.by_title(result)
        screw = found['Screw M3']
        self.assertEqual(screw['level'], 'low')
        self.assertEqual(screw['reason'], 'Found by its order code. It is in the suggestion below.')
        self.assertEqual(screw['link'], {'model': 'part', 'pk': self.screw.pk})
        self.assertEqual(
            self.figures(screw),
            {
                'Order code': 'ACM-M3',
                'Delivered': '60',
                'Received so far': '0 of 100',
                'Batch': 'L-42',
            },
        )
        # More arrived than is still open: a person has to look.
        nut = found['Nut M3']
        self.assertEqual(nut['level'], 'medium')
        self.assertIn('The document says 40, and only 30 are still open', nut['reason'])
        # An item that was not ordered is never booked in.
        stranger = found['Mystery item']
        self.assertEqual(stranger['level'], 'high')
        self.assertIn('Nothing on this order matches', stranger['reason'])
        self.assertIsNone(stranger['link'])

        proposal = self.suggestion()
        self.assertEqual(result['proposals'], [proposal.pk])
        self.assertEqual(
            proposal.payload,
            {
                'lines': [
                    {
                        'line': self.screw_line.pk,
                        'quantity': 60,
                        'batch': 'L-42',
                        'note': 'Slip line: Screw M3',
                    },
                    {
                        'line': self.nut_line.pk,
                        'quantity': 40,
                        'batch': '',
                        'note': 'Slip line: Hex nut',
                    },
                ]
            },
        )
        first, second = self.rows(proposal)
        self.assertEqual(first['label'], 'Screw M3 (ACM-M3)')
        self.assertEqual((first['current'], first['proposed']), ('0 of 100 received', '60'))
        self.assertTrue(first['editable'] and first['optional'])
        self.assertEqual(first['note'], 'Goes to Goods in. Batch L-42. Slip line: Screw M3')
        # The line has a destination of its own, which wins over that of the order.
        self.assertIn('Goes to Shelf A.', second['note'])
        # Reading changes nothing.
        self.assertFalse(StockItem.objects.filter(part=self.screw).exists())

    def test_approving_receives_the_items_into_stock(self):
        self.read_slip()
        done = self.approve(self.suggestion())
        self.assertEqual(done['status'], 'approved')
        self.assertEqual(done['applied']['received'], 2)
        screws = StockItem.objects.get(part=self.screw)
        self.assertEqual(done['applied']['stock_items'][0], screws.pk)
        self.assertEqual(
            (screws.quantity, screws.batch, screws.location, screws.purchase_order),
            (60, 'L-42', self.dock, self.order),
        )
        nuts = StockItem.objects.get(part=self.nut)
        self.assertEqual((nuts.quantity, nuts.location), (40, self.shelf))
        self.screw_line.refresh_from_db()
        self.nut_line.refresh_from_db()
        self.assertEqual((self.screw_line.received, self.nut_line.received), (60, 60))
        # The order is not completed for the person.
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, PLACED)

    def test_a_quantity_can_be_changed_and_a_line_left_out(self):
        self.read_slip()
        self.approve(self.suggestion(), values={'item-0': '55'}, skip=['item-1'])
        self.assertEqual(StockItem.objects.get(part=self.screw).quantity, 55)
        self.assertFalse(StockItem.objects.filter(part=self.nut).exists())
        self.nut_line.refresh_from_db()
        self.assertEqual(self.nut_line.received, 20)
        proposal = AIProposal.objects.get(kind=KIND)
        self.approve(proposal, expected_code=409)

    def test_one_line_can_arrive_in_two_batches(self):
        answer = slip_answer(('ACM-M3', 'Screw M3', 40, 'A1'), ('ACM-M3', 'Screw M3', 60, 'A2'))
        with answering('slip_read', answer):
            result = self.read_slip('ACM-M3 40 A1 / ACM-M3 60 A2')
        self.assertEqual([item['level'] for item in result['findings']], ['low', 'low'])
        self.approve(self.suggestion())
        batches = StockItem.objects.filter(part=self.screw).order_by('batch')
        self.assertEqual(
            [(item.batch, item.quantity) for item in batches], [('A1', 40), ('A2', 60)]
        )
        self.screw_line.refresh_from_db()
        self.assertEqual(self.screw_line.received, 100)

    def test_what_exceeds_the_open_quantity_is_counted_across_the_document(self):
        answer = slip_answer(('ACM-M3', 'Screw M3', 80, ''), ('ACM-M3', 'Screw M3', 30, ''))
        with answering('slip_read', answer):
            first, second = self.read_slip('ACM-M3 80 / ACM-M3 30')['findings']
        self.assertEqual(first['level'], 'low')
        self.assertIn('The document says 30, and only 20 are still open', second['reason'])

    def test_a_line_that_is_received_in_full_is_marked(self):
        PurchaseOrderLineItem.objects.filter(pk=self.nut_line.pk).update(received=50)
        with answering('slip_read', slip_answer(('ACM-N3', 'Hex nut', 5, ''))):
            (nut,) = self.read_slip('ACM-N3 5')['findings']
        self.assertEqual(nut['level'], 'medium')
        self.assertIn('received in full already', nut['reason'])

    def test_a_number_that_is_not_in_the_text_is_marked(self):
        with answering('slip_read', slip_answer(('ACM-M3', 'Screw M3', 75, 'B9'))):
            (screw,) = self.read_slip('ACM-M3   Screw M3   60')['findings']
        self.assertEqual(screw['level'], 'medium')
        self.assertIn('the quantity is not in the text as a number', screw['reason'])
        self.assertIn('"B9" is not in the text', screw['reason'])

    def test_a_line_with_no_destination_is_left_out(self):
        bare = PurchaseOrder.objects.create(
            reference=PurchaseOrder.generate_reference(), supplier=self.acme, status=PLACED
        )
        line = PurchaseOrderLineItem.objects.create(order=bare, part=self.screw_source, quantity=10)
        with answering('slip_read', slip_answer(('ACM-M3', 'Screw M3', 10, ''))):
            result = self.read_slip('ACM-M3 10', order=bare)
        (screw,) = result['findings']
        self.assertEqual(screw['level'], 'high')
        self.assertIn('No destination is set', screw['reason'])
        self.assertEqual(result['proposals'], [])
        # With the default location of the part it can be booked in.
        self.screw.default_location = self.shelf
        self.screw.save()
        with answering('slip_read', slip_answer(('ACM-M3', 'Screw M3', 10, ''))):
            self.read_slip('ACM-M3 10', order=bare)
        self.approve(self.suggestion(bare))
        line.refresh_from_db()
        self.assertEqual(line.received, 10)
        self.assertEqual(StockItem.objects.get(part=self.screw).location, self.shelf)

    def test_a_destination_that_was_removed_stops_the_approval(self):
        self.read_slip()
        PurchaseOrder.objects.filter(pk=self.order.pk).update(destination=None)
        proposal = self.suggestion()
        self.assertIn('No destination is set for this line.', self.rows(proposal)[0]['note'])
        answer = self.approve(proposal, expected_code=400)
        self.assertIn('No destination is set', str(answer))
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, AIProposal.Status.PENDING)
        self.assertFalse(StockItem.objects.filter(part=self.screw).exists())

    def test_an_item_that_is_open_on_two_lines_is_left_out(self):
        PurchaseOrderLineItem.objects.create(order=self.order, part=self.screw_source, quantity=5)
        with answering('slip_read', slip_answer(('ACM-M3', 'Screw M3', 5, ''))):
            result = self.read_slip('ACM-M3 5')
        (screw,) = result['findings']
        self.assertEqual(screw['level'], 'high')
        self.assertIn('Several open lines of the order match by order code', screw['reason'])
        self.assertEqual(result['proposals'], [])

    def test_another_order_or_supplier_is_said_first(self):
        answer = slip_answer(
            ('ACM-M3', 'Screw M3', 10, ''),
            supplier_name='Bolt Brothers',
            order_reference='PO-999999',
        )
        with answering('slip_read', answer):
            result = self.read_slip('ACM-M3 10')
        order, supplier, _line = result['findings']
        self.assertEqual((order['title'], order['level']), ('Another order?', 'high'))
        self.assertIn(
            f'names order "PO-999999", and this is {self.order.reference}', order['reason']
        )
        self.assertEqual(supplier['title'], 'Another supplier?')
        self.assertIn('"Bolt Brothers"', supplier['reason'])

    def test_open_lines_the_document_does_not_name_are_counted(self):
        with answering('slip_read', slip_answer(('ACM-M3', 'Screw M3', 10, ''))):
            result = self.read_slip('ACM-M3 10')
        self.assertIn(['Open lines not on it', '1'], result['figures'])

    def test_text_that_is_not_a_slip_changes_nothing(self):
        self.read_slip()
        result = self.read_slip('Hello, when can we expect the delivery?')
        self.assertEqual(
            result['headline'], 'This does not look like a packing slip or an invoice.'
        )
        self.assertEqual(result['findings'], [])
        # The suggestion of the earlier reading is no longer offered.
        self.assertFalse(self.pending(KIND, self.order).exists())

    def test_a_new_reading_replaces_the_open_suggestion(self):
        self.read_slip()
        first = self.suggestion()
        self.read_slip()
        second = self.suggestion()
        self.assertNotEqual(first.pk, second.pk)
        first.refresh_from_db()
        self.assertEqual(first.status, AIProposal.Status.SUPERSEDED)

    def test_an_order_that_is_no_longer_placed_cannot_be_received(self):
        self.read_slip()
        proposal = self.suggestion()
        PurchaseOrder.objects.filter(pk=self.order.pk).update(status=30)
        answer = self.approve(proposal, expected_code=400)
        self.assertIn('only be received while the order is placed', str(answer))
        self.assertFalse(StockItem.objects.filter(part=self.screw).exists())
        # The feature is not offered on such an order, and cannot be started on it.
        self.assertNotIn(
            'receive_items', [item['key'] for item in self.panel('purchaseorder', self.order)]
        )
        self.start('receive_items', self.order, expected_code=400, text=self.slip)

    def test_a_line_that_left_the_order_stops_the_approval(self):
        other = SupplierPart.objects.create(part=self.washer, supplier=self.acme, SKU='ACM-W3')
        extra = PurchaseOrderLineItem.objects.create(order=self.order, part=other, quantity=5)
        with answering('slip_read', slip_answer(('ACM-W3', 'Washer M3', 5, ''))):
            self.read_slip('ACM-W3 5')
        extra.delete()
        proposal = self.suggestion()
        self.assertEqual(self.rows(proposal)[0]['label'], '(this line is no longer on the order)')
        self.approve(proposal, expected_code=400)

    def test_it_needs_the_right_to_add_purchase_orders(self):
        self.read_slip()
        proposal = self.suggestion()
        self.without('purchase_order.add')
        (feature,) = [
            item
            for item in self.panel('purchaseorder', self.order)
            if item['key'] == 'receive_items'
        ]
        self.assertFalse(feature['can_run'])
        self.assertEqual(feature['input'], 'text')
        self.start('receive_items', self.order, expected_code=403, text=self.slip)
        self.approve(proposal, expected_code=403)
        self.post(f'{BASE}proposals/{proposal.pk}/reject/', {}, expected_code=403)
        self.assertFalse(StockItem.objects.filter(part=self.screw).exists())

    def test_the_switch_takes_it_off_the_panel(self):
        self.plugin.set_setting('FEATURE_RECEIVE', False)
        self.assertNotIn(
            'receive_items', [item['key'] for item in self.panel('purchaseorder', self.order)]
        )
        self.start('receive_items', self.order, expected_code=404, text=self.slip)
