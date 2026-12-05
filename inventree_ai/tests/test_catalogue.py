"""Tests for the catalogue features (category, parameters, duplicates, alternatives, search).

They run inside InvenTree's test runner, always on the mock backend.
"""

from common.models import Parameter, ParameterTemplate
from django.contrib.contenttypes.models import ContentType
from django.test import RequestFactory
from InvenTree.unit_test import InvenTreeAPITestCase
from part.models import Part, PartCategory, PartCategoryParameterTemplate, PartRelated
from plugin import registry

from inventree_ai import index
from inventree_ai.features import part_category, part_duplicates, part_parameters
from inventree_ai.models import AIEmbedding, AIJob, AIProposal, AIUsageLog

from .base import BASE, activate_plugin


class CatalogueTestCase(InvenTreeAPITestCase):
    """A small catalogue: resistors with parameters, a capacitor, a screw."""

    roles = ['part.view', 'part.change']

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        electronics = PartCategory.objects.create(name='Electronics', structural=True)
        cls.resistors = PartCategory.objects.create(
            name='Resistors', parent=electronics, default_keywords='passive resistor'
        )
        cls.capacitors = PartCategory.objects.create(name='Capacitors', parent=electronics)
        cls.fasteners = PartCategory.objects.create(name='Fasteners')

        cls.resistance = ParameterTemplate.objects.create(name='Resistance', units='ohm')
        cls.package = ParameterTemplate.objects.create(name='Package')
        cls.tolerance = ParameterTemplate.objects.create(name='Tolerance', units='percent')
        cls.colour = ParameterTemplate.objects.create(name='Color', choices='Red, Blue')
        PartCategoryParameterTemplate.objects.create(
            category=cls.resistors, template=cls.resistance
        )
        PartCategoryParameterTemplate.objects.create(
            category=cls.resistors, template=cls.package, default_value='0805'
        )

        cls.part = cls.resistor('R_10K_0805_1%', '10kohm', '0805', '1')
        cls.loose = cls.resistor('R_10K_0805_5%', '10kohm', '0805', '5')
        cls.small = cls.resistor('R_10K_0603_1%', '10kohm', '0603', '1')
        cls.other_value = cls.resistor('R_22K_0805_1%', '22kohm', '0805', '1')
        cls.twin = cls.resistor('RC0805FR-0710KL', '10kohm', '0805', '1', 'Yageo 10K resistor')
        # The same item entered a second time, with no parameters yet.
        cls.duplicate = Part.objects.create(
            name='R 10K 0805 1%', description='10K resistor 0805', category=cls.resistors
        )
        cls.capacitor = Part.objects.create(
            name='C_100nF_0603', description='Ceramic capacitor 100nF', category=cls.capacitors
        )
        cls.screw = Part.objects.create(
            name='M3x10 SHCS', description='Socket head cap screw', category=cls.fasteners
        )

    @classmethod
    def resistor(cls, name, resistance, package, tolerance, description=''):
        part = Part.objects.create(
            name=name,
            description=description or f'{name.split("_")[1]} resistor in {package} package',
            category=cls.resistors,
            component=True,
        )
        cls.set_parameter(part, cls.resistance, resistance)
        cls.set_parameter(part, cls.package, package)
        cls.set_parameter(part, cls.tolerance, tolerance)
        return part

    @staticmethod
    def set_parameter(part, template, value):
        Parameter.objects.create(
            template=template,
            model_type=ContentType.objects.get_for_model(Part),
            model_id=part.pk,
            data=value,
        )

    def setUp(self):
        super().setUp()
        self.ensurePluginsLoaded()
        activate_plugin()
        self.plugin = registry.get_plugin('inventree-ai')
        self.assertIsNotNone(self.plugin, 'the plugin is not active in this test run')
        for key, value in {'AI_ENABLED': True, 'BACKEND': 'mock', 'API_KEY': ''}.items():
            self.plugin.set_setting(key, value)

    def run_feature(self, feature, part=None, expected_code=201, **extra):
        data = {'feature': feature, **extra}
        if part is not None:
            data['model_id'] = part.pk
        response = self.post(f'{BASE}jobs/', data, expected_code=expected_code, format='json')
        if expected_code == 201:
            self.assertEqual(response.data['status'], 'done', response.data)
        return response.data

    def approve(self, proposal_id, data=None, expected_code=200):
        url = f'{BASE}proposals/{proposal_id}/approve/'
        return self.post(url, data or {}, expected_code=expected_code, format='json')

    def only_roles(self, *roles):
        self.clearRoles()
        for role in roles:
            self.assignRole(role=role)


