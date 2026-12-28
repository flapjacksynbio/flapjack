from django.db import models
from django.contrib.postgres.fields import ArrayField
from django.contrib.auth.models import User
from decimal import Decimal
from django.db.models.functions import Length

from .sequences import DNA_PATTERN, MAX_SEQUENCE_LENGTH

models.TextField.register_lookup(Length)


class Study(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField()
    doi = models.URLField(blank=True)
    sboluri = models.URLField(blank=True)
    owner = models.ForeignKey(
        'auth.User', related_name='studies', on_delete=models.CASCADE)
    shared_with = models.ManyToManyField(
        User, related_name='shared_studies', blank=True, default=list)
    public = models.BooleanField()

    def __str__(self):
        return self.name


class Assay(models.Model):
    study = models.ForeignKey(Study, on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    machine = models.CharField(max_length=100)
    description = models.TextField()
    temperature = models.FloatField()
    sboluri = models.URLField(blank=True)

    def __str__(self):
        return self.name


class Media(models.Model):
    owner = models.ForeignKey(
        'auth.User', related_name='medias', on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    description = models.TextField()
    sboluri = models.URLField(blank=True)

    def __str__(self):
        return self.name


class Strain(models.Model):
    owner = models.ForeignKey(
        'auth.User', related_name='strains', on_delete=models.CASCADE)
    # Unique globally, not per owner: uploads reuse strains across users by name.
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField()
    sboluri = models.URLField(blank=True)

    def __str__(self):
        return self.name


class Chemical(models.Model):
    owner = models.ForeignKey(
        'auth.User', related_name='chemicals', on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    description = models.TextField()
    pubchemid = models.IntegerField(null=True)
    sboluri = models.URLField(blank=True)

    def __str__(self):
        return self.name


class Supplement(models.Model):
    owner = models.ForeignKey(
        'auth.User', related_name='supplements', on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    chemical = models.ForeignKey(Chemical, on_delete=models.CASCADE)
    concentration = models.FloatField()
    sboluri = models.URLField(blank=True)

    def __str__(self):
        return self.name


class Dna(models.Model):
    owner = models.ForeignKey(
        'auth.User', related_name='dnas', on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    sboluri = models.URLField(blank=True)
    sequence = models.TextField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                name='dna_sequence_valid',
                check=models.Q(sequence__isnull=True) | models.Q(
                    sequence__length__lte=MAX_SEQUENCE_LENGTH,
                    sequence__regex=DNA_PATTERN,
                ),
            ),
        ]

    def __str__(self):
        return self.name


class Vector(models.Model):
    owner = models.ForeignKey(
        'auth.User', related_name='vectors', on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    dnas = models.ManyToManyField(Dna, related_name='vectors')
    sboluri = models.URLField(blank=True)

    def __str__(self):
        return self.name


class Sample(models.Model):
    assay = models.ForeignKey(Assay, on_delete=models.CASCADE)
    media = models.ForeignKey(Media, null=True, on_delete=models.CASCADE)
    # Many-to-many so a sample can hold a consortium of strains.
    strain = models.ManyToManyField(Strain, related_name='samples')
    vector = models.ForeignKey(Vector, null=True, on_delete=models.CASCADE)
    supplements = models.ManyToManyField(Supplement, related_name='samples')
    sboluri = models.URLField(blank=True)
    row = models.IntegerField()
    col = models.IntegerField()

    def __str__(self):
        return (f"Row: {self.row}, Col: {self.col}")


class Signal(models.Model):
    owner = models.ForeignKey(
        'auth.User', related_name='signals', on_delete=models.CASCADE)
    name = models.TextField()
    description = models.TextField()
    color = models.CharField(max_length=100, default='')
    sboluri = models.URLField(blank=True)

    def __str__(self):
        return self.name


class Measurement(models.Model):
    sample = models.ForeignKey(Sample, on_delete=models.CASCADE)
    signal = models.ForeignKey(Signal, on_delete=models.CASCADE)
    value = models.FloatField()
    time = models.FloatField()

    def __str__(self):
        return str(self.value)
