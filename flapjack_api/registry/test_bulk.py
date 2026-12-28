import csv
import io
import json
from unittest.mock import patch

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from .models import Assay, Chemical, Dna, Measurement, Sample, Signal, Strain, Study, Supplement, Vector


class BulkTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create(username='owner')
        self.other = User.objects.create(username='other')
        self.study = Study.objects.create(name='S', owner=self.user, public=False)
        self.assay = Assay.objects.create(study=self.study, name='A', temperature=0)
        self.signal = Signal.objects.create(owner=self.user, name='test')
        self.row = dict(row=1, col=1, time=0, signal_id=self.signal.id, value=-0.25,
                        vector_name='same, "quoted"')
        self.client.force_authenticate(self.user)

    def send(self, *rows, **extra):
        return self.client.post('/api/bulk_import/', dict(assay=self.assay.id, rows=rows, **extra),
                                format='json')

    def export(self, **params):
        return self.client.get('/api/bulk_export/', params)

    def test_permissions(self):
        self.assertEqual(self.send(self.row).status_code, 201)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.export().data['results'], [])
        self.study.shared_with.add(self.other)
        self.assertEqual(len(self.export().data['results']), 1)
        self.assertEqual(self.send(dict(self.row, time=1)).status_code, 404)
        self.client.force_authenticate(None)
        self.assertEqual(self.export().status_code, 401)
        self.assertEqual(self.send(self.row).status_code, 401)

    def test_reject_invalid_batch_and_foreign_references(self):
        other = Signal.objects.create(owner=self.other, name='private')
        for changes in [dict(signal_id=other.pk), dict(strain_ids=[999]), dict(value='NaN'),
                        dict(time='inf'), dict(vector_id=999), dict(media_id=999),
                        dict(supplement_ids=[999])]:
            self.assertEqual(self.send(self.row, dict(self.row, row=2, **changes)).status_code, 400)
        self.assertFalse(Sample.objects.exists())
        self.assertFalse(Vector.objects.exists())

    def test_dry_run_and_duplicate_protection(self):
        self.assertEqual(self.send(self.row, dryrun=True).status_code, 400)
        self.assertEqual(self.send(dict(self.row, strain=[1])).status_code, 400)
        self.assertEqual(self.send(self.row, dry_run=True).data['samples_created'], 1)
        self.assertFalse(Sample.objects.exists())
        self.assertEqual(self.send(self.row, self.row).status_code, 400)
        self.assertEqual(self.send(self.row).status_code, 201)
        self.assertEqual(self.send(self.row).status_code, 400)
        self.assertEqual(self.send(dict(self.row, time=1, vector_name='different')).status_code, 400)
        self.assertEqual(self.send(dict(self.row, time=1)).data['samples_created'], 0)
        self.assertEqual(Measurement.objects.count(), 2)

    def test_transaction_rollback(self):
        with patch.object(Measurement.objects, 'bulk_create', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.send(self.row)
        self.assertFalse(Dna.objects.exists())
        self.assertFalse(Sample.objects.exists())

    def test_links_filters_and_pages(self):
        ids = [Strain.objects.create(name=n, owner=self.user).pk for n in ('A', 'B')]
        chem = Chemical.objects.create(name='C', owner=self.user)
        supplements = [Supplement.objects.create(chemical=chem, name=str(i), owner=self.user,
                                                  concentration=i).pk for i in (1, 2)]
        first = dict(self.row, strain_ids=ids, supplement_ids=supplements)
        result = self.send(first, dict(first, row=2)).data
        self.assertEqual(result['vectors_created'], 2)
        page = self.export(limit=1, strain=ids[0], assay=self.assay.pk).data
        self.assertEqual(page['results'][0]['strain_ids'], ids)
        self.assertEqual(page['results'][0]['supplement_ids'], supplements)
        self.assertEqual(page['next_after'], result['measurement_ids'][0])
        last = self.export(after=page['next_after']).data
        self.assertIsNone(last['next_after'])
        self.assertEqual(last['results'][0]['sample_id'], result['sample_ids'][1])
        self.assertEqual(self.export(time_min=1).data['results'], [])
        self.assertEqual(self.export(limit=5001).status_code, 400)
        self.assertEqual(self.export(asssay=99).status_code, 400)

    def test_file_formats(self):
        self.send(self.row, dict(self.row, time=1))
        page = self.export(format='csv', limit=1)
        data = list(csv.DictReader(io.StringIO(page.content.decode())))
        self.assertEqual(data[0]['vector_name'], self.row['vector_name'])
        last = self.export(format='jsonl', after=page['X-Next-After'])
        self.assertEqual(json.loads(last.content)['time'], 1)
        self.assertNotIn('X-Next-After', last)

    def test_sequence_on_new_vector(self):
        row = dict(self.row, sequence='acg n')
        self.assertEqual(self.send(row, dry_run=True).status_code, 200)
        self.assertFalse(Dna.objects.exists())
        result = self.send(row, dict(row, time=1, sequence='ACGN'))
        self.assertEqual(result.status_code, 201)
        self.assertEqual(Dna.objects.get().sequence, 'ACGN')
        self.assertEqual(self.send(dict(row, time=2)).status_code, 400)
        self.assertEqual(self.send(dict(row, row=2, vector_id=Vector.objects.get().pk)).status_code, 400)

    def test_invalid_sequence_rejects_batch(self):
        for changes in [dict(sequence='AX'), dict(sequence='AC', vector_name=None)]:
            self.assertEqual(self.send(self.row, dict(self.row, row=2, **changes)).status_code, 400)
        self.assertFalse(Dna.objects.exists())

    def test_oversize_sequence_keeps_measurement(self):
        with self.assertLogs('registry.sequences', level='WARNING'):
            result = self.send(dict(self.row, sequence='A' * 100001))
        self.assertEqual(result.status_code, 201)
        self.assertIsNone(Dna.objects.get().sequence)
        self.assertEqual(Measurement.objects.count(), 1)
