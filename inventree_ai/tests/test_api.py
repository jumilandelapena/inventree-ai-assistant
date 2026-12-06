"""API tests. They run inside InvenTree's test runner, always on the mock backend.

No test here needs an API key or the network.
"""

from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.utils import timezone
from part.models import Part

from inventree_ai import features, jobs, usage
from inventree_ai.models import AIJob, AIProposal, AIUsageLog

try:
    from audit.models import AuditLogEntry
except ImportError:  # InvenTree versions without the audit log
    AuditLogEntry = None

from .base import BASE, FEATURE, PluginTestCase


class StatusTests(PluginTestCase):
    """GET status/."""

    def test_status_reports_backend_and_features(self):
        data = self.get(f'{BASE}status/').data
        self.assertTrue(data['enabled'])
        self.assertEqual(data['backend'], 'mock')
        self.assertEqual(data['pending_proposals'], 0)
        feature = next(f for f in data['features'] if f['key'] == FEATURE)
        self.assertTrue(feature['enabled'])
        self.assertTrue(feature['can_run'])

    def test_status_counts_pending_proposals(self):
        self.new_proposal()
        self.assertEqual(self.get(f'{BASE}status/').data['pending_proposals'], 1)

    def test_status_needs_a_login(self):
        self.logout()
        response = self.client.get(f'{BASE}status/')
        self.assertIn(response.status_code, (401, 403))

    def test_the_api_key_is_never_returned(self):
        self.plugin.set_setting('API_KEY', 'sk-ant-secret-value')
        self.assertNotIn('sk-ant-secret-value', str(self.get(f'{BASE}status/').data))


class JobTests(PluginTestCase):
    """POST jobs/ and GET jobs/<id>/."""

    def test_job_runs_and_creates_a_pending_proposal(self):
        response = self.start_job()
        job = response.data
        self.assertEqual(job['status'], 'done')
        self.assertEqual(job['backend'], 'mock')
        self.assertEqual(len(job['proposals']), 1)
        proposal = job['proposals'][0]
        self.assertEqual(proposal['status'], 'pending')
        self.assertEqual(proposal['kind'], 'part.update')
        self.assertEqual(proposal['current']['description'], '10K resistor')
        self.assertIn('0805 package', proposal['payload']['description'])
        self.assertTrue(proposal['can_decide'])
        # Nothing has been written yet.
        self.part.refresh_from_db()
        self.assertEqual(self.part.description, '10K resistor')

    def test_job_can_be_polled(self):
        job_id = self.start_job().data['pk']
        data = self.get(f'{BASE}jobs/{job_id}/').data
        self.assertEqual(data['status'], 'done')
        self.assertEqual(data['user'], self.username)

    def test_usage_is_logged_at_zero_cost_on_the_mock(self):
        self.start_job()
        row = AIUsageLog.objects.get()
        self.assertEqual(row.backend, 'mock')
        self.assertEqual(row.feature, FEATURE)
        self.assertGreater(row.input_tokens, 0)
        self.assertEqual(row.cost_usd, Decimal(0))
        self.assertEqual(row.user, self.user)

    def test_a_second_run_retires_the_first_suggestion(self):
        first = self.new_proposal()
        second = self.new_proposal()
        first.refresh_from_db()
        self.assertEqual(first.status, 'superseded')
        self.assertEqual(second.status, 'pending')

    def test_unknown_feature_and_record_are_404(self):
        self.start_job(expected_code=404, feature='nope')
        self.start_job(expected_code=404, model_id=999999)

    def test_bad_input_is_400(self):
        self.post(f'{BASE}jobs/', {'feature': FEATURE}, expected_code=400, format='json')

    def test_view_only_user_cannot_start_a_job(self):
        self.only_roles('part.view')
        self.start_job(expected_code=403)
        self.assertFalse(AIJob.objects.exists())

    def test_another_user_cannot_read_the_job(self):
        job_id = self.start_job().data['pk']
        other = get_user_model().objects.create_user(username='other', password='pw-other-1')
        self.client.force_login(other)
        self.get(f'{BASE}jobs/{job_id}/', expected_code=404)

    def test_claude_backend_without_a_key_fails_cleanly(self):
        self.plugin.set_setting('BACKEND', 'anthropic')
        job = self.start_job().data
        self.assertEqual(job['status'], 'error')
        self.assertEqual(job['error_code'], 'not_configured')
        self.assertFalse(AIProposal.objects.exists())

    def test_a_job_never_runs_twice(self):
        job_id = self.start_job().data['pk']
        jobs.run_job(job_id)
        self.assertEqual(AIUsageLog.objects.count(), 1)
        self.assertEqual(AIProposal.objects.count(), 1)

    def test_a_stuck_job_is_reported_as_failed(self):
        job = AIJob.objects.create(feature=FEATURE, user=self.user, model_type='part')
        AIJob.objects.filter(pk=job.pk).update(created=job.created - jobs.STALE_AFTER * 2)
        data = self.get(f'{BASE}jobs/{job.pk}/').data
        self.assertEqual(data['status'], 'error')
        self.assertEqual(data['error_code'], 'timeout')


