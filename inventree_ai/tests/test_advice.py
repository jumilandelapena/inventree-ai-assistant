"""The advice features (12 to 16), inside InvenTree."""

from datetime import date, datetime, time, timedelta
from unittest import mock

from audit.models import AuditLogEntry
from build.models import Build, BuildItem, BuildLine
from company.models import Company, SupplierPart
from django.test import RequestFactory
from InvenTree.cache import delete_session_cache
from InvenTree.unit_test import InvenTreeAPITestCase
from order.models import (
    PurchaseOrder,
    PurchaseOrderLineItem,
    SalesOrder,
    SalesOrderLineItem,
)
from part.models import BomItem, Part, PartCategory
from plugin import registry
from stock.models import StockItem, StockLocation

from inventree_ai import advice, forecast, queries
from inventree_ai.llm import mock_advice
from inventree_ai.models import AIProposal, AIUsageLog

from .base import BASE, activate_plugin

# The day every test runs on.
ON = date(2026, 6, 15)

EVERYTHING = [
    'part.view',
    'part.change',
    'part_category.view',
    'stock.view',
    'stock.change',
    'stock_location.view',
    'purchase_order.view',
    'purchase_order.add',
    'sales_order.view',
    'build.view',
]


def book(item, days_ago, action, amount, user):
    """Remove stock or count it, dated back from the day of the tests."""
    last = AuditLogEntry.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    if action == 'take':
        item.take_stock(amount, user, notes='test')
    else:
        item.stocktake(amount, user, notes='test')
    stamp = datetime.combine(ON - timedelta(days=days_ago), time(12))
    AuditLogEntry.objects.filter(pk__gt=last).update(timestamp=stamp)


