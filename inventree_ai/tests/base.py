"""Shared set-up for the tests that run inside InvenTree."""

from InvenTree.unit_test import InvenTreeAPITestCase
from part.models import Part, PartCategory
from plugin import registry

from inventree_ai.models import AIProposal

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
