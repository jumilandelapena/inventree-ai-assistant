"""The operations features (22 to 25), inside InvenTree."""

from datetime import UTC, date, datetime, time, timedelta
from unittest import mock

from audit.models import AuditLogEntry
from build.models import Build, BuildItem, BuildLine
from common.models import NotificationMessage
from common.settings import set_global_setting
from company.models import Company, SupplierPart
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.test import RequestFactory
from django.utils.module_loading import import_string
from InvenTree.cache import delete_session_cache
from InvenTree.unit_test import InvenTreeAPITestCase
from order.models import (
    PurchaseOrder,
    PurchaseOrderLineItem,
    ReturnOrder,
    ReturnOrderLineItem,
    SalesOrder,
)
from part.models import BomItem, Part, PartCategory, PartTestTemplate
from plugin import registry
from stock.models import StockItem, StockItemTestResult, StockLocation

from inventree_ai import advice, auditlog, notify, queries
from inventree_ai.llm import mock_operations
from inventree_ai.models import AIProposal, AIUsageLog

from .base import BASE, activate_plugin

# The day every test runs on.
ON = date(2026, 6, 15)

EVERYTHING = [
    'part.view',
    'stock.view',
    'build.view',
    'purchase_order.view',
    'sales_order.view',
    'return_order.view',
]


class OperationsTestCase(InvenTreeAPITestCase):
    """The plugin on the mock backend, on a fixed day."""

    roles = EVERYTHING
    # In a test the job runs inside the request that starts it.
    MAX_QUERY_TIME = 30

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # InvenTree reloads every plugin before a test when it finds no plugin
        # row, and that reload drops the routes of this plugin. A row made
        # here stays for all tests of the class.
        registry.get_plugin_config('inventree-ai')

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

    def start(self, feature, record=None, expected_code=201, **params):
        data = {'feature': feature}
        if record is not None:
            data['model_id'] = record.pk
        if params:
            data['params'] = params
        return self.post(f'{BASE}jobs/', data, expected_code=expected_code, format='json').data

    def read(self, feature, record=None, **params):
        """Run a feature and return its result."""
        job = self.start(feature, record, **params)
        self.assertEqual(job['status'], 'done', job)
        return job['result']

    def panel(self, model_type, record):
        request = RequestFactory().get('/')
        request.user = self.user
        context = {'target_model': model_type, 'target_id': record.pk}
        panels = self.plugin.get_ui_panels(request, context)
        return panels[0]['context']['features'] if panels else []

    @staticmethod
    def by_key(result):
        return {item['key']: item for item in result['findings']}