class AdviceTestCase(InvenTreeAPITestCase):
    """A small workshop: bought parts with a history, one assembly, one build order."""

    roles = EVERYTHING
    # In a test the job runs inside the request that starts it. In real use
    # the worker runs it, so the time limit on a request does not apply.
    MAX_QUERY_TIME = 30

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        hardware = PartCategory.objects.create(name='Hardware', description='x')
        cls.shelf_a = StockLocation.objects.create(name='Shelf A')
        cls.shelf_b = StockLocation.objects.create(name='Shelf B')
        StockLocation.objects.create(name='Building', structural=True)

        def part(name, **more):
            values = {'purchaseable': True, 'component': True, 'category': hardware, **more}
            return Part.objects.create(name=name, description=f'{name} part', **values)

        def stock(item, quantity, location, **more):
            return StockItem.objects.create(part=item, quantity=quantity, location=location, **more)

        cls.acme = Company.objects.create(name='Acme Parts', is_supplier=True)
        cls.bolt_bros = Company.objects.create(name='Bolt Bros', is_supplier=True)
        zeta = Company.objects.create(name='Zeta Labs', is_customer=True, is_supplier=False)

        # Used one a day, ten left: runs out before Acme can deliver.
        cls.screw = part('Screw M3')
        cls.screw_item = stock(cls.screw, 100, cls.shelf_a)
        cls.screw_source = SupplierPart.objects.create(
            part=cls.screw, supplier=cls.acme, SKU='ACM-M3', pack_quantity='25'
        )
        # Below its minimum, nothing used.
        cls.nut = part('Nut M3', minimum_stock=100)
        stock(cls.nut, 50, cls.shelf_a)
        cls.nut_source = SupplierPart.objects.create(
            part=cls.nut, supplier=cls.bolt_bros, SKU='BLT-N3'
        )
        # Plenty.
        cls.washer = part('Washer M3')
        cls.washer_item = stock(cls.washer, 500, cls.shelf_b)
        # A sales order needs more than there is, and nobody sells it to us.
        cls.glue = part('Glue', salable=True)
        stock(cls.glue, 5, cls.shelf_b)
        # Below its minimum, but an order is on its way.
        cls.bolt = part('Bolt M4', minimum_stock=20)
        stock(cls.bolt, 5, cls.shelf_b)
        cls.bolt_source = SupplierPart.objects.create(
            part=cls.bolt, supplier=cls.acme, SKU='ACM-B4'
        )
        # Used up, and the stock item went with it.
        cls.tape = part('Tape')
        cls.tape_item = stock(cls.tape, 30, cls.shelf_b, delete_on_deplete=True)
        # Never looked at: not bought, a template, not active.
        part('Made here', purchaseable=False, minimum_stock=10)
        part('Family', is_template=True, minimum_stock=10)
        part('Retired', active=False, minimum_stock=10)

        for days_ago in (85, 75, 65, 55, 45, 35, 25, 15, 5):
            book(cls.screw_item, days_ago, 'take', 10, cls.user)
        book(cls.tape_item, 20, 'take', 30, cls.user)
        book(cls.washer_item, 12, 'count', 400, cls.user)
        book(cls.washer_item, 11, 'count', 430, cls.user)

        def purchase(supplier, status, issued=None, completed=None):
            order = PurchaseOrder.objects.create(
                reference=PurchaseOrder.generate_reference(), supplier=supplier, status=status
            )
            PurchaseOrder.objects.filter(pk=order.pk).update(
                issue_date=issued, complete_date=completed
            )
            return order

        # Acme took 10 and 12 days.
        purchase(cls.acme, 30, ON - timedelta(days=60), ON - timedelta(days=50))
        purchase(cls.acme, 30, ON - timedelta(days=40), ON - timedelta(days=28))
        cls.open_order = purchase(cls.acme, 20, ON - timedelta(days=3))
        PurchaseOrderLineItem.objects.create(
            order=cls.open_order,
            part=cls.bolt_source,
            quantity=40,
            target_date=ON + timedelta(days=4),
        )

        sale = SalesOrder.objects.create(
            reference=SalesOrder.generate_reference(), customer=zeta, status=15
        )
        SalesOrderLineItem.objects.create(order=sale, part=cls.glue, quantity=20)

        # An assembly whose parts are made in-house, so they are never "to order".
        cls.gadget = part('Gadget', assembly=True, purchaseable=False, component=False)
        cls.leg = part('Leg', assembly=True, purchaseable=False)
        cls.top = part('Top', assembly=True, purchaseable=False)
        cls.clip = part('Clip')
        cls.leg_item = stock(cls.leg, 30, cls.shelf_a)
        BomItem.objects.create(part=cls.gadget, sub_part=cls.leg, quantity=4, reference='L1-L4')
        BomItem.objects.create(part=cls.gadget, sub_part=cls.top, quantity=1)
        BomItem.objects.create(
            part=cls.gadget, sub_part=cls.clip, quantity=2, reference='C1, C2, C3'
        )
        cls.build = Build.objects.create(
            reference=Build.generate_reference(),
            part=cls.gadget,
            quantity=10,
            title='Ten gadgets',
            status=20,
            target_date=ON - timedelta(days=5),
        )
        cls.build.create_build_line_items()
        leg_line = BuildLine.objects.get(build=cls.build, bom_item__sub_part=cls.leg)
        BuildItem.objects.create(build_line=leg_line, stock_item=cls.leg_item, quantity=20)
        Build.objects.create(
            reference=Build.generate_reference(),
            part=cls.gadget,
            quantity=3,
            title='Finished gadgets',
            status=40,
        )
        # The clip was retired after it went on the bill of materials.
        Part.objects.filter(pk=cls.clip.pk).update(active=False)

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

    def start(self, feature, model_id=None, expected_code=201):
        data = {'feature': feature}
        if model_id:
            data['model_id'] = model_id
        return self.post(f'{BASE}jobs/', data, expected_code=expected_code, format='json').data

    def advice(self, feature, model_id=None):
        """Run a feature and return its result."""
        job = self.start(feature, model_id)
        self.assertEqual(job['status'], 'done', job)
        return job['result']

    @staticmethod
    def by_title(result):
        return {item['title']: item for item in result['findings']}

    @staticmethod
    def figures(item):
        return dict(item['figures'])

    def request(self):
        request = RequestFactory().get('/')
        request.user = self.user
        return request


