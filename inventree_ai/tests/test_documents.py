"""Tests for the features that read a file (data sheet, photo of a label, BOM import).

They run inside InvenTree's test runner, always on the mock backend. The mock
knows the files in ``demo/`` by their hash, so those are the files used here.
"""

import io
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from common.models import Attachment, Parameter, ParameterTemplate
from company.models import Company, ManufacturerPart
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, override_settings
from django.utils import timezone
from importer.models import DataImportSession
from InvenTree.unit_test import InvenTreeAPITestCase
from part.models import BomItem, Part, PartCategory
from plugin import registry

from inventree_ai import compat, documents, files, proposals
from inventree_ai.llm import fixtures, gateway
from inventree_ai.models import AIDocument, AIJob, AIProposal, AIUsageLog

from .base import BASE, activate_plugin

DEMO = Path(__file__).resolve().parents[2] / 'demo'


def demo(name: str) -> bytes:
    return (DEMO / name).read_bytes()


def blank_pdf() -> bytes:
    """A valid one-page PDF the mock has never seen."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def plain_jpeg() -> bytes:
    """A photo the mock has never seen."""
    from PIL import Image

    out = io.BytesIO()
    Image.new('RGB', (320, 240), (90, 120, 200)).save(out, 'JPEG')
    return out.getvalue()


class FilesTestCase(InvenTreeAPITestCase):
    """Capacitors, a resistor and an assembly. Files go to a folder of their own."""

    roles = ['part.view', 'part.change', 'part.add']

    @classmethod
    def setUpClass(cls):
        # Uploads and attachments must not land in the real media folder.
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
        electronics = PartCategory.objects.create(name='Electronics', structural=True)
        cls.capacitors = PartCategory.objects.create(name='Capacitors', parent=electronics)
        cls.resistors = PartCategory.objects.create(name='Resistors', parent=electronics)

        cls.capacitance = ParameterTemplate.objects.create(name='Capacitance', units='F')
        cls.tolerance = ParameterTemplate.objects.create(name='Tolerance', units='percent')
        cls.voltage = ParameterTemplate.objects.create(name='Voltage', units='V')
        cls.package = ParameterTemplate.objects.create(name='Package')
        cls.dielectric = ParameterTemplate.objects.create(name='Temperature Coefficient')
        cls.colour = ParameterTemplate.objects.create(name='Color', choices='Red, Blue')

        cls.part = Part.objects.create(
            name='C_10uF_0805',
            description='Ceramic capacitor, 10uF in 0805 package',
            category=cls.capacitors,
            component=True,
        )
        cls.small = Part.objects.create(
            name='C_100nF_0603',
            description='Ceramic capacitor, 100nF in 0603 package',
            category=cls.capacitors,
            component=True,
        )
        cls.resistor = Part.objects.create(
            name='R_100K_0603_1%',
            description='100K resistor in 0603 package',
            category=cls.resistors,
            component=True,
        )
        cls.assembly = Part.objects.create(
            name='Widget Controller Board',
            description='Controller board of the widget',
            assembly=True,
        )

    def setUp(self):
        super().setUp()
        self.ensurePluginsLoaded()
        activate_plugin()
        self.plugin = registry.get_plugin('inventree-ai')
        self.assertIsNotNone(self.plugin, 'the plugin is not active in this test run')
        for key, value in {'AI_ENABLED': True, 'BACKEND': 'mock', 'API_KEY': ''}.items():
            self.plugin.set_setting(key, value)

    def upload(self, feature, name, data, expected_code=201, content_type=''):
        payload = {'feature': feature}
        if name is not None:
            payload['file'] = SimpleUploadedFile(name, data, content_type or None)
        response = self.post(
            f'{BASE}uploads/', payload, expected_code=expected_code, format='multipart'
        )
        return response.data

    def run_feature(self, feature, part=None, expected_code=201, done=True, **params):
        data = {'feature': feature, 'params': params}
        if part is not None:
            data['model_id'] = part.pk
        response = self.post(f'{BASE}jobs/', data, expected_code=expected_code, format='json')
        if expected_code == 201 and done:
            self.assertEqual(response.data['status'], 'done', response.data)
        return response.data

    def approve(self, proposal_id, data=None, expected_code=200):
        url = f'{BASE}proposals/{proposal_id}/approve/'
        return self.post(url, data or {}, expected_code=expected_code, format='json')

    def only_roles(self, *roles):
        self.clearRoles()
        for role in roles:
            self.assignRole(role=role)

    def attach(self, part, name, data):
        return Attachment.objects.create(
            model_type='part',
            model_id=part.pk,
            attachment=ContentFile(data, name=name),
            upload_user=self.user,
        )

    def panel_features(self, part):
        request = RequestFactory().get('/')
        request.user = self.user
        context = {'target_model': 'part', 'target_id': part.pk}
        panel = self.plugin.get_ui_panels(request, context)[0]
        return {feature['key']: feature for feature in panel['context']['features']}


class UploadTests(FilesTestCase):
    """The endpoint that takes a photo or a spreadsheet."""

    def test_a_photo_is_stored_for_the_person_who_sent_it(self):
        answer = self.upload('part_photo', 'label.jpg', demo('label-capacitor.jpg'))
        self.assertEqual(answer['kind'], 'photo')
        self.assertEqual(answer['name'], 'label.jpg')
        document = AIDocument.objects.get(pk=answer['pk'])
        self.assertEqual(document.user, self.user)
        self.assertEqual(document.content_type, 'image/jpeg')
        # The hash is that of the file as it was sent.
        self.assertEqual(document.sha256, fixtures.LABEL_CAPACITOR)
        self.assertEqual(files.sniff(documents.read(document)), 'image/jpeg')
        self.assertEqual(answer['size'], document.size)
        self.assertTrue(document.file.name.startswith('inventree_ai/uploads/'))
        # The name a person gave the file is not used on disk.
        self.assertNotIn('label', document.file.name)

    def test_a_spreadsheet_is_stored_as_it_is(self):
        data = demo('bom-messy.csv')
        answer = self.upload('part_bom_import', 'C:\\Users\\me\\bom messy.csv', data)
        self.assertEqual(answer['kind'], 'table')
        # Only the last part of a path is kept.
        self.assertEqual(answer['name'], 'bom messy.csv')
        self.assertEqual(documents.read(AIDocument.objects.get(pk=answer['pk'])), data)

    def test_files_of_the_wrong_type_are_refused(self):
        pdf = demo('datasheet-capacitor.pdf')
        answer = self.upload('part_photo', 'label.jpg', pdf, expected_code=400)
        self.assertIn('JPEG, PNG or WebP', str(answer['file']))
        answer = self.upload('part_photo', 'label.jpg', b'\xff\xd8\xff nothing', expected_code=400)
        self.assertIn('could not be opened', str(answer['file']))
        answer = self.upload('part_bom_import', 'bom.ods', b'Part,Qty\n', expected_code=400)
        self.assertIn('CSV, TSV or Excel', str(answer['file']))
        # A PDF that was renamed is still a PDF.
        answer = self.upload('part_bom_import', 'bom.csv', pdf, expected_code=400)
        self.assertIn('not a CSV', str(answer['file']))
        self.assertFalse(AIDocument.objects.exists())

    def test_a_file_over_the_limit_is_refused(self):
        with mock.patch.dict(documents.LIMITS, {AIDocument.Kind.TABLE: 10}):
            answer = self.upload(
                'part_bom_import', 'bom.csv', demo('bom-messy.csv'), expected_code=400
            )
        self.assertIn('The limit is', str(answer['file']))
        self.assertFalse(AIDocument.objects.exists())

    def test_the_file_and_a_feature_that_takes_one_are_needed(self):
        self.upload('part_photo', None, b'', expected_code=400)
        answer = self.upload('part_description', 'a.jpg', plain_jpeg(), expected_code=400)
        self.assertIn('does not take a file', str(answer['feature']))
        # A data sheet is an attachment of the part, not an upload.
        self.upload('part_datasheet', 'a.pdf', blank_pdf(), expected_code=400)
        self.upload('no_such_feature', 'a.jpg', plain_jpeg(), expected_code=404)

    def test_the_right_of_the_feature_is_needed(self):
        self.only_roles('part.view')
        self.upload('part_photo', 'a.jpg', plain_jpeg())
        self.upload('part_bom_import', 'bom.csv', b'Part,Qty\n', expected_code=403)
        self.only_roles()
        self.upload('part_photo', 'a.jpg', plain_jpeg(), expected_code=403)

    def test_a_switched_off_feature_takes_no_file(self):
        self.plugin.set_setting('FEATURE_PART_PHOTO', False)
        self.upload('part_photo', 'a.jpg', plain_jpeg(), expected_code=404)
        self.plugin.set_setting('AI_ENABLED', False)
        self.upload('part_bom_import', 'bom.csv', b'Part,Qty\n', expected_code=404)

    def test_uploads_nobody_came_back_for_are_removed(self):
        old = AIDocument.objects.get(pk=self.upload('part_photo', 'a.jpg', plain_jpeg())['pk'])
        path = old.file.name
        self.assertTrue(default_storage.exists(path))
        long_ago = timezone.now() - timedelta(days=documents.KEEP_DAYS + 1)
        AIDocument.objects.filter(pk=old.pk).update(created=long_ago)

        fresh = self.upload('part_photo', 'b.jpg', plain_jpeg())
        self.assertEqual(list(AIDocument.objects.values_list('pk', flat=True)), [fresh['pk']])
        self.assertFalse(default_storage.exists(path))

    def test_an_upload_can_only_be_used_by_its_owner_and_for_its_purpose(self):
        other = get_user_model().objects.create_user('someone-else', password='x')
        theirs = documents.accept(AIDocument.Kind.PHOTO, 'a.jpg', plain_jpeg(), other)
        answer = self.run_feature('part_photo', expected_code=400, document=theirs.pk)
        self.assertIn('Upload the file first', str(answer['document']))

        table = self.upload('part_bom_import', 'bom.csv', b'Part,Qty\nR1,2\n')
        self.run_feature('part_photo', expected_code=400, document=table['pk'])
        self.run_feature('part_photo', expected_code=400, document='1')
        self.run_feature('part_photo', expected_code=400, document=True)
        self.run_feature('part_photo', expected_code=400)
        self.assertFalse(AIJob.objects.exists())


class DatasheetTests(FilesTestCase):
    """Feature 7: parameter values from a PDF attached to the part."""

    def setUp(self):
        super().setUp()
        self.sheet = self.attach(
            self.part, 'datasheet-capacitor.pdf', demo('datasheet-capacitor.pdf')
        )

    def read(self, part=None, attachment=None, **kwargs):
        attachment = attachment or self.sheet
        return self.run_feature(
            'part_datasheet', part or self.part, attachment=attachment.pk, **kwargs
        )

    def values(self, part=None):
        part = part or self.part
        return {p.template.name: p.data for p in part.parameters_list.all()}

    def test_values_come_with_the_page_they_are_on(self):
        job = self.read()
        result = job['result']
        self.assertEqual(result['document']['pages'], 3)
        self.assertIn('datasheet-capacitor', result['document']['name'])
        self.assertIn('KPC0805X106K025', result['document']['title'])

        proposal = job['proposals'][0]
        self.assertEqual(proposal['kind'], 'part.parameters')
        self.assertTrue(proposal['title'].startswith('Parameters from datasheet-capacitor'))
        rows = {row['label']: row for row in proposal['rows']}
        self.assertEqual(
            {label: row['proposed'] for label, row in rows.items()},
            {
                'Capacitance (F)': '10uF',
                'Tolerance (percent)': '10',
                'Voltage (V)': '25',
                'Package': '0805',
                'Temperature Coefficient': 'X7R',
            },
        )
        self.assertEqual(rows['Voltage (V)']['note'], 'Page 1: "Rated voltage 25 V DC"')
        self.assertTrue(rows['Package']['editable'])

        usage = AIUsageLog.objects.get()
        self.assertEqual(usage.feature, 'part_datasheet')

    def test_approving_sets_the_parameters(self):
        proposal = self.read()['proposals'][0]
        self.approve(proposal['pk'], {'skip': [f'p{self.voltage.pk}']})
        self.assertEqual(
            self.values(),
            {
                'Capacitance': '10uF',
                'Tolerance': '10',
                'Package': '0805',
                'Temperature Coefficient': 'X7R',
            },
        )
        parameter = self.part.parameters_list.get(template=self.package)
        self.assertEqual(parameter.updated_by, self.user)

    def test_a_value_that_is_set_is_not_asked_for_again(self):
        Parameter.objects.create(
            template=self.package,
            model_type=ContentType.objects.get_for_model(Part),
            model_id=self.part.pk,
            data='0805',
        )
        rows = self.read()['proposals'][0]['rows']
        self.assertNotIn('Package', [row['label'] for row in rows])

    def test_the_data_sheet_of_another_part_is_not_used(self):
        sheet = self.attach(self.resistor, 'sheet.pdf', demo('datasheet-capacitor.pdf'))
        job = self.read(self.resistor, sheet)
        self.assertEqual(job['proposals'], [])
        self.assertIsNone(job['result']['proposal'])
        self.assertIn('does not seem to be about this part', job['result']['message'])
        self.assertEqual(self.values(self.resistor), {})

    def test_an_unknown_pdf_gives_no_values_on_the_mock(self):
        sheet = self.attach(self.part, 'other.pdf', blank_pdf())
        job = self.read(attachment=sheet)
        self.assertEqual(job['proposals'], [])
        self.assertEqual(job['result']['document']['pages'], 1)
        self.assertIn('demo folder', job['result']['message'])

    def test_only_a_pdf_attached_to_this_part_is_read(self):
        elsewhere = self.attach(self.small, 'sheet.pdf', demo('datasheet-capacitor.pdf'))
        answer = self.read(attachment=elsewhere, expected_code=400)
        self.assertIn('attached to this part', str(answer['attachment']))

        notes = self.attach(self.part, 'notes.txt', b'just some notes')
        answer = self.read(attachment=notes, expected_code=400)
        self.assertIn('not a PDF', str(answer['attachment']))

        link = Attachment.objects.create(
            model_type='part', model_id=self.part.pk, link='https://example.com/sheet.pdf'
        )
        # A link is never fetched.
        self.read(attachment=link, expected_code=400)
        self.run_feature('part_datasheet', self.part, expected_code=400)
        self.run_feature('part_datasheet', self.part, expected_code=400, attachment='x')
        self.assertFalse(AIJob.objects.exists())

    def test_a_pdf_over_the_size_limit_is_refused(self):
        with mock.patch.object(files, 'MAX_PDF_BYTES', 1000):
            answer = self.read(expected_code=400)
        self.assertIn('The limit is', str(answer['attachment']))

    def test_a_file_that_only_looks_like_a_pdf_fails_the_job(self):
        fake = self.attach(self.part, 'fake.pdf', b'this is plain text')
        job = self.read(attachment=fake, done=False)
        self.assertEqual(job['status'], 'error')
        self.assertEqual(job['error_code'], 'file')
        self.assertEqual(job['error'], 'This file is not a PDF.')
        self.assertFalse(AIUsageLog.objects.exists())

    def test_a_pdf_with_too_many_pages_is_not_cut_short(self):
        with mock.patch.object(files, 'MAX_PDF_PAGES', 2):
            job = self.read(done=False)
        self.assertEqual(job['status'], 'error')
        self.assertIn('has 3 pages', job['error'])
        self.assertFalse(AIProposal.objects.exists())

    def test_reading_needs_the_right_to_change_parts(self):
        self.only_roles('part.view')
        self.read(expected_code=403)

    def test_the_panel_asks_for_an_attachment(self):
        feature = self.panel_features(self.part)['part_datasheet']
        self.assertEqual(feature['input'], 'attachment')
        self.assertEqual(feature['accept'], '.pdf')
        self.plugin.set_setting('FEATURE_PART_DATASHEET', False)
        self.assertNotIn('part_datasheet', self.panel_features(self.part))
        self.read(expected_code=404)


class PhotoTests(FilesTestCase):
    """Feature 8: find a part from a photo of its label."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        maker = Company.objects.create(name='Kestrel Passive Components', is_manufacturer=True)
        ManufacturerPart.objects.create(part=cls.small, manufacturer=maker, MPN='KPC0603X104K050')

    def photo(self, name, data=None, **kwargs):
        sent = self.upload('part_photo', name, data if data is not None else demo(name))
        self.sent = sent['pk']
        return self.run_feature('part_photo', document=sent['pk'], **kwargs)

    def test_a_label_is_matched_by_the_number_printed_on_it(self):
        job = self.photo('label-capacitor.jpg')
        self.assertIsNone(job['model_id'])
        result = job['result']
        self.assertEqual(result['read']['part_numbers'], ['KPC0603X104K050'])
        self.assertEqual(result['read']['manufacturer'], 'Kestrel Passive Components')
        self.assertEqual(result['read']['quantity'], '4000 pcs')

        self.assertEqual([card['part_id'] for card in result['exact']], [self.small.pk])
        self.assertIn('manufacturer part number', result['exact'][0]['reason'])
        # A part found by its number is not listed a second time.
        self.assertNotIn(self.small.pk, [hit['part_id'] for hit in result['results']])
        self.assertNotIn('message', result)

        self.assertEqual(result['new_part']['name'], 'MLCC 100nF 50V X7R 0603')
        self.assertIn('ceramic', result['new_part']['keywords'])
        self.assertTrue(result['can_create'])

    def test_a_part_is_also_found_by_its_name_or_internal_number(self):
        Part.objects.filter(pk=self.resistor.pk).update(IPN='kpc0603x104k050')
        result = self.photo('label-capacitor.jpg')['result']
        found = {card['part_id']: card['reason'] for card in result['exact']}
        self.assertEqual(set(found), {self.small.pk, self.resistor.pk})
        self.assertIn('name or internal part number', found[self.resistor.pk])

    def test_similar_parts_are_offered_when_the_number_is_unknown(self):
        ManufacturerPart.objects.all().delete()
        result = self.photo('label-capacitor.jpg')['result']
        self.assertEqual(result['exact'], [])
        self.assertEqual(result['query'], '100nF capacitor 0603')
        self.assertEqual(result['results'][0]['part_id'], self.small.pk)
        self.assertIn('reason', result['results'][0])

    def test_a_label_of_a_part_nobody_has_starts_a_new_part(self):
        result = self.photo('label-switch.jpg')['result']
        self.assertEqual(result['exact'], [])
        self.assertEqual(result['results'], [])
        self.assertIn('No part in the inventory matches', result['message'])
        self.assertEqual(
            result['new_part'],
            {
                'name': 'Tactile switch 6x6x5mm SPST-NO',
                'description': 'Tactile switch, 6x6x5mm, SPST-NO, 12V 50mA',
                'keywords': 'switch, tactile, push button, spst',
            },
        )
        # Nothing is created: the form is filled in for a person to check.
        self.assertFalse(Part.objects.filter(name__icontains='switch').exists())

    def test_creating_is_only_offered_to_people_who_may_add_parts(self):
        self.only_roles('part.view')
        result = self.photo('label-switch.jpg')['result']
        self.assertFalse(result['can_create'])
        self.assertEqual(result['new_part']['name'], 'Tactile switch 6x6x5mm SPST-NO')

    def test_an_unknown_photo_is_not_guessed_at_on_the_mock(self):
        result = self.photo('shelf.jpg', plain_jpeg())['result']
        self.assertIn('demo folder', result['message'])
        self.assertIsNone(result['new_part'])
        self.assertEqual(result['exact'], [])

    def test_the_photo_is_deleted_once_it_has_been_read(self):
        sent = self.upload('part_photo', 'label.jpg', demo('label-switch.jpg'))
        path = AIDocument.objects.get(pk=sent['pk']).file.name
        self.assertTrue(default_storage.exists(path))
        self.run_feature('part_photo', document=sent['pk'])
        self.assertFalse(AIDocument.objects.exists())
        self.assertFalse(default_storage.exists(path))
        # So it cannot be read a second time.
        self.run_feature('part_photo', expected_code=400, document=sent['pk'])

    def test_the_photo_is_deleted_when_reading_fails(self):
        sent = self.upload('part_photo', 'label.jpg', demo('label-switch.jpg'))
        failure = gateway.GatewayError('unreachable', 'The model could not be reached.')
        with mock.patch('inventree_ai.jobs.Run.ask', side_effect=failure):
            job = self.run_feature('part_photo', document=sent['pk'], done=False)
        self.assertEqual(job['status'], 'error')
        self.assertEqual(job['error_code'], 'unreachable')
        self.assertFalse(AIDocument.objects.exists())

    def test_the_photo_is_sent_as_a_picture(self):
        sent = self.upload('part_photo', 'label.jpg', demo('label-switch.jpg'))
        seen = {}
        real = gateway.run

        def spy(request, *args, **kwargs):
            seen[request.task] = request
            return real(request, *args, **kwargs)

        with mock.patch.object(gateway, 'run', side_effect=spy):
            self.run_feature('part_photo', document=sent['pk'])
        request = seen['label_reading']
        self.assertEqual([part.kind for part in request.files], ['image'])
        self.assertEqual(request.files[0].media_type, 'image/jpeg')
        self.assertEqual(request.content()[0]['type'], 'image')
        # The file name a person chose is not part of what is asked.
        self.assertNotIn('label.jpg', request.user_text())

    def test_the_search_page_shows_for_the_photo_feature_alone(self):
        request = RequestFactory().get('/')
        request.user = self.user

        def paths():
            return [route['options']['path'] for route in self.plugin.get_ui_routes(request, {})]

        self.plugin.set_setting('FEATURE_PART_SEARCH', False)
        self.assertIn('search', paths())
        self.plugin.set_setting('FEATURE_PART_PHOTO', False)
        self.assertNotIn('search', paths())

    def test_status_describes_the_photo_feature(self):
        features = {f['key']: f for f in self.get(f'{BASE}status/').data['features']}
        photo = features['part_photo']
        self.assertEqual(photo['view'], 'page')
        self.assertEqual(photo['input'], 'upload')
        self.assertEqual(photo['accept'], 'image/jpeg,image/png,image/webp')
        self.assertTrue(photo['can_run'])
        self.assertEqual(features['part_search']['input'], '')


