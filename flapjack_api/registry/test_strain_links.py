import datetime
import io
import json
import math

import openpyxl
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from rest_framework.test import APITestCase, APITransactionTestCase

from .consumers import UploadConsumer
from .models import Assay, Measurement, Sample, Signal, Strain, Study


def plate(machine, strains):
    """Two active wells and an unused well, all with real worksheet labels."""
    book = openpyxl.Workbook()
    for label, values in [('Strains', strains), ('Media', ['M', 'M'])]:
        sheet = book.create_sheet(label)
        sheet.append([label])
        for row in 'ABCDEFGH':
            cells = values if row == 'A' else []
            sheet.append([row] + cells + ['None'] * (12 - len(cells)))
    book.create_sheet('DNA')
    if machine == 'Synergy':
        sheet = book.create_sheet('Data')
        sheet.append(['End Kinetic'])
        sheet.append(['GFP'])
        sheet.append([])
        sheet.append([None, 'Time', 'A1', 'A2'])
        sheet.append([None, datetime.time(1), 11, 12])
        sheet.append([])
        sheet.append(['Results'])
    else:
        for label, channel, value in [('OD', 'OD', 21), ('Fluo', 'GFP', 11)]:
            sheet = book.create_sheet(label)
            sheet.append(['Well', 'Content', channel])
            sheet.append([None, None, '1h'])
            sheet.append(['A01', None, value])
            sheet.append(['A02', None, value + 1])
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def fluopi(name):
    return json.dumps({
        'Times': [1], 'Selected colonies': [1], 'dnas': {'1': []},
        'pos': {'1': [1, 1]}, 'Radius': {'1': [2]},
        'Fluorescence Intensity': {'GFP': {'1': [11]}},
        'media': ['M'], 'strain': [name],
    }).encode()


class StrainFixtures:
    def setUp(self):
        self.user = User.objects.create(username='importer')
        self.other = User.objects.create(username='other')
        self.study = Study.objects.create(owner=self.user, name='S', public=False)
        self.client.force_authenticate(self.user)

    def visible_to_importer(self, name, public=False):
        study = Study.objects.create(owner=self.other, name='Reference', public=public)
        if not public:
            study.shared_with.add(self.user)
        assay = Assay.objects.create(study=study, name='Source', temperature=37)
        strain = Strain.objects.create(owner=self.other, name=name)
        # Two study links still identify just one strain.
        for col in (1, 2):
            Sample.objects.create(assay=assay, row=1, col=col).strain.add(strain)
        return strain


class ImportStrainTests(StrainFixtures, APITransactionTestCase):
    def setUp(self):
        super().setUp()
        self.gfp = Signal.objects.create(owner=self.user, name='GFP')
        self.od = Signal.objects.create(owner=self.user, name='OD')

    def upload(self, machine, payload):
        consumer = UploadConsumer({'user': self.user})
        consumer.user = self.user
        frames = []

        async def collect(text_data):
            frames.append(json.loads(text_data))

        consumer.send = collect
        receive = async_to_sync(consumer.receive)
        receive(text_data=json.dumps({'type': 'init_upload', 'data': {
            'study': self.study.pk, 'machine': machine, 'name': machine,
            'description': '', 'temperature': 37,
        }}))
        self.assertEqual(frames[0]['type'], 'ready_for_file')
        assay = self.study.assay_set.get(pk=frames[0]['data']['assay_id'])
        receive(bytes_data=payload)
        self.assertEqual(frames[-1]['type'], 'input_requests', frames)
        signals = [self.od.pk, self.gfp.pk] if machine == 'BMG' else [self.gfp.pk]
        receive(text_data=json.dumps({'type': 'metadata', 'data': {
            'signal': signals, 'chemical': [], 'dna': [],
        }}))
        return assay, frames[2:]

    def assert_links(self, assay, frames, *links):
        self.assertEqual(frames[-1], {'type': 'creation_done'}, frames)
        self.assertEqual([frame['type'] for frame in frames[:-1]], ['progress'] * len(links))
        samples = list(assay.sample_set.order_by('col'))
        self.assertEqual(len(samples), len(links))
        for col, (sample, expected) in enumerate(zip(samples, links), start=1):
            self.assertEqual((sample.row, sample.col), (1, col))
            self.assertCountEqual(sample.strain.values_list('pk', flat=True), expected)
            expected_values = [(self.gfp.pk, 1, 10 + col)]
            if assay.machine == 'BMG':
                expected_values.append((self.od.pk, 1, 20 + col))
            if assay.machine == 'FluoPi':
                area = Signal.objects.get(name='Area')
                expected_values.append((area.pk, 1, 4 * math.pi))
            self.assertCountEqual(
                Measurement.objects.filter(sample_id=sample.pk).values_list(
                    'signal_id', 'time', 'value'), expected_values)

    def assert_ambiguous(self, assay, frames):
        self.assertEqual([frame['type'] for frame in frames], ['error'])
        self.assertIn('ambiguous', frames[0]['data'].lower())
        self.assertIn('Duplicate', frames[0]['data'])
        self.assertTrue(self.study.assay_set.filter(pk=assay.pk).exists())
        self.assertFalse(assay.sample_set.exists())
        self.assertFalse(Measurement.objects.filter(sample__assay=assay).exists())

    def test_synergy_consortium_and_reuse_across_wells(self):
        shared = self.visible_to_importer('Shared')
        for _ in range(2):
            Strain.objects.create(owner=self.other, name='Private')
        for _ in range(2):
            Strain.objects.create(owner=self.user, name='Unused')
        assay, frames = self.upload('Synergy', plate('Synergy', [
            'Shared, Private, New, None, Shared', 'New, Private', 'Unused']))
        self.assertEqual(frames[-1]['type'], 'creation_done', frames)
        self.assertFalse(assay.sample_set.filter(
            strain__owner=self.other, strain__name='Private').exists())
        new = Strain.objects.get(owner=self.user, name='New')
        private = Strain.objects.get(owner=self.user, name='Private')
        self.assert_links(assay, frames, [shared.pk, private.pk, new.pk], [new.pk, private.pk])

    def test_bmg_only_visible_match_in_either_creation_order(self):
        Strain.objects.create(owner=self.other, name='First')
        first = Strain.objects.create(owner=self.user, name='First')
        second = self.visible_to_importer('Second', public=True)
        Strain.objects.create(owner=self.other, name='Second')
        assay, frames = self.upload('BMG', plate('BMG', ['First', 'Second']))
        self.assert_links(assay, frames, [first.pk], [second.pk])

    def test_strain_free_well_requires_text(self):
        for value in (None, 0, 5, '   ', ', ,'):
            with self.subTest(value=value):
                assay, frames = self.upload('Synergy', plate('Synergy', ['New', value]))
                self.assertEqual([frame['type'] for frame in frames], ['error'])
                self.assertIn('A2', frames[0]['data'])
                self.assertIn('None', frames[0]['data'])
                self.assertFalse(assay.sample_set.exists())
                self.assertFalse(Strain.objects.exists())
        assay, frames = self.upload('Synergy', plate('Synergy', ['None', 'None']))
        self.assert_links(assay, frames, [], [])
        self.assertFalse(Strain.objects.exists())

    def test_late_ambiguous_consortium_rejects_whole_plate(self):
        for _ in range(2):
            Strain.objects.create(owner=self.user, name='Duplicate')
        for machine in ('Synergy', 'BMG'):
            with self.subTest(machine=machine):
                self.assert_ambiguous(*self.upload(
                    machine, plate(machine, ['New', 'New, Duplicate'])))
                self.assertFalse(Strain.objects.filter(name='New').exists())

    def test_fluopi_private_only_then_reuse_owned(self):
        hidden = Strain.objects.create(owner=self.other, name='Private')
        for _ in range(2):
            assay, frames = self.upload('FluoPi', fluopi('Private'))
            self.assertEqual(frames[-1]['type'], 'creation_done', frames)
            self.assertFalse(hidden.samples.exists())
            own = Strain.objects.get(owner=self.user, name='Private')
            self.assert_links(assay, frames, [own.pk])

    def test_fluopi_ambiguous_shared_and_owned_in_either_order(self):
        self.visible_to_importer('Duplicate first')
        Strain.objects.create(owner=self.user, name='Duplicate first')
        Strain.objects.create(owner=self.user, name='Duplicate second')
        self.visible_to_importer('Duplicate second')
        for name in ('Duplicate first', 'Duplicate second'):
            with self.subTest(name=name):
                self.assert_ambiguous(*self.upload('FluoPi', fluopi(name)))