class HistoryTests(AdviceTestCase):
    """Reading InvenTree's audit log."""

    def history(self, days=180):
        return advice.history(ON - timedelta(days=days))

    def test_removals_are_read_with_their_part_and_day(self):
        moves = [move for move in self.history().moves if move.part_id == self.screw.pk]
        self.assertEqual(len(moves), 9)
        self.assertEqual({move.amount for move in moves}, {10})
        self.assertTrue(all(move.manual for move in moves))
        self.assertEqual(min(move.day for move in moves), ON - timedelta(days=85))
        self.assertEqual(self.history().used_by_part()[self.screw.pk], 90)

    def test_older_history_is_left_out(self):
        self.assertEqual(self.history(days=30).used_by_part()[self.screw.pk], 30)

    def test_an_item_that_was_used_up_and_deleted_still_counts(self):
        self.assertFalse(StockItem.objects.filter(pk=self.tape_item.pk).exists())
        self.assertEqual(self.history().used_by_part()[self.tape.pk], 30)

    def test_a_count_keeps_what_was_on_record(self):
        counts = sorted(self.history().counts, key=lambda count: count.day)
        self.assertEqual([(c.before, c.after) for c in counts], [(500, 400), (400, 430)])
        self.assertEqual(counts[0].name, 'Washer M3')
        self.assertEqual(counts[0].location, 'Shelf B')

    def test_the_copied_twin_of_a_row_is_skipped(self):
        # A dataset upgraded from an older InvenTree holds some actions twice.
        row = AuditLogEntry.objects.filter(event_type=advice.REMOVED, object_pk=self.screw_item.pk)
        original = row.order_by('timestamp').first()
        stamp = original.timestamp + timedelta(milliseconds=40)
        original.pk = None
        original.changes = {}
        original.additional_data = {'deltas': {'removed': 10.0}, 'tracking_id': 7}
        original.save()
        AuditLogEntry.objects.filter(pk=original.pk).update(timestamp=stamp)
        self.assertEqual(self.history().used_by_part()[self.screw.pk], 90)
        # An old row with no new twin counts.
        AuditLogEntry.objects.filter(pk=original.pk).update(timestamp=stamp - timedelta(days=2))
        self.assertEqual(self.history().used_by_part()[self.screw.pk], 100)


class DataTests(AdviceTestCase):
    """The sums the advice is worked out from."""

    def test_stock_orders_and_demand(self):
        self.assertEqual(advice.stock_by_part()[self.screw.pk], 10)
        self.assertNotIn(self.tape.pk, advice.stock_by_part())
        incoming = advice.on_order()
        self.assertEqual(incoming[self.bolt.pk].quantity, 40)
        self.assertEqual(incoming[self.bolt.pk].due, ON + timedelta(days=4))
        self.assertEqual(advice.sales_demand(), {self.glue.pk: 20})
        self.assertEqual(
            dict(advice.build_demand()), {self.leg.pk: 40, self.top.pk: 10, self.clip.pk: 20}
        )
        self.assertEqual(dict(advice.allocated_by_part()), {self.leg.pk: 20})

    def test_lead_time_is_learned_per_supplier(self):
        self.assertEqual(advice.lead_times(), {self.acme.pk: 11})

    def test_where_a_part_is_bought(self):
        chosen = advice.supplier_choice([self.screw.pk, self.nut.pk, self.glue.pk])
        self.assertEqual(set(chosen), {self.screw.pk, self.nut.pk})
        self.assertEqual(chosen[self.screw.pk]['supplier'], 'Acme Parts')
        self.assertEqual(chosen[self.screw.pk]['pack'], 25)
        self.assertEqual(chosen[self.screw.pk]['supplier_part'], self.screw_source.pk)

    def test_policy_comes_from_the_settings(self):
        self.assertEqual(advice.policy(), forecast.Policy(90, 14, 7, 30))
        self.plugin.set_setting('ADVICE_WINDOW_DAYS', 30)
        self.plugin.set_setting('ADVICE_COVER_DAYS', 60)
        self.assertEqual(advice.policy(), forecast.Policy(30, 14, 7, 60))