class BomImportTests(FilesTestCase):
    """Feature 9: a messy parts list becomes a prepared import of BOM lines."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # Four of the five parts in the demo file exist. C_10uF_0805 must not,
        # so the capacitor of the other tests gets another name here.
        cls.r10k = Part.objects.create(
            name='R_10K_0603_1%', description='10K resistor', component=True
        )
        cls.chip = Part.objects.create(
            name='MAX232IDR', description='RS232 level shifter', component=True
        )
        Part.objects.filter(pk=cls.part.pk).update(name='C_22uF_0805')

    def suggest(self, name='bom-messy.csv', data=None, part=None, **kwargs):
        sent = self.upload('part_bom_import', name, data if data is not None else demo(name))
        self.sent = sent['pk']
        return self.run_feature(
            'part_bom_import', part or self.assembly, document=sent['pk'], **kwargs
        )

    def amount_field(self):
        fields = proposals.bom_fields()
        return 'quantity' if 'quantity' in fields else 'raw_amount'

    def session(self):
        return DataImportSession.objects.get()

    def mapping(self, session=None):
        session = session or self.session()
        return {
            item.field: (item.column, item.lookup_field)
            for item in session.column_mappings.all()
            if item.column
        }

    def test_the_title_line_and_the_columns_are_found(self):
        job = self.suggest()
        self.assertEqual(job['result']['lines'], 5)
        # The line that only holds "Total parts: 14".
        self.assertEqual(job['result']['skipped_lines'], 1)

        proposal = job['proposals'][0]
        self.assertEqual(proposal['kind'], 'bom.import')
        self.assertEqual(
            proposal['title'], 'Import bom-messy.csv as the BOM of Widget Controller Board'
        )
        self.assertEqual(proposal['payload']['header_row'], 3)
        rows = {row['key']: row for row in proposal['rows']}
        self.assertEqual(set(rows), {'sub_part', 'reference', self.amount_field(), 'note'})

        component = rows['sub_part']
        self.assertEqual(component['label'], 'Component (found by name)')
        self.assertEqual(component['proposed'], 'Column "Part Number"')
        self.assertEqual(
            component['note'], 'For example: R_100K_0603_1%; R_10K_0603_1%; C_100nF_0603'
        )
        # There is no "now" for a column, and the component cannot be left out.
        self.assertIsNone(component['current'])
        self.assertFalse(component['optional'])
        self.assertFalse(component['editable'])

        self.assertEqual(rows[self.amount_field()]['proposed'], 'Column "Qty."')
        self.assertEqual(rows['reference']['proposed'], 'Column "Designators"')
        self.assertEqual(rows['note']['proposed'], 'Column "Remarks"')
        self.assertTrue(rows['note']['optional'])

    def test_approving_prepares_the_import_and_writes_no_bom_line(self):
        proposal = self.suggest()['proposals'][0]
        applied = self.approve(proposal['pk']).data['applied']
        session = self.session()
        self.assertEqual(applied['import_session'], session.pk)
        self.assertEqual(applied['lines'], 5)

        self.assertEqual(session.model_type, 'bomitem')
        self.assertEqual(session.user, self.user)
        # Every line goes to this assembly, whatever the file says.
        self.assertEqual(session.field_overrides, {'part': self.assembly.pk})
        self.assertEqual(
            self.mapping(session),
            {
                'sub_part': ('Part Number', 'name'),
                'reference': ('Designators', None),
                self.amount_field(): ('Qty.', None),
                'note': ('Remarks', None),
            },
        )
        # The file InvenTree gets is tidy: titles first, then only lines with a part.
        with session.data_file.open('rb') as handle:
            lines = handle.read().decode().splitlines()
        self.assertEqual(lines[0], 'Item,Part Number,Designators,Qty.,Remarks,Unit cost (USD)')
        self.assertEqual(len(lines), 6)
        self.assertNotIn('Total parts', '\n'.join(lines))

        # The person imports the lines on InvenTree's own screen.
        self.assertFalse(BomItem.objects.exists())
        self.assertEqual(session.rows.count(), 0)
        # The upload has done its job.
        self.assertFalse(AIDocument.objects.exists())

    def test_inventree_imports_the_prepared_session(self):
        self.approve(self.suggest()['proposals'][0]['pk'])
        session = self.session()
        session.accept_mapping()
        session.refresh_from_db()
        rows = {row.row_data['Part Number']: row for row in session.rows.all()}
        self.assertEqual(len(rows), 5)

        # Four parts exist. C_10uF_0805 does not, and InvenTree says so.
        valid = {name for name, row in rows.items() if row.valid}
        self.assertEqual(valid, {'R_100K_0603_1%', 'R_10K_0603_1%', 'C_100nF_0603', 'MAX232IDR'})
        first = rows['R_100K_0603_1%']
        self.assertEqual(first.data['sub_part'], self.resistor.pk)
        self.assertEqual(first.serializer_data()['part'], self.assembly.pk)

        self.assertTrue(first.validate(commit=True))
        line = BomItem.objects.get()
        self.assertEqual(line.part, self.assembly)
        self.assertEqual(line.sub_part, self.resistor)
        self.assertEqual(line.quantity, 3)
        self.assertEqual(line.reference, 'R1, R2, R5')
        self.assertEqual(line.note, 'Pull-ups')

    def test_a_column_can_be_left_out_but_not_the_component(self):
        proposal = self.suggest()['proposals'][0]
        self.approve(proposal['pk'], {'skip': ['sub_part']}, expected_code=400)
        self.approve(proposal['pk'], {'values': {'note': 'Column "Item"'}}, expected_code=400)
        self.approve(proposal['pk'], {'skip': ['unit_cost']}, expected_code=400)
        self.assertFalse(DataImportSession.objects.exists())

        self.approve(proposal['pk'], {'skip': ['note']})
        self.assertEqual(set(self.mapping()), {'sub_part', 'reference', self.amount_field()})

    def test_an_excel_file_is_read_too(self):
        import openpyxl

        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(['Customer BOM', None, None])
        sheet.append(['IPN', 'Quantity', 'RefDes'])
        sheet.append(['RES-10K', 2, 'R3, R4'])
        sheet.append(['IC-232', 1, 'U2'])
        out = io.BytesIO()
        book.save(out)
        Part.objects.filter(pk=self.r10k.pk).update(IPN='RES-10K')

        job = self.suggest('customer.xlsx', out.getvalue())
        proposal = job['proposals'][0]
        self.assertEqual(proposal['payload']['header_row'], 1)
        rows = {row['key']: row for row in proposal['rows']}
        self.assertEqual(rows['sub_part']['label'], 'Component (found by IPN)')

        self.approve(proposal['pk'])
        session = self.session()
        self.assertTrue(session.data_file.name.endswith('.csv'))
        self.assertEqual(self.mapping(session)['sub_part'], ('IPN', 'IPN'))
        session.accept_mapping()
        found = {row.row_data['IPN']: row.data.get('sub_part') for row in session.rows.all()}
        self.assertEqual(found['RES-10K'], self.r10k.pk)

    def test_a_file_without_a_part_column_gives_no_suggestion(self):
        job = self.suggest('colours.csv', b'Colour,Price\nred,2\nblue,3\n')
        self.assertEqual(job['proposals'], [])
        self.assertIn('No column of this file could be matched', job['result']['message'])

    def test_a_file_without_lines_gives_no_suggestion(self):
        job = self.suggest('empty.csv', b'Part Number,Qty\n')
        self.assertEqual(job['proposals'], [])
        self.assertIn('no line with a part', job['result']['message'])

    def test_only_an_assembly_has_a_bom(self):
        sent = self.upload('part_bom_import', 'bom.csv', demo('bom-messy.csv'))
        answer = self.run_feature(
            'part_bom_import', self.resistor, expected_code=400, document=sent['pk']
        )
        self.assertIn('does not apply', str(answer['model_id']))
        self.assertIn('part_bom_import', self.panel_features(self.assembly))
        self.assertNotIn('part_bom_import', self.panel_features(self.resistor))
        self.assertEqual(self.panel_features(self.assembly)['part_bom_import']['input'], 'upload')

    def test_a_part_that_stopped_being_an_assembly_gets_no_import(self):
        proposal = self.suggest()['proposals'][0]
        Part.objects.filter(pk=self.assembly.pk).update(assembly=False)
        self.approve(proposal['pk'], expected_code=400)
        self.assertFalse(DataImportSession.objects.exists())

    def test_inventrees_right_to_add_bom_lines_is_asked(self):
        # In InvenTree, whoever may change parts may also add BOM lines. The
        # check is made anyway, in case a later release separates the two.
        proposal = self.suggest()['proposals'][0]
        real = compat.user_can

        def not_bom_lines(user, model, permission):
            return model is not BomItem and real(user, model, permission)

        with mock.patch.object(compat, 'user_can', side_effect=not_bom_lines):
            self.approve(proposal['pk'], expected_code=403)
        self.assertFalse(DataImportSession.objects.exists())
        self.assertEqual(AIProposal.objects.get(pk=proposal['pk']).status, 'pending')
        # The upload is still there for somebody who may.
        self.assertTrue(AIDocument.objects.filter(pk=self.sent).exists())

    def test_an_upload_that_is_gone_cannot_be_imported(self):
        proposal = self.suggest()['proposals'][0]
        documents.discard(AIDocument.objects.get(pk=self.sent))
        answer = self.approve(proposal['pk'], expected_code=400)
        self.assertIn('Upload it again', str(answer.data))
        self.assertFalse(DataImportSession.objects.exists())

    def test_rejecting_deletes_the_upload(self):
        proposal = self.suggest()['proposals'][0]
        path = AIDocument.objects.get(pk=self.sent).file.name
        self.post(f'{BASE}proposals/{proposal["pk"]}/reject/', {}, expected_code=200)
        self.assertFalse(AIDocument.objects.exists())
        self.assertFalse(default_storage.exists(path))
        self.assertFalse(DataImportSession.objects.exists())

    def test_suggesting_needs_the_right_to_change_parts(self):
        sent = self.upload('part_bom_import', 'bom.csv', demo('bom-messy.csv'))
        self.only_roles('part.view')
        self.run_feature('part_bom_import', self.assembly, expected_code=403, document=sent['pk'])