class SampleStrainTests(StrainFixtures, APITestCase):
    def setUp(self):
        super().setUp()
        self.assay = Assay.objects.create(study=self.study, name='A', temperature=37)
        self.own = Strain.objects.create(owner=self.user, name='Duplicate')
        self.hidden = Strain.objects.create(owner=self.other, name='Duplicate')

    def post_sample(self, ids):
        return self.client.post('/api/sample/', {
            'assay': self.assay.pk, 'row': 1, 'col': 1, 'strain': ids,
        }, format='json')

    def test_paginated_duplicates_return_each_visible_id_once(self):
        shared = self.visible_to_importer('Duplicate')
        public = self.visible_to_importer('Duplicate', public=True)
        another = Strain.objects.create(owner=self.user, name='Duplicate')
        expected = [self.own.pk, shared.pk, public.pk, another.pk]
        for offset, pk in enumerate(expected):
            page = self.client.get('/api/strain/', {
                'name': 'Duplicate', 'limit': 1, 'offset': offset})
            self.assertEqual(page.data['count'], len(expected))
            self.assertEqual([row['id'] for row in page.data['results']], [pk])
        for strain in (shared, public):
            response = self.client.patch(f'/api/strain/{strain.pk}/', {'name': 'New'})
            self.assertEqual(response.status_code, 403)

    def test_post_rejects_hidden_strain_like_missing_id(self):
        self.assertEqual(self.client.get(f'/api/strain/{self.hidden.pk}/').status_code, 404)
        response = self.post_sample([self.own.pk, self.hidden.pk])
        self.assertEqual(response.status_code, 400)
        missing = self.post_sample([self.own.pk, self.hidden.pk + 100])
        self.assertEqual(response.data['strain'][0].code, missing.data['strain'][0].code)
        self.assertFalse(self.assay.sample_set.exists())

    def test_patch_rejects_hidden_and_retains_original(self):
        sample = Sample.objects.create(assay=self.assay, row=1, col=1)
        sample.strain.add(self.own)
        response = self.client.patch(f'/api/sample/{sample.pk}/', {
            'strain': [self.hidden.pk]}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('strain', response.data)
        self.assertEqual(sample.strain.get().pk, self.own.pk)

    def test_explicit_visible_ids_disambiguate_post_and_patch(self):
        shared = self.visible_to_importer('Duplicate')
        public = self.visible_to_importer('Duplicate', public=True)
        response = self.post_sample([self.own.pk, shared.pk])
        self.assertEqual(response.status_code, 201, response.data)
        sample = Sample.objects.get(pk=response.data['id'])
        self.assertCountEqual(sample.strain.all(), [self.own, shared])
        response = self.client.patch(f'/api/sample/{sample.pk}/', {
            'strain': [public.pk]}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(sample.strain.get().pk, public.pk)