class ReorderTests(AdviceTestCase):
    """Feature 12: what to order."""

    def test_parts_that_need_ordering_most_urgent_first(self):
        result = self.advice('reorder_advice')
        self.assertEqual(
            [(item['title'], item['level']) for item in result['findings']],
            [('Glue', 'high'), ('Tape', 'high'), ('Screw M3', 'high'), ('Nut M3', 'medium')],
        )
        self.assertEqual(result['headline'], '4 of 6 parts need ordering, 3 of them now.')
        self.assertEqual((result['found'], result['checked']), (4, 6))
        self.assertEqual(result['left_out'], [])
        self.assertEqual(result['dropped'], 0)
        self.assertTrue(result['summary'])

    def test_the_numbers_of_a_part(self):
        screw = self.by_title(self.advice('reorder_advice'))['Screw M3']
        self.assertEqual(
            self.figures(screw),
            {
                'In stock': '10',
                'Use a day': '1',
                'Lasts': '10 days',
                'Delivery': '11 days',
                'Order': '50 (2 packs of 25)',
            },
        )
        self.assertEqual(screw['tag'], 'Acme Parts')
        self.assertEqual(screw['link'], {'model': 'part', 'pk': self.screw.pk})
        self.assertEqual(
            screw['reason'],
            'At 1 a day the free stock of 10 lasts 10 days. A delivery takes about 11 days.',
        )
        self.assertIn('runs out before a new delivery', screw['note'])

    def test_the_other_reasons(self):
        found = self.by_title(self.advice('reorder_advice'))
        self.assertEqual(found['Glue']['reason'], 'Open orders need 20. There is 5 in stock.')
        self.assertEqual(found['Glue']['tag'], 'No supplier')
        self.assertIn('No supplier is set', found['Glue']['note'])
        self.assertEqual(found['Tape']['reason'], 'Out of stock. Nothing is on order.')
        self.assertEqual(found['Nut M3']['reason'], '50 in stock. The minimum is 100.')
        self.assertEqual(self.figures(found['Nut M3'])['Delivery'], '14 days (default)')
        self.assertEqual(self.figures(found['Nut M3'])['Order'], '50')

    def test_one_suggested_order_per_supplier(self):
        result = self.advice('reorder_advice')
        made = AIProposal.objects.filter(pk__in=result['proposals']).order_by('title')
        self.assertEqual(
            [(p.kind, p.model_type, p.model_id, p.title) for p in made],
            [
                ('purchase_order.create', 'company', self.acme.pk, 'Purchase order for Acme Parts'),
                (
                    'purchase_order.create',
                    'company',
                    self.bolt_bros.pk,
                    'Purchase order for Bolt Bros',
                ),
            ],
        )
        lines = made[0].payload['lines']
        self.assertEqual(
            [(line['supplier_part'], line['quantity']) for line in lines],
            [(self.screw_source.pk, 2)],
        )
        self.assertTrue(result['can_order'])
        self.assertTrue(made[0].summary.startswith('One part on the list is bought from'))

    def test_a_new_run_replaces_the_open_suggestions(self):
        first = self.advice('reorder_advice')['proposals']
        second = self.advice('reorder_advice')['proposals']
        statuses = set(AIProposal.objects.filter(pk__in=first).values_list('status', flat=True))
        self.assertEqual(statuses, {'superseded'})
        pending = AIProposal.objects.filter(status='pending', kind='purchase_order.create')
        self.assertEqual(set(pending.values_list('pk', flat=True)), set(second))

    def test_approving_creates_a_draft_purchase_order(self):
        result = self.advice('reorder_advice')
        proposal = AIProposal.objects.get(pk__in=result['proposals'], model_id=self.acme.pk)
        before = PurchaseOrder.objects.count()
        response = self.post(
            f'{BASE}proposals/{proposal.pk}/approve/', {}, expected_code=200, format='json'
        )
        self.assertEqual(response.data['status'], 'approved')
        self.assertEqual(PurchaseOrder.objects.count(), before + 1)
        order = PurchaseOrder.objects.get(pk=response.data['applied']['purchase_order'])
        self.assertEqual(order.supplier, self.acme)
        self.assertEqual(order.status, 10)
        self.assertEqual(order.created_by, self.user)
        self.assertEqual(response.data['applied']['reference'], order.reference)
        line = order.lines.get()
        self.assertEqual((line.part, line.quantity), (self.screw_source, 2))
        # What is now on order counts: the screw is off the list.
        again = self.by_title(self.advice('reorder_advice'))
        self.assertNotIn('Screw M3', again)

    def test_quantities_can_be_edited_and_lines_left_out(self):
        self.bolt_source.delete()
        SupplierPart.objects.create(part=self.nut, supplier=self.acme, SKU='ACM-N3')
        self.nut_source.delete()
        result = self.advice('reorder_advice')
        proposal = AIProposal.objects.get(pk__in=result['proposals'], model_id=self.acme.pk)
        rows = {row['label']: row for row in self.rows(proposal)}
        self.assertEqual(set(rows), {'Screw M3 (ACM-M3), packs of 25', 'Nut M3 (ACM-N3)'})
        screw = rows['Screw M3 (ACM-M3), packs of 25']
        self.assertEqual(
            (screw['proposed'], screw['editable'], screw['optional']), ('2', True, True)
        )
        nut = rows['Nut M3 (ACM-N3)']
        url = f'{BASE}proposals/{proposal.pk}/approve/'
        bad = self.post(url, {'values': {screw['key']: 'many'}}, expected_code=400, format='json')
        self.assertIn('number above zero', str(bad.data))
        data = {'values': {screw['key']: '4'}, 'skip': [nut['key']]}
        response = self.post(url, data, expected_code=200, format='json')
        order = PurchaseOrder.objects.get(pk=response.data['applied']['purchase_order'])
        self.assertEqual(
            [(line.part.SKU, line.quantity) for line in order.lines.all()], [('ACM-M3', 4)]
        )

    def rows(self, proposal):
        url = f'{BASE}proposals/?model_type=company&model_id={proposal.model_id}&status=pending'
        found = self.get(url, expected_code=200).data
        return next(item['rows'] for item in found if item['pk'] == proposal.pk)

    def test_a_supplier_part_that_was_removed_stops_the_order(self):
        result = self.advice('reorder_advice')
        proposal = AIProposal.objects.get(pk__in=result['proposals'], model_id=self.acme.pk)
        SupplierPart.objects.filter(pk=self.screw_source.pk).update(active=False)
        before = PurchaseOrder.objects.count()
        url = f'{BASE}proposals/{proposal.pk}/approve/'
        response = self.post(url, {}, expected_code=400, format='json')
        self.assertIn('can no longer be ordered', str(response.data))
        self.assertEqual(PurchaseOrder.objects.count(), before)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, 'pending')

    def test_without_the_right_to_add_orders_nothing_is_suggested(self):
        self.without('purchase_order.add')
        result = self.advice('reorder_advice')
        self.assertEqual(len(result['findings']), 4)
        self.assertEqual(result['proposals'], [])
        self.assertFalse(result['can_order'])

    def test_someone_else_cannot_approve_the_order(self):
        result = self.advice('reorder_advice')
        proposal = AIProposal.objects.get(pk__in=result['proposals'], model_id=self.acme.pk)
        self.without('purchase_order.add')
        url = f'{BASE}proposals/{proposal.pk}/approve/'
        self.post(url, {}, expected_code=403, format='json')
        self.assertEqual(PurchaseOrder.objects.filter(status=10).count(), 0)

    def test_viewing_the_supplier_is_not_enough_to_see_the_order(self):
        made = self.advice('reorder_advice')['proposals']
        url = f'{BASE}proposals/?model_type=company&status=pending'
        listed = {item['pk'] for item in self.get(url, expected_code=200).data}
        self.assertEqual(listed, set(made))
        # The sales role brings the right to view companies along.
        self.only_roles('sales_order.view')
        self.assertEqual(self.get(url, expected_code=200).data, [])

    def test_what_a_person_may_not_view_is_left_out_and_said(self):
        self.without('purchase_order.view', 'purchase_order.add', 'sales_order.view')
        result = self.advice('reorder_advice')
        found = self.by_title(result)
        # No sales order is counted, so the glue is fine. Nothing counts as on
        # order, so the bolt is below its minimum.
        self.assertNotIn('Glue', found)
        self.assertIn('Bolt M4', found)
        self.assertEqual(found['Screw M3']['tag'], 'No supplier')
        self.assertEqual(self.figures(found['Screw M3'])['Delivery'], '14 days (default)')
        self.assertEqual(len(result['left_out']), 2)
        self.assertTrue(result['left_out'][0].startswith('Sales orders'))
        self.assertTrue(result['left_out'][1].startswith('Purchase orders'))

    def test_it_needs_the_right_to_view_stock(self):
        # The build role would bring the right to view stock along.
        self.only_roles('part.view', 'purchase_order.view')
        self.start('reorder_advice', expected_code=403)

    def test_nothing_to_order_makes_no_model_call(self):
        Part.objects.filter(pk__in=[self.screw.pk, self.nut.pk, self.glue.pk, self.tape.pk]).update(
            active=False
        )
        calls = AIUsageLog.objects.count()
        result = self.advice('reorder_advice')
        self.assertEqual(result['headline'], 'None of the 2 parts that are bought needs ordering.')
        self.assertEqual(result['findings'], [])
        self.assertEqual(result['summary'], '')
        self.assertEqual(AIUsageLog.objects.count(), calls)

    def test_a_sentence_with_a_number_from_nowhere_is_dropped(self):
        key = f'part-{self.screw.pk}'
        answer = {
            'summary': 'Roughly 75 percent of the listed parts are urgent.',
            'notes': [
                {'key': key, 'note': 'Order 50 now, it lasts 10 days.'},
                {'key': f'part-{self.nut.pk}', 'note': 'Order about 3 weeks of stock.'},
                {'key': 'part-999999', 'note': 'This part is not on the list.'},
            ],
        }
        with mock.patch.object(mock_advice, 'reorder_notes', return_value=answer):
            result = self.advice('reorder_advice')
        found = self.by_title(result)
        self.assertEqual(found['Screw M3']['note'], 'Order 50 now, it lasts 10 days.')
        self.assertEqual(found['Nut M3']['note'], '')
        self.assertEqual(found['Nut M3']['reason'], '50 in stock. The minimum is 100.')
        self.assertEqual(result['summary'], '')
        self.assertEqual(result['dropped'], 2)