class ProposalTests(PluginTestCase):
    """Approve and reject."""

    def test_approve_writes_the_change_as_the_approver(self):
        proposal = self.new_proposal()
        data = self.approve(proposal).data
        self.assertEqual(data['status'], 'approved')
        self.assertEqual(data['decided_by'], self.username)
        self.part.refresh_from_db()
        self.assertEqual(self.part.description, proposal.payload['description'])
        self.assertEqual(self.part.keywords, proposal.payload['keywords'])

    @skipUnless(AuditLogEntry, 'this InvenTree has no audit log')
    def test_audit_log_names_the_approver(self):
        self.approve(self.new_proposal())
        entry = (
            AuditLogEntry.objects.get_for_object(self.part)
            .filter(action=AuditLogEntry.Action.UPDATE)
            .last()
        )
        self.assertIsNotNone(entry)
        self.assertEqual(entry.actor, self.user)

    def test_approve_accepts_the_persons_edits(self):
        proposal = self.new_proposal()
        edited = {'description': 'Thick film resistor 10 kOhm'}
        data = self.approve(proposal, {'values': edited, 'skip': ['keywords']}).data
        self.assertEqual(data['applied'], edited)
        self.part.refresh_from_db()
        self.assertEqual(self.part.description, 'Thick film resistor 10 kOhm')
        # The keywords row was left out, so they stay as they were.
        self.assertFalse(self.part.keywords)

    def test_rows_show_current_and_suggested_values(self):
        proposal = self.new_proposal()
        rows = self.get(f'{BASE}proposals/', {'model_type': 'part'}).data[0]['rows']
        self.assertEqual([row['key'] for row in rows], ['description', 'keywords'])
        self.assertEqual(rows[0]['current'], '10K resistor')
        self.assertEqual(rows[0]['proposed'], proposal.payload['description'])
        self.assertTrue(rows[0]['editable'])
        self.assertEqual(rows[0]['limit'], 250)

    def test_leaving_out_every_row_is_refused(self):
        proposal = self.new_proposal()
        self.approve(proposal, {'skip': ['description', 'keywords']}, expected_code=400)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, 'pending')

    def test_a_proposal_is_decided_only_once(self):
        proposal = self.new_proposal()
        self.approve(proposal)
        self.approve(proposal, expected_code=409)
        self.reject(proposal, expected_code=409)

    def test_reject_leaves_the_record_alone(self):
        proposal = self.new_proposal()
        self.assertEqual(self.reject(proposal).data['status'], 'rejected')
        self.part.refresh_from_db()
        self.assertEqual(self.part.description, '10K resistor')

    def test_fields_outside_the_whitelist_are_refused(self):
        proposal = self.new_proposal()
        self.approve(proposal, {'values': {'name': 'Hacked'}}, expected_code=400)
        self.approve(proposal, {'values': {'description': 'x' * 251}}, expected_code=400)
        self.approve(proposal, {'values': {'description': {'not': 'text'}}}, expected_code=400)
        self.approve(proposal, {'skip': ['name']}, expected_code=400)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, 'pending')
        self.part.refresh_from_db()
        self.assertEqual(self.part.name, 'R_10K_0805_1%')

    def test_view_only_user_cannot_decide(self):
        proposal = self.new_proposal()
        self.only_roles('part.view')
        self.approve(proposal, expected_code=403)
        self.reject(proposal, expected_code=403)
        listed = self.get(f'{BASE}proposals/', {'model_type': 'part', 'model_id': self.part.pk})
        self.assertFalse(listed.data[0]['can_decide'])

    def test_user_without_part_access_sees_nothing(self):
        self.new_proposal()
        self.only_roles()
        self.get(f'{BASE}proposals/', {'model_type': 'part'}, expected_code=403)

    def test_a_deleted_record_fails_the_proposal(self):
        proposal = self.new_proposal()
        Part.objects.filter(pk=self.part.pk).delete()
        data = self.approve(proposal, expected_code=409).data
        self.assertEqual(data['status'], 'failed')

    def test_list_filters(self):
        proposal = self.new_proposal()
        query = {'model_type': 'part', 'model_id': self.part.pk, 'status': 'pending'}
        self.assertEqual(len(self.get(f'{BASE}proposals/', query).data), 1)
        self.reject(proposal)
        self.assertEqual(len(self.get(f'{BASE}proposals/', query).data), 0)
        self.get(f'{BASE}proposals/', {'model_type': 'nope'}, expected_code=404)