class CategoryTests(CatalogueTestCase):
    """Feature 2: the category a part belongs in."""

    def setUp(self):
        super().setUp()
        self.misfiled = Part.objects.create(
            name='R_47K_0805_5%',
            description='47K resistor in 0805 package',
            category=self.fasteners,
        )

    def test_a_misfiled_part_gets_a_category_proposal(self):
        job = self.run_feature('part_category', self.misfiled)
        proposal = job['proposals'][0]
        self.assertEqual(proposal['kind'], 'part.update')
        self.assertEqual(proposal['payload'], {'category': self.resistors.pk})
        row = proposal['rows'][0]
        self.assertEqual(row['key'], 'category')
        self.assertEqual(row['current'], 'Fasteners')
        self.assertEqual(row['proposed'], 'Electronics/Resistors')
        self.assertFalse(row['editable'])

    def test_approving_moves_the_part(self):
        job = self.run_feature('part_category', self.misfiled)
        self.approve(job['result']['proposal'])
        self.misfiled.refresh_from_db()
        self.assertEqual(self.misfiled.category, self.resistors)

    def test_a_category_cannot_be_typed_in_by_hand(self):
        job = self.run_feature('part_category', self.misfiled)
        edit = {'values': {'category': str(self.capacitors.pk)}}
        self.approve(job['result']['proposal'], edit, expected_code=400)
        self.misfiled.refresh_from_db()
        self.assertEqual(self.misfiled.category, self.fasteners)

    def test_nothing_is_proposed_when_the_category_already_fits(self):
        job = self.run_feature('part_category', self.part)
        self.assertIsNone(job['result']['proposal'])
        self.assertIn('already fits', job['result']['message'])
        self.assertFalse(AIProposal.objects.exists())

    def test_nothing_is_proposed_when_no_category_fits(self):
        gadget = Part.objects.create(name='Gadget', description='A thing', category=self.fasteners)
        job = self.run_feature('part_category', gadget)
        self.assertIsNone(job['result']['proposal'])
        self.assertIn('No category fits', job['result']['message'])

    def test_structural_categories_are_not_offered(self):
        offered = part_category.candidates(self.misfiled)
        paths = [entry['path'] for entry in offered]
        self.assertNotIn('Electronics', paths)
        self.assertIn('Electronics/Resistors', paths)
        resistors = next(entry for entry in offered if entry['path'] == 'Electronics/Resistors')
        self.assertEqual(resistors['usual_parameters'], ['Package', 'Resistance'])
        self.assertEqual(len(resistors['examples']), 3)