class BuildRiskTests(AdviceTestCase):
    """Feature 13: build orders at risk."""

    def test_the_open_build_is_held_up(self):
        result = self.advice('build_risk_all')
        self.assertEqual(
            result['headline'],
            '1 of 1 open build orders are held up, 1 by parts that are neither in stock '
            'nor on order.',
        )
        risk = result['findings'][0]
        self.assertEqual(risk['title'], f'{self.build.reference} · Gadget')
        self.assertEqual(risk['level'], 'high')
        self.assertEqual(risk['link'], {'model': 'build', 'pk': self.build.pk})
        self.assertEqual(
            self.figures(risk),
            {'Target': '2026-06-10 (5 days ago)', 'Lines': '3', 'Short': '3'},
        )
        self.assertEqual(
            {item['label']: item['text'] for item in risk['items']},
            {
                'Clip': 'short by 20: 20 missing, 0 free',
                'Leg': 'short by 10: 20 missing, 10 free',
                'Top': 'short by 10: 10 missing, 0 free',
            },
        )
        self.assertIn('The target date passed 5 days ago.', risk['reason'])
        self.assertIn('Buy or free up the missing parts', risk['note'])

    def test_what_is_on_order_turns_short_into_waiting(self):
        source = SupplierPart.objects.create(part=self.top, supplier=self.acme, SKU='ACM-TOP')
        PurchaseOrderLineItem.objects.create(order=self.open_order, part=source, quantity=10)
        risk = self.advice('build_risk_all')['findings'][0]
        texts = {item['label']: item['text'] for item in risk['items']}
        self.assertEqual(texts['Top'], '10 on order, no date')
        self.assertEqual(self.figures(risk)['Waiting'], '1')
        # Without the right to view purchase orders it is short again, and said.
        self.without('purchase_order.view', 'purchase_order.add')
        result = self.advice('build_risk_all')
        texts = {item['label']: item['text'] for item in result['findings'][0]['items']}
        self.assertEqual(texts['Top'], 'short by 10: 10 missing, 0 free')
        self.assertEqual(len(result['left_out']), 1)

    def test_one_build_on_its_panel(self):
        result = self.advice('build_risk', self.build.pk)
        self.assertIn('3 of 3 lines cannot be covered', result['headline'])
        self.assertEqual(result['level'], 'high')
        self.assertEqual(
            [(item['title'], item['level'], item['reason']) for item in result['findings']],
            [
                ('Clip', 'high', 'Short by 20: 20 missing, 0 free.'),
                ('Leg', 'high', 'Short by 10: 20 missing, 10 free.'),
                ('Top', 'high', 'Short by 10: 10 missing, 0 free.'),
            ],
        )
        self.assertIn('Buy or free up the missing parts', result['summary'])

    def test_many_lines_that_only_wait_to_be_set_aside_are_told_as_one(self):
        rack = Part.objects.create(name='Rack', description='Rack', assembly=True)
        for index in range(10):
            piece = Part.objects.create(name=f'Piece {index}', description='x', component=True)
            StockItem.objects.create(part=piece, quantity=5, location=self.shelf_a)
            BomItem.objects.create(part=rack, sub_part=piece, quantity=1)
        build = Build.objects.create(
            reference=Build.generate_reference(), part=rack, quantity=2, title='Racks', status=20
        )
        build.create_build_line_items()
        result = self.advice('build_risk', build.pk)
        self.assertEqual(result['level'], 'low')
        self.assertEqual(len(result['findings']), 1)
        only = result['findings'][0]
        self.assertEqual((only['title'], only['level']), ('In stock but not set aside', 'low'))
        self.assertIsNone(only['link'])
        self.assertEqual(
            only['reason'],
            '10 lines have their stock, but it is not set aside for this build order: '
            'Piece 0, Piece 1, Piece 2, Piece 3, Piece 4, Piece 5, Piece 6, Piece 7 and 2 more.',
        )

    def test_a_build_that_is_ready_and_one_that_is_closed(self):
        for item, quantity in ((self.leg, 20), (self.top, 10), (self.clip, 20)):
            line = BuildLine.objects.get(build=self.build, bom_item__sub_part=item)
            stocked = StockItem.objects.create(part=item, quantity=quantity, location=self.shelf_a)
            BuildItem.objects.create(build_line=line, stock_item=stocked, quantity=quantity)
        Build.objects.filter(pk=self.build.pk).update(target_date=None)
        calls = AIUsageLog.objects.count()
        ready = self.advice('build_risk', self.build.pk)
        self.assertEqual(
            ready['headline'], 'Nothing holds this build order up: all 3 lines are set aside.'
        )
        self.assertEqual(ready['findings'], [])
        self.assertEqual(
            self.advice('build_risk_all')['headline'],
            'None of the 1 open build orders is held up.',
        )
        self.assertEqual(AIUsageLog.objects.count(), calls)
        closed = Build.objects.get(status=40)
        self.assertIn('not open', self.advice('build_risk', closed.pk)['headline'])

    def test_the_panel_is_on_the_build_page(self):
        context = {'target_model': 'build', 'target_id': self.build.pk}
        panels = self.plugin.get_ui_panels(self.request(), context)
        features = panels[0]['context']['features']
        self.assertEqual(
            [(f['key'], f['view'], f['can_run']) for f in features],
            [
                ('build_risk', 'advice', True),
                ('build_checklist', 'advice', True),
                ('history_build', 'advice', True),
            ],
        )
        self.plugin.set_setting('FEATURE_BUILD_RISK', False)
        left = self.plugin.get_ui_panels(self.request(), context)[0]['context']['features']
        self.assertEqual([f['key'] for f in left], ['build_checklist', 'history_build'])
        self.start('build_risk', self.build.pk, expected_code=404)
        for key in ('FEATURE_BUILD_CHECKLIST', 'FEATURE_HISTORY'):
            self.plugin.set_setting(key, False)
        self.assertEqual(self.plugin.get_ui_panels(self.request(), context), [])
        self.start('build_risk_all', expected_code=404)