class BuildChecklistTests(OperationsTestCase):
    """Feature 25: what is left before a build order can be completed."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        hardware = PartCategory.objects.create(name='Hardware', description='x')
        cls.shelf = StockLocation.objects.create(name='Shelf A')

        def part(name, **more):
            values = {'component': True, 'category': hardware, **more}
            return Part.objects.create(name=name, description=f'{name} part', **values)

        cls.gadget = part('Gadget', assembly=True, component=False, testable=True)
        cls.leg = part('Leg')
        cls.top = part('Top')
        cls.leg_item = StockItem.objects.create(part=cls.leg, quantity=100, location=cls.shelf)
        cls.top_item = StockItem.objects.create(part=cls.top, quantity=3, location=cls.shelf)
        BomItem.objects.create(part=cls.gadget, sub_part=cls.leg, quantity=4)
        BomItem.objects.create(part=cls.gadget, sub_part=cls.top, quantity=1)
        cls.build = Build.objects.create(
            reference=Build.generate_reference(),
            part=cls.gadget,
            quantity=5,
            title='Five gadgets',
            status=20,
            target_date=ON - timedelta(days=4),
        )
        cls.build.create_build_line_items()
        cls.leg_line = BuildLine.objects.get(build=cls.build, bom_item__sub_part=cls.leg)
        cls.top_line = BuildLine.objects.get(build=cls.build, bom_item__sub_part=cls.top)
        BuildItem.objects.create(build_line=cls.leg_line, stock_item=cls.leg_item, quantity=20)

    def output(self, quantity=2, **more):
        return StockItem.objects.create(
            part=self.gadget, quantity=quantity, build=self.build, is_building=True, **more
        )

    def check(self, build=None):
        return self.read('build_checklist', build or self.build)

    def states(self, result):
        return {item['key']: item['level'] for item in result['findings']}

    def test_the_steps_follow_the_state_of_the_order(self):
        self.output(2, batch='B1')
        result = self.check()
        self.assertEqual(result['headline'], '1 of 5 steps is done. Held up: stock is missing.')
        self.assertEqual(result['level'], 'high')
        self.assertEqual(
            result['figures'],
            [
                ['Status', 'In production'],
                ['Completed', '0 of 5'],
                ['In production', '2'],
                ['Target', '2026-06-11 (4 days ago)'],
            ],
        )
        self.assertEqual(
            self.states(result),
            {
                'issue': 'low',
                'allocate': 'high',
                'outputs': 'medium',
                'complete_outputs': 'medium',
                'complete': 'medium',
            },
        )
        found = self.by_key(result)
        stock = found['allocate']
        self.assertEqual(
            stock['reason'],
            '1 of 2 lines are not set aside in full, and for 1 of them there is not '
            'enough free stock.',
        )
        self.assertEqual(
            stock['items'],
            [
                {
                    'label': 'Top',
                    'link': {'model': 'part', 'pk': self.top.pk},
                    'level': 'high',
                    'text': '5 still to set aside, 3 free in stock',
                }
            ],
        )
        self.assertEqual(stock['note'], 'Buy or build the missing parts first, then allocate them.')
        self.assertEqual(
            found['outputs']['reason'],
            '3 more are needed: 0 of 5 are completed and 2 are in production.',
        )
        self.assertEqual(
            found['complete']['reason'], 'This comes last. It waits for 3 steps above.'
        )
        # A step that is done needs no advice.
        self.assertEqual(found['issue']['note'], '')
        self.assertIn('Held up: stock is missing.', result['summary'])
        self.assertEqual(result['dropped'], 0)
        self.assertEqual((result['found'], result['checked']), (4, 5))
        # InvenTree agrees that it cannot be completed.
        self.assertFalse(self.build.can_complete)

    def test_an_order_that_inventree_would_complete_is_called_ready(self):
        self.top_item.quantity = 50
        self.top_item.save()
        BuildItem.objects.create(build_line=self.top_line, stock_item=self.top_item, quantity=5)
        Build.objects.filter(pk=self.build.pk).update(completed=5)
        self.build.refresh_from_db()
        self.assertTrue(self.build.can_complete)
        result = self.check()
        self.assertEqual(
            result['headline'], '4 of 5 steps are done. Next: complete the build order.'
        )
        self.assertEqual(result['level'], 'medium')
        last = self.by_key(result)['complete']
        self.assertEqual(
            last['reason'],
            'Everything InvenTree asks for is in place. The order can be completed.',
        )
        self.assertIn('Complete the order now.', result['summary'])

    def test_required_tests_are_checked_per_output(self):
        template = PartTestTemplate.objects.create(
            part=self.gadget, test_name='Power on', required=True
        )
        good, bad = self.output(1, serial='1'), self.output(1, serial='2')
        StockItemTestResult.objects.create(stock_item=good, template=template, result=True)
        StockItemTestResult.objects.create(stock_item=bad, template=template, result=False)
        tests = self.by_key(self.check())['tests']
        self.assertEqual(tests['level'], 'high')
        self.assertEqual(tests['title'], 'A required test failed')
        self.assertIn('1 of 2 outputs in production did not pass', tests['reason'])
        self.assertIn('InvenTree does not insist on it here', tests['reason'])
        self.assertEqual(
            tests['items'],
            [
                {
                    'label': 'Serial 2',
                    'link': {'model': 'stockitem', 'pk': bad.pk},
                    'level': 'high',
                    'text': '0 of 1 required tests passed, 1 failed',
                }
            ],
        )
        set_global_setting('PREVENT_BUILD_COMPLETION_HAVING_INCOMPLETED_TESTS', True, None)
        tests = self.by_key(self.check())['tests']
        self.assertIn(
            'InvenTree will not complete an output before it passed them', tests['reason']
        )

    def test_open_child_orders_follow_the_setting(self):
        child = Build.objects.create(
            reference=Build.generate_reference(),
            part=self.gadget,
            quantity=1,
            title='A child',
            status=10,
            parent=self.build,
        )
        children = self.by_key(self.check())['children']
        self.assertEqual(children['level'], 'medium')
        self.assertIn(f'1 child build order is still open: {child.reference}.', children['reason'])
        set_global_setting('BUILDORDER_REQUIRE_CLOSED_CHILDS', True, None)
        children = self.by_key(self.check())['children']
        self.assertEqual(children['level'], 'high')
        self.assertIn('InvenTree will not complete this order', children['reason'])

    def test_a_pending_order_and_an_order_on_hold(self):
        Build.objects.filter(pk=self.build.pk).update(status=10)
        result = self.check()
        self.assertEqual(self.by_key(result)['issue']['title'], 'Issue the build order')
        self.assertEqual(
            self.by_key(result)['issue']['note'],
            'Issue the order, so that outputs can be completed.',
        )
        Build.objects.filter(pk=self.build.pk).update(status=25)
        result = self.check()
        self.assertEqual(self.by_key(result)['issue']['level'], 'high')
        self.assertTrue(result['headline'].endswith('Held up: the order is on hold.'))

    def test_a_closed_order_needs_no_model_call(self):
        Build.objects.filter(pk=self.build.pk).update(status=40, completed=5)
        calls = AIUsageLog.objects.count()
        result = self.check()
        self.assertEqual(result['headline'], 'This build order is complete. Nothing is left to do.')
        self.assertEqual((result['findings'], result['summary'], result['basis']), ([], '', []))
        self.assertEqual(result['level'], 'low')
        self.assertEqual(AIUsageLog.objects.count(), calls)

    def test_without_the_right_to_view_stock_nothing_is_called_missing(self):
        # InvenTree lets whoever views build orders view stock too. Should that
        # ever change, no stock level is shown to a person who may not see it.
        def no_stock(user, model_type):
            return model_type != 'stockitem'

        with mock.patch.object(advice, 'can_view', no_stock):
            result = self.check()
        stock = self.by_key(result)['allocate']
        self.assertEqual(stock['level'], 'medium')
        self.assertEqual(stock['reason'], '1 of 2 lines are not set aside in full.')
        self.assertEqual(stock['items'][0]['text'], '5 still to set aside')
        self.assertEqual(len(result['left_out']), 1)
        self.assertIn('you may not view stock', result['left_out'][0])

    def test_a_sentence_with_a_number_from_nowhere_is_dropped(self):
        def invented(facts):
            return {
                'summary': 'About 40 parts are missing.',
                'notes': [{'key': 'allocate', 'note': 'Order 12 more tops.'}],
            }

        with mock.patch.object(mock_operations, 'build_checklist_notes', invented):
            result = self.check()
        self.assertEqual(result['summary'], '')
        self.assertEqual(self.by_key(result)['allocate']['note'], '')
        self.assertEqual(result['dropped'], 2)

    def test_the_panel_shows_it_to_whoever_may_view_build_orders(self):
        keys = [item['key'] for item in self.panel('build', self.build)]
        self.assertIn('build_checklist', keys)
        self.only_roles('build.view')
        (feature,) = [
            item for item in self.panel('build', self.build) if item['key'] == 'build_checklist'
        ]
        self.assertTrue(feature['can_run'])
        self.assertEqual((feature['view'], feature['action']), ('advice', 'Check'))
        self.only_roles('part.view')
        self.assertEqual(self.panel('build', self.build), [])
        self.start('build_checklist', self.build, expected_code=403)

    def test_the_switch_takes_it_off_the_panel(self):
        self.plugin.set_setting('FEATURE_BUILD_CHECKLIST', False)
        keys = [item['key'] for item in self.panel('build', self.build)]
        self.assertNotIn('build_checklist', keys)
        self.start('build_checklist', self.build, expected_code=404)


def stamp_new(since_pk, days_ago, hour=12):
    """Date the audit entries made after ``since_pk`` back from the day of the tests."""
    moment = datetime.combine(ON - timedelta(days=days_ago), time(hour))
    AuditLogEntry.objects.filter(pk__gt=since_pk).update(timestamp=moment)


def last_entry():
    return AuditLogEntry.objects.order_by('-pk').values_list('pk', flat=True).first() or 0


class HistoryTests(OperationsTestCase):
    """Feature 23: the history of a record, told from its audit log."""

    roles = [*EVERYTHING, 'purchase_order.change', 'purchase_order.add', 'stock.change']

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        hardware = PartCategory.objects.create(name='Hardware', description='x')
        cls.shelf = StockLocation.objects.create(name='Secret shelf 77')
        cls.acme = Company.objects.create(name='Acme Parts', is_supplier=True)
        cls.screw = Part.objects.create(
            name='Screw M3', description='x', category=hardware, purchaseable=True, component=True
        )
        cls.source = SupplierPart.objects.create(part=cls.screw, supplier=cls.acme, SKU='ACM-M3')

    def setUp(self):
        super().setUp()
        # The order is made and changed through the API, as a person would, so
        # that the log names who did it. Each step is dated back afterwards.
        mark = last_entry()
        made = self.post(
            '/api/order/po/',
            {'supplier': self.acme.pk, 'description': 'Screws', 'target_date': '2026-06-01'},
            expected_code=201,
        ).data
        self.order = PurchaseOrder.objects.get(pk=made['pk'])
        line = self.post(
            '/api/order/po-line/',
            {'order': self.order.pk, 'part': self.source.pk, 'quantity': 34},
            expected_code=201,
        ).data
        self.line = PurchaseOrderLineItem.objects.get(pk=line['pk'])
        stamp_new(mark, 40)

    def step(self, days_ago, method, url, data):
        mark = last_entry()
        response = getattr(self, method)(url, data, expected_code=None)
        self.assertLess(response.status_code, 300, response.data)
        stamp_new(mark, days_ago)

    def change_order(self, days_ago, **data):
        self.step(days_ago, 'patch', f'/api/order/po/{self.order.pk}/', data)

    def tell(self, feature='history_purchaseorder', record=None):
        return self.read(feature, record or self.order)

    def test_the_history_of_a_purchase_order(self):
        self.step(38, 'post', f'/api/order/po/{self.order.pk}/issue/', {})
        self.change_order(30, target_date='2026-06-20')
        self.change_order(20, target_date='2026-07-04', description='Screws for the rack')
        self.step(
            10,
            'patch',
            f'/api/order/po-line/{self.line.pk}/',
            {'quantity': 17, 'part': self.source.pk, 'order': self.order.pk},
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 20)

        result = self.tell()
        name = self.user.username
        self.assertEqual(
            result['headline'],
            '6 entries since 2026-05-06, by 1 person. The last one is from 10 days ago.',
        )
        self.assertEqual(
            result['figures'],
            [
                ['Entries', '6'],
                ['First', '2026-05-06'],
                ['Last', '2026-06-05 (10 days ago)'],
                ['People', '1'],
            ],
        )
        found = self.by_key(result)
        self.assertEqual(found['created']['reason'], f'Made on 2026-05-06 by {name}, 40 days ago.')
        status = found['status']
        self.assertEqual(status['reason'], f'The status is Placed since 2026-05-08, set by {name}.')
        self.assertEqual(
            status['items'],
            [
                {
                    'label': '2026-05-08',
                    'link': None,
                    'level': 'low',
                    'text': f'Pending → Placed by {name}',
                }
            ],
        )
        dates = found['dates']
        self.assertEqual(dates['level'], 'high')
        self.assertIn('The target date was changed twice, last on 2026-05-26', dates['reason'])
        self.assertIn('2026-06-20 → 2026-07-04', dates['reason'])
        self.assertEqual(dates['note'], 'Ask why the date moved before you count on it.')
        lines = found['children-purchaseorderlineitem']
        self.assertEqual((lines['title'], lines['level']), ('Lines', 'medium'))
        self.assertIn('Lines: 1 added, 1 change.', lines['reason'])
        self.assertIn('34 → 17', lines['items'][0]['text'])
        self.assertIn('description', found['fields']['reason'])
        self.assertIn('Screws → Screws for the rack', found['fields']['items'][0]['text'])
        # The story is told from these statements, and no number in it is invented.
        self.assertTrue(result['summary'].startswith(result['headline']))
        self.assertIn('The target date was changed twice', result['summary'])
        self.assertEqual(result['dropped'], 0)
        self.assertEqual(result['checked'], 6)
        self.assertEqual(result['left_out'], [])

    def test_a_link_to_another_record_shows_no_name(self):
        self.change_order(5, destination=self.shelf.pk)
        result = self.tell()
        (item,) = [
            item
            for item in self.by_key(result)['fields']['items']
            if item['label'] == 'destination'
        ]
        self.assertTrue(item['text'].startswith('changed once, last on 2026-06-10'))
        self.assertNotIn('Secret shelf', str(result))
        self.assertNotIn(f'→ {self.shelf.pk}', str(result))

    def test_entries_a_person_may_not_view_are_counted_and_left_out(self):
        mark = last_entry()
        item = StockItem.objects.create(part=self.screw, quantity=50, location=self.shelf)
        item.take_stock(5, self.user, notes='used')
        item.stocktake(40, self.user, notes='counted')
        stamp_new(mark, 3)
        result = self.tell('history_part', self.screw)
        stock = self.by_key(result)['events-stock']
        self.assertEqual(stock['title'], 'What was done with its stock')
        self.assertEqual(result['left_out'], [])
        seen = result['checked']

        self.only_roles('part.view')
        result = self.tell('history_part', self.screw)
        self.assertNotIn('events-stock', self.by_key(result))
        self.assertLess(result['checked'], seen)
        self.assertEqual(len(result['left_out']), 1)
        self.assertIn('kinds of record you may not view', result['left_out'][0])
        # The stock item itself is not theirs to ask about.
        self.start('history_stockitem', item, expected_code=403)

    def test_a_stock_item_is_told_by_its_events(self):
        mark = last_entry()
        item = StockItem.objects.create(part=self.screw, quantity=50, location=self.shelf)
        item.take_stock(5, self.user, notes='used')
        item.take_stock(5, self.user, notes='used')
        item.stocktake(38, self.user, notes='counted')
        stamp_new(mark, 2)
        result = self.tell('history_stockitem', item)
        events = self.by_key(result)['events-own']
        self.assertEqual(events['title'], 'What was done')
        self.assertIn('twice', events['reason'])
        self.assertGreaterEqual(len(events['items']), 2)

    def test_a_record_without_entries_needs_no_model_call(self):
        kind = ContentType.objects.get_for_model(PurchaseOrder)
        AuditLogEntry.objects.filter(content_type=kind, object_pk=str(self.order.pk)).delete()
        AuditLogEntry.objects.filter(
            parent_content_type=kind, parent_object_pk=str(self.order.pk)
        ).delete()
        calls = AIUsageLog.objects.count()
        result = self.tell()
        self.assertEqual(result['headline'], 'The audit log has no entry for this purchase order.')
        self.assertEqual((result['findings'], result['summary'], result['basis']), ([], '', []))
        self.assertEqual(AIUsageLog.objects.count(), calls)

    def test_a_long_log_is_cut_and_says_so(self):
        self.change_order(5, description='One')
        self.change_order(4, description='Two')
        with mock.patch.object(auditlog, 'MAX_ENTRIES', 2):
            result = self.tell()
        self.assertEqual(result['checked'], 2)
        self.assertIn(
            'The log of this purchase order has 4 entries. Only the latest 2 were read.',
            result['basis'],
        )
        # What was cut off is the start, so the log no longer shows the creation.
        self.assertEqual(self.by_key(result)['created']['title'], 'Before the log')

    def test_a_sentence_with_a_date_from_nowhere_is_dropped(self):
        def invented(facts):
            return {'summary': 'It was made on 2025-01-01 and changed 99 times.', 'notes': []}

        with mock.patch.object(mock_operations, 'history_notes', invented):
            result = self.tell()
        self.assertEqual((result['summary'], result['dropped']), ('', 1))

    def test_the_panel_has_it_on_every_kind_of_record_it_covers(self):
        item = StockItem.objects.create(part=self.screw, quantity=1, location=self.shelf)
        for model_type, record in (
            ('purchaseorder', self.order),
            ('part', self.screw),
            ('stockitem', item),
        ):
            (feature,) = [
                entry
                for entry in self.panel(model_type, record)
                if entry['key'] == f'history_{model_type}'
            ]
            self.assertTrue(feature['can_run'])
            self.assertEqual((feature['title'], feature['action']), ('History in words', 'Tell'))
        self.plugin.set_setting('FEATURE_HISTORY', False)
        keys = [entry['key'] for entry in self.panel('purchaseorder', self.order)]
        self.assertNotIn('history_purchaseorder', keys)
        self.start('history_purchaseorder', self.order, expected_code=404)

    def test_viewing_the_record_is_needed(self):
        self.only_roles('part.view')
        self.start('history_purchaseorder', self.order, expected_code=403)


class DigestTests(OperationsTestCase):
    """Feature 22: the week in operations, and the weekly notification."""

    roles = [*EVERYTHING, 'part.change']

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        hardware = PartCategory.objects.create(name='Hardware', description='x')
        shelf = StockLocation.objects.create(name='Shelf A')
        cls.acme = Company.objects.create(name='Acme Parts', is_supplier=True)
        cls.zeta = Company.objects.create(name='Zeta Labs', is_customer=True, is_supplier=False)
        cls.screw = Part.objects.create(
            name='Screw M3',
            description='A screw',
            category=hardware,
            component=True,
            minimum_stock=100,
        )
        StockItem.objects.create(part=cls.screw, quantity=20, location=shelf)
        cls.gadget = Part.objects.create(
            name='Gadget', description='x', category=hardware, assembly=True, trackable=True
        )

        def dated(model, pk, created=30, **more):
            model.objects.filter(pk=pk).update(creation_date=ON - timedelta(days=created), **more)

        def purchase(status, created=30, **more):
            order = PurchaseOrder.objects.create(
                reference=PurchaseOrder.generate_reference(), supplier=cls.acme, status=status
            )
            dated(PurchaseOrder, order.pk, created, **more)
            return order

        cls.late_po = purchase(20, target_date=ON - timedelta(days=14))
        purchase(20, target_date=ON - timedelta(days=3))
        purchase(20, created=2, target_date=ON + timedelta(days=3))
        purchase(10)
        purchase(30, target_date=ON - timedelta(days=20), complete_date=ON - timedelta(days=1))

        sale = SalesOrder.objects.create(
            reference=SalesOrder.generate_reference(), customer=cls.zeta, status=15
        )
        dated(SalesOrder, sale.pk, target_date=ON + timedelta(days=7))

        build = Build.objects.create(
            reference=Build.generate_reference(),
            part=cls.gadget,
            quantity=2,
            title='Two gadgets',
            status=20,
        )
        dated(Build, build.pk, target_date=ON - timedelta(days=1))

        returned = ReturnOrder.objects.create(
            reference=ReturnOrder.generate_reference(), customer=cls.zeta, status=20
        )
        dated(ReturnOrder, returned.pk)
        for serial, back in (
            ('1', ON - timedelta(days=2)),
            ('2', ON - timedelta(days=1)),
            ('3', None),
        ):
            unit = StockItem.objects.create(part=cls.gadget, quantity=1, serial=serial)
            ReturnOrderLineItem.objects.create(
                order=returned, item=unit, quantity=1, received_date=back
            )

    def check(self):
        return self.read('ops_digest')

    def test_the_week_is_counted_from_the_records(self):
        result = self.check()
        self.assertEqual(
            result['headline'],
            'This week: 3 open orders are late, 2 things wait for a decision, 1 part is '
            'below minimum stock.',
        )
        self.assertEqual(
            result['figures'],
            [
                ['Week', '2026-06-08 to 2026-06-15'],
                ['Late orders', '3'],
                ['Due soon', '2'],
                ['Waiting for a decision', '2'],
            ],
        )
        self.assertEqual(
            list(self.by_key(result)),
            [
                'late-purchase',
                'late-build',
                'returns',
                'low',
                'due-purchase',
                'due-sales',
                'flow-purchase',
                'flow-sales',
                'flow-build',
                'flow-return',
            ],
        )
        found = self.by_key(result)
        late = found['late-purchase']
        self.assertEqual(late['level'], 'high')
        self.assertEqual(
            late['reason'],
            '2 of 4 open purchase orders are past the target date. The oldest is '
            f'{self.late_po.reference} (Acme Parts), 14 days late.',
        )
        self.assertEqual(
            late['items'][0],
            {
                'label': self.late_po.reference,
                'link': {'model': 'purchaseorder', 'pk': self.late_po.pk},
                'level': 'high',
                'text': 'Acme Parts, due 2026-06-01, 14 days late',
            },
        )
        self.assertEqual(
            late['note'], 'Ask the suppliers for new delivery dates, the oldest order first.'
        )
        self.assertIn('Gadget, due 2026-06-14, 1 day late', found['late-build']['items'][0]['text'])
        self.assertEqual(
            found['returns']['reason'],
            '2 returned items are back and wait for a decision, on 1 return order.',
        )
        self.assertEqual(found['low']['items'][0]['text'], '20 in stock, minimum 100')
        self.assertEqual(
            found['flow-purchase']['reason'],
            '1 created and 1 completed in the last 7 days. 4 are open.',
        )
        self.assertEqual(found['flow-purchase']['note'], '')
        self.assertTrue(result['summary'].startswith(result['headline']))
        self.assertEqual(result['dropped'], 0)
        self.assertEqual(result['left_out'], [])

    def test_only_what_a_person_may_view_is_counted(self):
        self.only_roles('sales_order.view')
        result = self.check()
        self.assertEqual(list(self.by_key(result)), ['due-sales', 'flow-sales'])
        self.assertEqual(
            result['headline'], 'This week: nothing is late and nothing waits for a decision.'
        )
        self.assertEqual(
            result['left_out'],
            [
                'Purchase orders.',
                'Build orders.',
                'Return orders.',
                'Stock levels: parts below their minimum are not counted.',
            ],
        )
        self.assertNotIn('Acme', str(result))

    def test_a_suggestion_counts_for_whoever_can_decide_it(self):
        job = self.start('part_description', self.screw)
        self.assertEqual(job['status'], 'done', job)
        made = AIProposal.objects.get(pk=job['result']['proposal'])
        AIProposal.objects.filter(pk=made.pk).update(
            created=datetime.combine(ON - timedelta(days=4), time(9), tzinfo=UTC)
        )
        waiting = self.by_key(self.check())['proposals']
        self.assertEqual(
            waiting['reason'],
            '1 suggestion of the assistant waits for your decision. The oldest is from 2026-06-11.',
        )
        self.without('part.change')
        self.assertNotIn('proposals', self.by_key(self.check()))

    def test_the_group_gets_one_notification_a_week(self):
        group = Group.objects.create(name='Operations')
        self.user.groups.add(group)
        outsider = get_user_model().objects.create_user('outsider', password='x')
        outsider.groups.add(group)
        gone = get_user_model().objects.create_user('gone', password='x', is_active=False)
        gone.groups.add(group)
        get_user_model().objects.create_user('elsewhere', password='x')

        # No group is named: nobody is told.
        self.assertEqual(notify.send_weekly_digest(), 0)
        self.plugin.set_setting('DIGEST_GROUP', 'Operations')
        self.assertEqual(notify.send_weekly_digest(), 1)
        (message,) = NotificationMessage.objects.filter(category=notify.CATEGORY)
        self.assertEqual(message.user, self.user)
        self.assertEqual(message.name, 'Weekly operations digest')
        self.assertEqual(
            message.message,
            'This week: 3 open orders are late, 2 things wait for a decision, 1 part is '
            'below minimum stock.',
        )
        # The task ran twice in one week: the person is told once.
        notify.send_weekly_digest()
        self.assertEqual(NotificationMessage.objects.filter(category=notify.CATEGORY).count(), 1)
        # No model was asked for any of this.
        self.assertEqual(AIUsageLog.objects.count(), 0)

    def test_the_notification_says_only_what_its_reader_may_view(self):
        group = Group.objects.create(name='Sales desk')
        self.user.groups.add(group)
        self.plugin.set_setting('DIGEST_GROUP', 'Sales desk')
        self.only_roles('sales_order.view')
        self.assertEqual(notify.send_weekly_digest(), 1)
        message = NotificationMessage.objects.get(category=notify.CATEGORY)
        self.assertEqual(
            message.message, 'This week: nothing is late and nothing waits for a decision.'
        )

    def test_the_switch_stops_the_check_and_the_notification(self):
        group = Group.objects.create(name='Operations')
        self.user.groups.add(group)
        self.plugin.set_setting('DIGEST_GROUP', 'Operations')
        self.plugin.set_setting('FEATURE_DIGEST', False)
        self.assertEqual(notify.send_weekly_digest(), 0)
        self.start('ops_digest', expected_code=404)

    def test_the_worker_is_told_to_run_it_weekly(self):
        task = self.plugin.SCHEDULED_TASKS['weekly_digest']
        self.assertEqual(task['schedule'], 'W')
        self.assertIs(import_string(task['func']), notify.send_weekly_digest)

    def test_it_is_on_the_advisor_page_for_whoever_views_one_kind_of_order(self):
        request = RequestFactory().get('/')
        request.user = self.user
        self.only_roles('return_order.view')
        pages = [item['key'] for item in self.plugin.get_ui_navigation_items(request, {})]
        self.assertIn('inventree-ai-advisor', pages)
        status = self.get(f'{BASE}status/').data
        (feature,) = [item for item in status['features'] if item['key'] == 'ops_digest']
        self.assertTrue(feature['can_run'])
        self.only_roles('part.view')
        self.start('ops_digest', expected_code=403)
