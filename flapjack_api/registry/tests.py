from django.contrib.auth.models import User
from django.test import TestCase

from .models import Strain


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