class AnomalyTests(AdviceTestCase):
    """Feature 14: stock that does not add up."""

    def test_a_count_that_was_off_is_found(self):
        result = self.advice('stock_anomalies')
        self.assertEqual(result['headline'], '1 finding in the last 180 days of stock history.')
        gap = result['findings'][0]
        self.assertEqual((gap['title'], gap['level']), ('Washer M3', 'medium'))
        self.assertEqual(
            gap['reason'],
            'A count in Shelf B found 400 where 500 was on record: 100 fewer (20%).',
        )
        self.assertEqual(
            self.figures(gap),
            {'On record': '500', 'Counted': '400', 'Difference': '-100', 'Date': '2026-06-03'},
        )
        self.assertIn('Count it again', gap['note'])
        self.assertEqual(result['checked'], 12)

    def test_counts_that_keep_coming_up_short(self):
        item = StockItem.objects.create(part=self.nut, quantity=200, location=self.shelf_a)
        for days_ago, counted in ((100, 197), (50, 195), (8, 190)):
            book(item, days_ago, 'count', counted, self.user)
        found = self.by_title(self.advice('stock_anomalies'))
        self.assertEqual(found['Nut M3']['level'], 'high')
        self.assertEqual(
            found['Nut M3']['reason'], 'Counted short 3 times in 180 days, 10 missing in total.'
        )

    def test_nothing_unusual(self):
        AuditLogEntry.objects.filter(event_type=advice.COUNTED).delete()
        calls = AIUsageLog.objects.count()
        result = self.advice('stock_anomalies')
        self.assertEqual(
            result['headline'], 'Nothing unusual in the last 180 days of stock history.'
        )
        self.assertEqual(result['findings'], [])
        self.assertEqual(AIUsageLog.objects.count(), calls)

    def test_it_needs_the_right_to_view_stock(self):
        self.only_roles('part.view', 'purchase_order.view')
        self.start('stock_anomalies', expected_code=403)