class SwitchTests(PluginTestCase):
    """Master switch, feature switch and budget cap."""

    def test_feature_switch_hides_the_feature(self):
        self.plugin.set_setting('FEATURE_PART_DESCRIPTION', False)
        self.start_job(expected_code=404)
        feature = self.get(f'{BASE}status/').data['features'][0]
        self.assertFalse(feature['enabled'])

    def test_master_switch_turns_everything_off(self):
        proposal = self.new_proposal()
        self.plugin.set_setting('AI_ENABLED', False)
        self.assertFalse(self.get(f'{BASE}status/').data['enabled'])
        self.start_job(expected_code=404)
        self.approve(proposal, expected_code=404)
        self.get(f'{BASE}proposals/', {'model_type': 'part'}, expected_code=404)
        self.get(f'{BASE}usage/', expected_code=404)

    def test_budget_cap_stops_paid_calls(self):
        self.plugin.set_setting('BACKEND', 'anthropic')
        self.plugin.set_setting('API_KEY', 'sk-ant-not-a-real-key')
        self.plugin.set_setting('MONTHLY_BUDGET_USD', 1)
        AIUsageLog.objects.create(
            feature=FEATURE,
            backend='anthropic',
            llm_model='claude-opus-5-5',
            cost_usd=Decimal('1.5'),
        )
        response = self.start_job(expected_code=409)
        self.assertIn('budget', str(response.data).lower())
        # Refused before any job or model call was made.
        self.assertFalse(AIJob.objects.exists())
        self.assertTrue(self.get(f'{BASE}status/').data['budget_reached'])

    def test_budget_cap_does_not_block_the_free_mock(self):
        self.plugin.set_setting('MONTHLY_BUDGET_USD', 1)
        AIUsageLog.objects.create(
            feature=FEATURE, backend='anthropic', llm_model='claude-opus-5-5', cost_usd=Decimal('5')
        )
        self.assertEqual(self.start_job().data['status'], 'done')


