"""API tests. They run inside InvenTree's test runner, always on the mock backend.

No test here needs an API key or the network.
"""

from decimal import Decimal
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import RequestFactory
from InvenTree.unit_test import InvenTreeAPITestCase
from part.models import Part, PartCategory
from plugin import registry

from inventree_ai import jobs
from inventree_ai.models import AIJob, AIProposal, AIUsageLog

try:
    from audit.models import AuditLogEntry
except ImportError:  # InvenTree versions without the audit log
    AuditLogEntry = None

BASE = '/plugin/inventree-ai/'
FEATURE = 'part_description'

_urls_registered = False


def activate_plugin():
    """Switch the plugin on for the current test.

    Plugins start inactive in a fresh test database, and InvenTree only serves
    the URLs of active plugins. The first call reloads the registry so the
    URLs get registered (slow, about a minute). That part lives in memory, so
    later tests only need to set the flag again after their rollback.
    """
    global _urls_registered
    plugin_config = registry.get_plugin_config('inventree-ai')
    plugin_config.active = True
    plugin_config.save(no_reload=True)
    if not _urls_registered:
        registry.reload_plugins(full_reload=True, force_reload=True)
        _urls_registered = True


class PluginTestCase(InvenTreeAPITestCase):
    """A part to work on, a user who may change parts, and the mock backend."""

    roles = ['part.view', 'part.change']

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.category = PartCategory.objects.create(name='Resistors', description='Resistors')
        cls.part = Part.objects.create(
            name='R_10K_0805_1%',
            description='10K resistor',
            category=cls.category,
            component=True,
        )

    def setUp(self):
        super().setUp()
        self.ensurePluginsLoaded()
        activate_plugin()
        self.plugin = registry.get_plugin('inventree-ai')
        self.assertIsNotNone(self.plugin, 'the plugin is not active in this test run')
        for key, value in {
            'AI_ENABLED': True,
            'BACKEND': 'mock',
            'API_KEY': '',
            'MONTHLY_BUDGET_USD': 0,
            'FEATURE_PART_DESCRIPTION': True,
        }.items():
            self.plugin.set_setting(key, value)

    def start_job(self, expected_code=201, **overrides):
        data = {'feature': FEATURE, 'model_id': self.part.pk, **overrides}
        return self.post(f'{BASE}jobs/', data, expected_code=expected_code, format='json')

    def new_proposal(self) -> AIProposal:
        response = self.start_job()
        self.assertEqual(response.data['status'], 'done', response.data)
        return AIProposal.objects.get(pk=response.data['result']['proposal'])

    def approve(self, proposal, data=None, expected_code=200):
        url = f'{BASE}proposals/{proposal.pk}/approve/'
        return self.post(url, data or {}, expected_code=expected_code, format='json')

    def reject(self, proposal, expected_code=200):
        url = f'{BASE}proposals/{proposal.pk}/reject/'
        return self.post(url, {}, expected_code=expected_code, format='json')

    def only_roles(self, *roles):
        self.clearRoles()
        for role in roles:
            self.assignRole(role=role)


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
        data = self.approve(proposal, {'payload': edited}).data
        self.assertEqual(data['applied'], edited)
        self.part.refresh_from_db()
        self.assertEqual(self.part.description, 'Thick film resistor 10 kOhm')
        # Keywords were left out of the edit, so they stay as they were.
        self.assertFalse(self.part.keywords)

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
        self.approve(proposal, {'payload': {'name': 'Hacked'}}, expected_code=400)
        self.approve(proposal, {'payload': {'description': 'x' * 251}}, expected_code=400)
        self.approve(proposal, {'payload': {'description': 5}}, expected_code=400)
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

    def test_usage_summary(self):
        self.start_job()
        data = self.get(f'{BASE}usage/').data
        self.assertEqual(data['totals']['calls'], 1)
        self.assertEqual(data['by_feature'][0]['feature'], FEATURE)
        self.assertEqual(Decimal(str(data['budget']['spent_usd'])), Decimal(0))

    def test_usage_is_for_staff(self):
        self.user.is_staff = False
        self.user.save()
        self.get(f'{BASE}usage/', expected_code=403)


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