class BomCheckTests(AdviceTestCase):
    """Feature 15: the BOM check."""

    def test_findings_on_the_gadget(self):
        result = self.advice('bom_check', self.gadget.pk)
        self.assertEqual(
            [(item['title'], item['level'], item['reason']) for item in result['findings']],
            [
                ('Clip', 'high', 'This component is marked inactive.'),
                ('Clip', 'medium', 'The reference names 3 places, but the quantity is 2.'),
                ('Bill of materials', 'low', '3 of 3 lines have not been validated.'),
            ],
        )
        self.assertEqual(result['headline'], '3 findings on 3 lines, 1 of them would stop a build.')
        self.assertEqual(result['findings'][0]['link'], {'model': 'part', 'pk': self.clip.pk})
        self.assertIsNone(result['findings'][2]['link'])
        self.assertIn('Replace it with an active part', result['findings'][0]['note'])

    def test_lines_as_the_rules_get_them(self):
        lines = {line.name: line for line in advice.bom_lines(self.gadget)}
        self.assertEqual(set(lines), {'Leg', 'Top', 'Clip'})
        self.assertEqual((lines['Leg'].quantity, lines['Leg'].reference), (4, 'L1-L4'))
        self.assertTrue(lines['Leg'].assembly)
        self.assertFalse(lines['Clip'].active)

    def test_only_an_assembly_gets_the_check(self):
        self.start('bom_check', self.screw.pk, expected_code=400)
        context = {'target_model': 'part', 'target_id': self.screw.pk}
        keys = [
            feature['key']
            for feature in self.plugin.get_ui_panels(self.request(), context)[0]['context'][
                'features'
            ]
        ]
        self.assertNotIn('bom_check', keys)
        self.assertIn('stock_location', keys)
        context['target_id'] = self.gadget.pk
        gadget = self.plugin.get_ui_panels(self.request(), context)[0]['context']['features']
        self.assertIn(('bom_check', 'advice'), [(f['key'], f['view']) for f in gadget])

    def test_a_reader_may_check(self):
        self.only_roles('part.view')
        result = self.advice('bom_check', self.gadget.pk)
        self.assertEqual(len(result['findings']), 3)


