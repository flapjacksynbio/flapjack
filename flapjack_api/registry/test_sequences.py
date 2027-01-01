from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase

from .models import Dna
from .sequences import MAX_SEQUENCE_LENGTH


class DnaSequenceTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create(username='owner')
        self.client.force_authenticate(self.user)

    def create(self, **fields):
        return self.client.post('/api/dna/', dict(name='part', **fields), format='json')

    def test_optional_sequence(self):
        for fields in [{}, {'sequence': None}, {'sequence': ''}, {'sequence': ' \n '}]:
            with self.subTest(fields=fields):
                response = self.create(**fields)
                self.assertEqual(response.status_code, 201)
                self.assertIsNone(response.data['sequence'])

    def test_normalization_and_patch(self):
        response = self.create(sequence='acgt ry\nswkmbdhvn')
        self.assertEqual(response.status_code, 201)
        url = f"/api/dna/{response.data['id']}/"
        self.assertEqual(self.client.get(url).data['sequence'], 'ACGTRYSWKMBDHVN')
        for invalid in ['ACGU', 'XYZ', 'A-C', 'Aſ']:
            result = self.client.patch(url, {'sequence': invalid}, format='json')
            self.assertEqual(result.status_code, 400)
            self.assertIn('sequence', result.data)
        self.assertEqual(Dna.objects.get().sequence, 'ACGTRYSWKMBDHVN')
        result = self.client.patch(url, {'sequence': None}, format='json')
        self.assertEqual(result.status_code, 200)
        self.assertIsNone(Dna.objects.get().sequence)

    def test_limit_after_normalizing_whitespace(self):
        bases = 'A' * MAX_SEQUENCE_LENGTH
        self.assertEqual(self.create(sequence=bases + ' \n').data['sequence'], bases)
        with self.assertLogs('registry.sequences', level='WARNING'):
            result = self.create(sequence=bases + 'C')
        self.assertEqual(result.status_code, 201)
        self.assertIsNone(Dna.objects.get(pk=result.data['id']).sequence)

    def test_constraint_on_direct_writes(self):
        dna = Dna.objects.create(owner=self.user, name='part')
        for value in ['', 'acgt', 'A C', 'AX', 'A' * (MAX_SEQUENCE_LENGTH + 1)]:
            with self.subTest(length=len(value)), self.assertRaises(IntegrityError), transaction.atomic():
                Dna.objects.filter(pk=dna.pk).update(sequence=value)