class UsageTests(PluginTestCase):
    """GET usage/."""

    def log(self, when=None, **fields):
        """One call in the usage log, made at ``when`` (now when nothing is given)."""
        row = AIUsageLog.objects.create(
            **{
                'feature': FEATURE,
                'backend': 'anthropic',
                'llm_model': 'claude-opus-5-5',
                **fields,
            }
        )
        if when is not None:
            AIUsageLog.objects.filter(pk=row.pk).update(created=when)
        return row

    def usage(self, **params):
        return self.get(f'{BASE}usage/', params).data

    def test_usage_summary(self):
        self.start_job()
        data = self.usage()
        self.assertEqual(data['totals']['calls'], 1)
        self.assertEqual(data['totals']['failed'], 0)
        self.assertEqual(data['by_feature'][0]['feature'], FEATURE)
        self.assertEqual(Decimal(str(data['budget']['spent_usd'])), Decimal(0))
        self.assertTrue(data['is_current'])
        self.assertEqual(data['month_key'], usage.month_key(usage.month_start()))
        self.assertEqual(data['months'], [data['month_key']])

    def test_usage_is_for_staff(self):
        self.user.is_staff = False
        self.user.save()
        self.get(f'{BASE}usage/', expected_code=403)

    def test_a_month_without_calls(self):
        data = self.usage()
        self.assertEqual(data['totals']['calls'], 0)
        self.assertIsNone(data['totals']['cached_share'])
        self.assertEqual(data['by_feature'], [])
        self.assertEqual(data['outcomes'], [])
        self.assertTrue(all(day['calls'] == 0 for day in data['by_day']))

    def test_a_feature_is_named_as_people_see_it(self):
        self.log()
        self.log(feature='chat')
        self.log(feature='order_status_salesorder')
        self.log(feature='gone_since')
        titles = {row['feature']: row['title'] for row in self.usage()['by_feature']}
        # A feature of a page has its own name. One on a panel says which record.
        self.assertEqual(titles['chat'], features.get('chat').title)
        self.assertEqual(titles[FEATURE], f'{features.get(FEATURE).title} (part)')
        self.assertEqual(titles['order_status_salesorder'], 'Where it stands (sales order)')
        # A feature that no longer exists keeps its key.
        self.assertEqual(titles['gone_since'], 'gone_since')

    def test_what_costs_most_comes_first(self):
        self.log(feature='chat', cost_usd=Decimal('0.50'))
        self.log(feature='stock_question', cost_usd=Decimal('2.00'))
        for _ in range(3):
            self.log(feature=FEATURE, cost_usd=Decimal('0.10'))
        rows = self.usage()['by_feature']
        self.assertEqual([row['feature'] for row in rows], ['stock_question', 'chat', FEATURE])
        self.assertEqual(rows[2]['calls'], 3)
        self.assertEqual(Decimal(str(rows[2]['cost_usd'])), Decimal('0.30'))

    def test_the_part_of_the_input_that_came_from_the_cache(self):
        self.log(input_tokens=100, cache_write_tokens=100, cache_read_tokens=0)
        self.log(input_tokens=100, cache_write_tokens=0, cache_read_tokens=300)
        totals = self.usage()['totals']
        self.assertEqual(totals['cached_share'], 0.5)
        self.assertEqual(totals['cache_read_tokens'], 300)
        self.assertEqual(totals['cache_write_tokens'], 100)

    def test_how_the_calls_ended(self):
        self.log()
        self.log()
        self.log(outcome='refused')
        self.log(outcome='truncated', feature='chat')
        self.log(outcome='something_new')
        data = self.usage()
        self.assertEqual(data['totals']['failed'], 3)
        self.assertEqual(data['outcomes'][0], {'outcome': 'ok', 'label': 'Answered', 'calls': 2})
        labels = {row['outcome']: row['label'] for row in data['outcomes']}
        self.assertEqual(labels['refused'], 'Declined by the model')
        self.assertEqual(labels['truncated'], 'Cut off before the end')
        self.assertEqual(labels['something_new'], 'Something new')
        failed = {row['feature']: row['failed'] for row in data['by_feature']}
        self.assertEqual(failed, {FEATURE: 2, 'chat': 1})

    def test_a_call_without_a_price_is_counted(self):
        self.log(cost_usd=None)
        self.log(cost_usd=Decimal('0.25'))
        totals = self.usage()['totals']
        self.assertEqual(totals['unpriced'], 1)
        self.assertEqual(Decimal(str(totals['cost_usd'])), Decimal('0.25'))

    def test_every_day_of_the_month_so_far(self):
        start = usage.month_start()
        today = timezone.now()
        self.log(cost_usd=Decimal('0.40'))
        self.log(cost_usd=Decimal('0.10'))
        days = self.usage()['by_day']
        self.assertEqual(days[0]['day'], start.date().isoformat())
        self.assertEqual(days[-1]['day'], today.date().isoformat())
        self.assertEqual(len(days), today.day)
        self.assertEqual(days[-1]['calls'], 2)
        self.assertEqual(Decimal(str(days[-1]['cost_usd'])), Decimal('0.50'))
        self.assertTrue(all(day['calls'] == 0 for day in days[:-1]))

    def test_an_earlier_month(self):
        self.plugin.set_setting('MONTHLY_BUDGET_USD', 10)
        start = usage.month_start()
        before = start - timedelta(days=3)
        self.log(when=before, cost_usd=Decimal('4.00'))
        self.log(cost_usd=Decimal('1.00'))

        now = self.usage()
        self.assertEqual(now['totals']['calls'], 1)
        self.assertEqual(now['months'], [usage.month_key(start), usage.month_key(before)])

        then = self.usage(month=usage.month_key(before))
        self.assertFalse(then['is_current'])
        self.assertEqual(then['totals']['calls'], 1)
        self.assertEqual(Decimal(str(then['totals']['cost_usd'])), Decimal('4.00'))
        # The whole month, to its last day.
        self.assertEqual(then['by_day'][-1]['day'], (start - timedelta(days=1)).date().isoformat())
        self.assertEqual(then['by_day'][0]['day'], usage.month_start(before).date().isoformat())
        self.assertEqual(sum(day['calls'] for day in then['by_day']), 1)
        # The budget is the one that stops calls: that of the current month.
        self.assertEqual(Decimal(str(then['budget']['spent_usd'])), Decimal('1.00'))
        self.assertFalse(then['budget']['reached'])

    def test_a_month_that_cannot_be_shown(self):
        ahead = usage.next_month(usage.month_start())
        for month in ('2026-13', '2026-00', 'last month', '26-01', usage.month_key(ahead)):
            with self.subTest(month=month):
                response = self.get(f'{BASE}usage/', {'month': month}, expected_code=400)
                self.assertIn('month', response.data)

    def test_the_budget_of_the_month(self):
        self.plugin.set_setting('MONTHLY_BUDGET_USD', 2)
        self.log(cost_usd=Decimal('1.50'))
        budget = self.usage()['budget']
        self.assertEqual(Decimal(str(budget['cap_usd'])), Decimal(2))
        self.assertEqual(Decimal(str(budget['spent_usd'])), Decimal('1.50'))
        self.assertFalse(budget['reached'])
        self.log(cost_usd=Decimal('0.50'))
        self.assertTrue(self.usage()['budget']['reached'])