class LocationTests(AdviceTestCase):
    """Feature 16: the storage location."""

    def test_candidates_say_what_each_place_holds(self):
        places = {place['path']: place for place in advice.location_candidates(self.nut)}
        self.assertEqual(set(places), {'Shelf A', 'Shelf B'})
        self.assertEqual(places['Shelf A']['holds_this_part'], 50)
        self.assertEqual(places['Shelf A']['same_category_parts'], 2)
        self.assertNotIn('holds_this_part', places['Shelf B'])
        self.assertEqual(places['Shelf B']['same_category_parts'], 3)

    def test_the_place_that_holds_the_part_is_suggested(self):
        job = self.start('stock_location', self.nut.pk)
        self.assertEqual(job['status'], 'done', job)
        proposal = AIProposal.objects.get(pk=job['result']['proposal'])
        self.assertEqual(proposal.kind, 'part.update')
        self.assertEqual(proposal.payload, {'default_location': self.shelf_a.pk})
        row = job['proposals'][0]['rows'][0]
        self.assertEqual(
            (row['label'], row['current'], row['proposed']),
            ('Default location', '(none)', 'Shelf A'),
        )
        url = f'{BASE}proposals/{proposal.pk}/approve/'
        self.post(url, {}, expected_code=200, format='json')
        self.nut.refresh_from_db()
        self.assertEqual(self.nut.default_location, self.shelf_a)
        # Asked again, there is nothing left to change.
        again = self.advice('stock_location', self.nut.pk)
        self.assertIsNone(again['proposal'])
        self.assertIn('already fits best', again['message'])

    def test_a_reader_cannot_ask(self):
        self.only_roles('part.view', 'stock.view')
        self.start('stock_location', self.nut.pk, expected_code=403)


class AdvisorPageTests(AdviceTestCase):
    """The AI Advisor page shows for those who may use one of its features."""

    def paths(self):
        return [route['options']['path'] for route in self.plugin.get_ui_routes(self.request(), {})]

    def test_the_page_follows_rights_and_switches(self):
        self.assertIn('advisor', self.paths())
        # Whoever may view one kind of order gets "This week", and so the page.
        self.only_roles('purchase_order.view')
        self.assertIn('advisor', self.paths())
        self.plugin.set_setting('FEATURE_DIGEST', False)
        self.assertNotIn('advisor', self.paths())
        self.only_roles('part.view', 'stock.view')
        self.assertIn('advisor', self.paths())
        for key in ('FEATURE_REORDER', 'FEATURE_BUILD_RISK', 'FEATURE_ANOMALIES'):
            self.plugin.set_setting(key, False)
        self.assertNotIn('advisor', self.paths())

    def test_status_lists_the_advice_features(self):
        features = {f['key']: f for f in self.get(f'{BASE}status/').data['features']}
        for key in ('reorder_advice', 'build_risk_all', 'stock_anomalies'):
            self.assertEqual((features[key]['view'], features[key]['can_run']), ('page', True))
        self.assertEqual(features['build_risk']['model_type'], 'build')