class ParameterTests(CatalogueTestCase):
    """Feature 3: values for parameters a part does not have yet."""

    def setUp(self):
        super().setUp()
        self.bare = Part.objects.create(
            name='R_33K_0603_1%',
            description='33K resistor in 0603 package',
            category=self.resistors,
        )

    def proposal(self):
        job = self.run_feature('part_parameters', self.bare)
        return job['proposals'][0]

    def copy_category_parameters(self, part):
        # What InvenTree does when a part is created through its API. The
        # category is read again because the tree positions of the class-level
        # object are out of date.
        part.copy_category_parameters(PartCategory.objects.get(pk=part.category_id))

    def values(self, part=None):
        part = part or self.bare
        return {p.template.name: p.data for p in part.parameters_list.all()}

    def test_values_are_read_from_the_name(self):
        proposal = self.proposal()
        self.assertEqual(proposal['kind'], 'part.parameters')
        rows = {row['label']: row for row in proposal['rows']}
        self.assertEqual(rows['Resistance (ohm)']['proposed'], '33kohm')
        self.assertEqual(rows['Package']['proposed'], '0603')
        self.assertEqual(rows['Tolerance (percent)']['proposed'], '1')
        self.assertTrue(rows['Package']['editable'])
        self.assertIn('0603', rows['Package']['note'])
        # The colour template is used by no sibling part, so it is not offered.
        self.assertNotIn('Color', rows)

    def test_approving_creates_the_parameters_as_the_approver(self):
        self.approve(self.proposal()['pk'])
        self.assertEqual(
            self.values(), {'Resistance': '33kohm', 'Package': '0603', 'Tolerance': '1'}
        )
        parameter = self.bare.parameters_list.get(template=self.resistance)
        self.assertEqual(parameter.updated_by, self.user)

    def test_rows_can_be_edited_and_left_out(self):
        proposal = self.proposal()
        data = {
            'values': {f'p{self.package.pk}': '0402'},
            'skip': [f'p{self.tolerance.pk}'],
        }
        applied = self.approve(proposal['pk'], data).data['applied']
        self.assertEqual(len(applied['parameters']), 2)
        self.assertEqual(self.values(), {'Resistance': '33kohm', 'Package': '0402'})

    def test_a_value_inventree_cannot_read_saves_nothing(self):
        proposal = self.proposal()
        data = {'values': {f'p{self.resistance.pk}': 'about thirty'}}
        response = self.approve(proposal['pk'], data, expected_code=400)
        self.assertIn('Resistance (ohm)', response.data)
        self.assertEqual(self.values(), {})
        self.assertEqual(AIProposal.objects.get(pk=proposal['pk']).status, 'pending')

    def test_a_parameter_set_in_the_meantime_is_not_overwritten(self):
        proposal = self.proposal()
        self.set_parameter(self.bare, self.package, '1206')
        self.approve(proposal['pk'], expected_code=400)
        self.assertEqual(self.values(), {'Package': '1206'})
        self.approve(proposal['pk'], {'skip': [f'p{self.package.pk}']})
        self.assertEqual(self.values()['Package'], '1206')
        self.assertEqual(self.values()['Resistance'], '33kohm')

    def test_empty_and_default_parameters_are_filled(self):
        # InvenTree gives a new part the parameters of its category: empty, or
        # with the category's default value.
        fresh = Part.objects.create(
            name='R_68K_0603_1%',
            description='68K resistor in 0603 package',
            category=self.resistors,
        )
        self.copy_category_parameters(fresh)
        self.assertEqual(self.values(fresh), {'Resistance': '', 'Package': '0805'})

        proposal = self.run_feature('part_parameters', fresh)['proposals'][0]
        rows = {row['label']: row for row in proposal['rows']}
        self.assertEqual(rows['Package']['current'], '0805')
        self.assertEqual(rows['Package']['proposed'], '0603')
        self.assertEqual(rows['Resistance (ohm)']['current'], '')
        self.assertEqual(rows['Resistance (ohm)']['proposed'], '68kohm')

        self.approve(proposal['pk'])
        self.assertEqual(
            self.values(fresh), {'Resistance': '68kohm', 'Package': '0603', 'Tolerance': '1'}
        )
        self.assertEqual(fresh.parameters_list.count(), 3)

    def test_a_default_that_is_right_is_left_alone(self):
        fresh = Part.objects.create(
            name='R_68K_0805_1%',
            description='68K resistor in 0805 package',
            category=self.resistors,
        )
        self.copy_category_parameters(fresh)
        proposal = self.run_feature('part_parameters', fresh)['proposals'][0]
        self.assertNotIn('Package', [row['label'] for row in proposal['rows']])

    def test_unknown_rows_are_refused(self):
        proposal = self.proposal()
        self.approve(proposal['pk'], {'values': {'p999999': 'x'}}, expected_code=400)
        self.approve(proposal['pk'], {'skip': ['description']}, expected_code=400)

    def test_nothing_to_do_when_every_parameter_is_set(self):
        # Every relevant parameter has a value that is not just the category default.
        job = self.run_feature('part_parameters', self.small)
        self.assertIsNone(job['result']['proposal'])
        # No relevant template is open, so the model is not even asked.
        self.assertFalse(AIUsageLog.objects.exists())

    def test_only_relevant_templates_are_offered_with_examples(self):
        offered = {t.name: t for t in part_parameters.open_templates(self.bare)}
        self.assertEqual(set(offered), {'Resistance', 'Package', 'Tolerance'})
        self.assertIn('10kohm', offered['Resistance'].examples)

    def test_values_that_are_not_a_listed_choice_are_dropped(self):
        self.assertEqual(part_parameters._normalise(self.colour, 'red'), 'Red')
        self.assertEqual(part_parameters._normalise(self.colour, 'Green'), '')


