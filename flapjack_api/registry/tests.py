from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APITestCase

from .models import Assay, Sample, Signal, Strain, Study


class RegistryTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create(username='owner')
        self.reader = User.objects.create(username='reader', email='reader@example.org')
        self.study = Study.objects.create(owner=self.owner, name='Study', public=True)
        self.study.shared_with.add(self.reader)
        self.assay = Assay.objects.create(study=self.study, name='A', temperature=37)
        self.sample = Sample.objects.create(assay=self.assay, row=1, col=1)
        self.client.force_authenticate(self.owner)

    def test_used_strain_is_protected(self):
        strain = Strain.objects.create(owner=self.owner, name='S')
        url = f'/api/strain/{strain.pk}/'
        self.assertEqual(self.client.patch(url, {'name': 'New'}).status_code, 200)
        self.sample.strain.add(strain)
        self.assertEqual(self.client.delete(url).status_code, 403)

    def test_signal_patch_preserves_other_fields_and_id(self):
        signal = Signal.objects.create(owner=self.owner, name='GFP', description='green')
        response = self.client.patch(f'/api/signal/{signal.pk}/', {'color': 'RED', 'id': 987})
        self.assertEqual(response.status_code, 200)
        signal.refresh_from_db()
        self.assertEqual((signal.name, signal.description, signal.color), ('GFP', 'green', 'red'))
        self.assertEqual(Signal.objects.count(), 1)

    def test_sharing_details_are_owner_only(self):
        url = f'/api/study/{self.study.pk}/'
        self.assertEqual(self.client.get(url).data['shared_with'], [self.reader.email])
        self.client.force_authenticate(self.reader)
        data = self.client.get(url).data
        self.assertTrue(data['is_shared_with_me'])
        self.assertEqual(data['collaborators'], [])
        self.assertEqual(data['shared_with'], [])

    def test_anonymous_ownership_filter(self):
        self.client.force_authenticate(None)
        for value, count in [('true', 0), ('false', 1)]:
            data = self.client.get('/api/study/', {'is_owner': value}).data
            self.assertEqual(len(data['results'] if isinstance(data, dict) else data), count)

    def test_reader_cannot_write_to_shared_study(self):
        signal = Signal.objects.create(owner=self.reader, name='GFP')
        self.client.force_authenticate(self.reader)
        for resource, parent, pk in [('assay', 'study', self.study.pk),
                                     ('sample', 'assay', self.assay.pk),
                                     ('measurement', 'sample', self.sample.pk)]:
            response = self.client.post(f'/api/{resource}/', {
                parent: pk, 'signal': signal.pk, 'value': 1, 'time': 0})
            self.assertEqual(response.status_code, 400)
            self.assertIn(parent, response.data)

    def test_study_list_batches_collaborators(self):
        for i in range(4):
            Study.objects.create(owner=self.owner, name=f'Study {i}', public=False)
        # Pagination count, studies, then all collaborators.
        with self.assertNumQueries(3):
            response = self.client.get('/api/study/')
        self.assertEqual(response.data['count'], 5)

    def test_cannot_move_assay_to_another_owners_study(self):
        other = Study.objects.create(owner=self.reader, name='Other', public=True)
        response = self.client.patch(f'/api/assay/{self.assay.pk}/', {'study': other.pk})
        self.assertEqual(response.status_code, 400)
        self.assay.refresh_from_db()
        self.assertEqual(self.assay.study_id, self.study.pk)


class StrainNameUniquenessTests(TestCase):
    def setUp(self):
        self.owner_a = User.objects.create_user(username='owner-a')
        self.owner_b = User.objects.create_user(username='owner-b')

    def test_same_name_is_allowed_for_different_owners(self):
        strain_a = Strain.objects.create(
            owner=self.owner_a,
            name='MG1655_dLac',
            description='Owner A strain',
        )
        strain_b = Strain.objects.create(
            owner=self.owner_b,
            name='MG1655_dLac',
            description='Owner B strain',
        )

        self.assertNotEqual(strain_a.id, strain_b.id)

    def test_same_name_is_allowed_for_same_owner(self):
        strain_a = Strain.objects.create(
            owner=self.owner_a,
            name='MG1655_dLac',
            description='First strain record',
        )
        strain_b = Strain.objects.create(
            owner=self.owner_a,
            name='MG1655_dLac',
            description='Second strain record',
        )

        self.assertNotEqual(strain_a.id, strain_b.id)