class InterfaceTests(PluginTestCase):
    """The hooks that add the panel and the dashboard item."""

    def request(self):
        request = RequestFactory().get('/')
        request.user = self.user
        return request

    def panels(self, target='part'):
        context = {'target_model': target, 'target_id': self.part.pk}
        return self.plugin.get_ui_panels(self.request(), context)

    def test_panel_is_offered_on_part_pages(self):
        panels = self.panels()
        self.assertEqual(len(panels), 1)
        self.assertIn('Panel', panels[0]['source'])
        self.assertTrue(panels[0]['context']['features'][0]['can_run'])

    def test_panel_is_not_offered_elsewhere(self):
        self.assertEqual(self.panels('stockitem'), [])
        self.assertEqual(self.panels(None), [])

    def test_view_only_user_gets_a_read_only_panel(self):
        self.only_roles('part.view')
        self.assertFalse(self.panels()[0]['context']['features'][0]['can_run'])

    def test_no_panel_without_part_access_or_when_switched_off(self):
        self.only_roles()
        self.assertEqual(self.panels(), [])
        self.only_roles('part.view')
        self.plugin.set_setting('AI_ENABLED', False)
        self.assertEqual(self.panels(), [])
        self.assertEqual(self.plugin.get_ui_dashboard_items(self.request(), {}), [])

    def test_dashboard_item(self):
        items = self.plugin.get_ui_dashboard_items(self.request(), {})
        self.assertEqual(items[0]['key'], 'inventree-ai-dashboard')