class DuplicateTests(CatalogueTestCase):
    """Feature 4: the same item entered twice."""

    def test_the_twin_is_found_and_a_link_is_proposed(self):
        job = self.run_feature('part_duplicates', self.part)
        matches = {match['part_id']: match for match in job['result']['matches']}
        self.assertEqual(matches[self.duplicate.pk]['verdict'], 'duplicate')
        self.assertEqual(matches[self.loose.pk]['verdict'], 'variant')
        self.assertNotIn(self.screw.pk, matches)
        # Duplicates come first.
        self.assertEqual(job['result']['matches'][0]['part_id'], self.duplicate.pk)

        self.assertEqual(len(job['proposals']), 1)
        proposal = job['proposals'][0]
        self.assertEqual(proposal['kind'], 'part.relate')
        self.assertEqual(proposal['payload']['part'], self.duplicate.pk)
        self.assertEqual(proposal['rows'][0]['proposed'], 'R 10K 0805 1%')
        self.assertEqual(matches[self.duplicate.pk]['proposal'], proposal['pk'])

    def test_approving_links_the_two_parts(self):
        job = self.run_feature('part_duplicates', self.part)
        self.approve(job['proposals'][0]['pk'], {'values': {'note': 'Merge these two'}})
        relation = PartRelated.objects.get(part_1=self.part, part_2=self.duplicate)
        self.assertEqual(relation.note, 'Merge these two')

        again = self.run_feature('part_duplicates', self.part)
        match = next(m for m in again['result']['matches'] if m['part_id'] == self.duplicate.pk)
        self.assertTrue(match['linked'])
        self.assertEqual(again['proposals'], [])

    def test_a_link_that_exists_by_now_is_refused(self):
        job = self.run_feature('part_duplicates', self.part)
        PartRelated.objects.create(part_1=self.duplicate, part_2=self.part)
        self.approve(job['proposals'][0]['pk'], expected_code=400)

    def test_a_second_check_replaces_the_open_proposal(self):
        first = self.run_feature('part_duplicates', self.part)['proposals'][0]['pk']
        second = self.run_feature('part_duplicates', self.part)['proposals'][0]['pk']
        self.assertEqual(AIProposal.objects.get(pk=first).status, 'superseded')
        self.assertEqual(AIProposal.objects.get(pk=second).status, 'pending')

    def test_a_new_check_retires_proposals_that_no_longer_apply(self):
        first = self.run_feature('part_duplicates', self.part)['proposals'][0]['pk']
        # The duplicate is cleaned up by hand before anyone decided.
        Part.objects.filter(pk=self.duplicate.pk).delete()
        again = self.run_feature('part_duplicates', self.part)
        self.assertEqual(again['proposals'], [])
        self.assertEqual(AIProposal.objects.get(pk=first).status, 'superseded')

    def test_a_bare_twin_is_shortlisted_by_its_name(self):
        # Well-described siblings must not push a bare duplicate off the list.
        for value in ('11', '12', '13', '15', '16', '18', '20', '24', '27'):
            self.resistor(f'R_{value}K_0805_1%', f'{value}kohm', '0805', '1')
        chosen = [pk for pk, _score in part_duplicates.shortlist(self.part)]
        self.assertIn(self.duplicate.pk, chosen)
        self.assertLessEqual(len(chosen), part_duplicates.MAX_CANDIDATES)

    def test_no_model_call_when_nothing_is_similar(self):
        job = self.run_feature('part_duplicates', self.screw)
        self.assertEqual(job['result']['matches'], [])
        self.assertFalse(AIUsageLog.objects.exists())

    def test_view_only_user_cannot_run_it(self):
        self.only_roles('part.view')
        self.run_feature('part_duplicates', self.part, expected_code=403)


class AlternativeTests(CatalogueTestCase):
    """Feature 5: parts that could replace a part."""

    def test_candidates_are_graded_by_their_parameters(self):
        job = self.run_feature('part_alternatives', self.part)
        matches = {match['part_id']: match for match in job['result']['matches']}
        self.assertEqual(matches[self.twin.pk]['verdict'], 'drop-in')
        self.assertEqual(matches[self.loose.pk]['verdict'], 'close')
        self.assertEqual(matches[self.small.pk]['verdict'], 'partial')
        # Another resistance is no replacement: counted, not listed.
        self.assertNotIn(self.other_value.pk, matches)
        self.assertGreaterEqual(job['result']['ruled_out'], 1)
        # Other categories are never candidates.
        self.assertNotIn(self.capacitor.pk, matches)
        self.assertEqual(job['result']['matches'][0]['part_id'], self.twin.pk)
        self.assertIn('in_stock', matches[self.twin.pk])

    def test_only_drop_in_parts_get_a_link_proposal(self):
        job = self.run_feature('part_alternatives', self.part)
        self.assertEqual(len(job['proposals']), 1)
        proposal = job['proposals'][0]
        self.assertEqual(proposal['payload']['part'], self.twin.pk)
        self.assertTrue(proposal['payload']['note'].startswith('Alternative part.'))
        self.approve(proposal['pk'])
        self.assertTrue(PartRelated.objects.filter(part_1=self.part, part_2=self.twin).exists())

    def test_inactive_parts_are_not_offered(self):
        Part.objects.filter(pk=self.twin.pk).update(active=False)
        job = self.run_feature('part_alternatives', self.part)
        self.assertNotIn(self.twin.pk, [match['part_id'] for match in job['result']['matches']])

    def test_a_part_alone_in_its_category_has_no_alternatives(self):
        job = self.run_feature('part_alternatives', self.screw)
        self.assertEqual(job['result']['matches'], [])
        self.assertFalse(AIUsageLog.objects.exists())


class SearchTests(CatalogueTestCase):
    """Feature 6: search in plain words."""

    def search(self, query, expected_code=201):
        return self.run_feature('part_search', expected_code=expected_code, params={'query': query})

    def test_search_finds_parts_and_says_why(self):
        job = self.search('10k resistors 0805')
        self.assertIsNone(job['model_id'])
        result = job['result']
        self.assertEqual(result['query'], '10k resistors 0805')
        self.assertIn('10k', result['interpretation'])
        found = [hit['part_id'] for hit in result['results']]
        self.assertIn(self.part.pk, found)
        self.assertNotIn(self.screw.pk, found)
        self.assertNotIn(self.capacitor.pk, found)
        first = result['results'][0]
        self.assertIn('Matches', first['reason'])
        self.assertEqual(first['category'], 'Electronics/Resistors')
        self.assertLessEqual(len(found), 10)

    def test_search_understands_short_forms(self):
        found = [hit['part_id'] for hit in self.search('cap 100 nF')['result']['results']]
        self.assertEqual(found, [self.capacitor.pk])

    def test_no_model_call_when_nothing_matches(self):
        result = self.search('zzzqqq xyzzy')['result']
        self.assertEqual(result['results'], [])
        self.assertIn('message', result)
        self.assertFalse(AIUsageLog.objects.exists())

    def test_weak_matches_are_dropped_by_the_ranking(self):
        result = self.search('zzzqqq flux capacitor')['result']
        self.assertEqual(result['results'], [])
        self.assertIn('none really matches', result['message'])

    def test_the_query_is_checked(self):
        self.search('', expected_code=400)
        self.search('x' * 201, expected_code=400)
        self.run_feature('part_search', expected_code=400, params={})

    def test_view_only_users_can_search(self):
        self.only_roles('part.view')
        self.assertTrue(self.search('10k resistor')['result']['results'])

    def test_users_without_part_access_cannot_search(self):
        self.only_roles()
        self.search('10k resistor', expected_code=403)

    def test_the_switch_turns_search_off(self):
        self.plugin.set_setting('FEATURE_PART_SEARCH', False)
        self.search('10k resistor', expected_code=404)

    def test_a_record_feature_needs_a_record(self):
        self.run_feature('part_duplicates', expected_code=400)
        self.assertFalse(AIJob.objects.exists())


class IndexTests(CatalogueTestCase):
    """The text index behind duplicates, alternatives and search."""

    def test_sync_writes_each_part_once(self):
        self.assertEqual(index.sync_parts(force=True), Part.objects.count())
        self.assertEqual(AIEmbedding.objects.count(), Part.objects.count())
        self.assertEqual(index.sync_parts(force=True), 0)

    def test_sync_follows_edits_and_deletes(self):
        index.sync_parts(force=True)
        Part.objects.filter(pk=self.screw.pk).update(description='Socket head cap screw, steel')
        Part.objects.filter(pk=self.capacitor.pk).delete()
        self.assertEqual(index.sync_parts(force=True), 1)
        self.assertFalse(AIEmbedding.objects.filter(model_id=self.capacitor.pk).exists())

    def test_a_new_part_is_seen_without_waiting(self):
        index.sync_parts()
        fresh = Part.objects.create(name='Flux capacitor', description='Time travel part')
        index.sync_parts()
        self.assertTrue(AIEmbedding.objects.filter(model_id=fresh.pk).exists())


class CatalogueInterfaceTests(CatalogueTestCase):
    """Panel features, the navigation entry and the search page."""

    def request(self):
        request = RequestFactory().get('/')
        request.user = self.user
        return request

    def test_the_part_panel_lists_every_part_feature(self):
        context = {'target_model': 'part', 'target_id': self.part.pk}
        features = self.plugin.get_ui_panels(self.request(), context)[0]['context']['features']
        self.assertEqual(
            [feature['key'] for feature in features],
            [
                'part_description',
                'part_category',
                'part_parameters',
                'part_datasheet',
                'part_duplicates',
                'part_alternatives',
                'stock_location',
                'history_part',
            ],
        )
        views = {feature['key']: feature['view'] for feature in features}
        self.assertEqual(views['part_category'], 'proposal')
        self.assertEqual(views['part_duplicates'], 'matches')

    def test_a_switched_off_feature_leaves_the_panel(self):
        self.plugin.set_setting('FEATURE_PART_DUPLICATES', False)
        context = {'target_model': 'part', 'target_id': self.part.pk}
        features = self.plugin.get_ui_panels(self.request(), context)[0]['context']['features']
        self.assertNotIn('part_duplicates', [feature['key'] for feature in features])

    def test_search_page_and_navigation(self):
        routes = self.plugin.get_ui_routes(self.request(), {})
        self.assertEqual(routes[0]['key'], 'inventree-ai-search')
        self.assertEqual(routes[0]['options'], {'path': 'search'})
        self.assertIn('Search', routes[0]['source'])
        items = self.plugin.get_ui_navigation_items(self.request(), {})
        self.assertEqual(items[0]['options']['url'], 'plugin/inventree-ai/search')

    def test_search_page_is_hidden_without_part_access_or_when_off(self):
        self.only_roles()
        self.assertEqual(self.plugin.get_ui_routes(self.request(), {}), [])
        self.assertEqual(self.plugin.get_ui_navigation_items(self.request(), {}), [])
        self.only_roles('part.view')
        # The page holds the search and the photo look-up. It goes when both are off.
        self.plugin.set_setting('FEATURE_PART_SEARCH', False)
        self.plugin.set_setting('FEATURE_PART_PHOTO', False)
        paths = [r['options']['path'] for r in self.plugin.get_ui_routes(self.request(), {})]
        self.assertNotIn('search', paths)

    def test_status_lists_the_search_as_a_page_feature(self):
        features = {f['key']: f for f in self.get(f'{BASE}status/').data['features']}
        self.assertEqual(features['part_search']['view'], 'page')
        self.assertEqual(features['part_search']['model_type'], '')
        self.assertTrue(features['part_search']['can_run'])
