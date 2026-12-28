"""Bounded measurement transfers. A sample is addressed by its assay and coordinates."""
import csv
import io
import math
from collections import defaultdict

from django.db import transaction
from django.db.models import F
from django.views.decorators.gzip import gzip_page
from rest_framework import serializers
from rest_framework.decorators import api_view, renderer_classes
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .models import Assay, Dna, Measurement, Media, Sample, Signal, Strain, Supplement, Vector
from .sequences import normalize_sequence
from .views import visible_through_study

LIMIT = 5000
FIELDS = ('measurement_id', 'study_id', 'assay_id', 'sample_id', 'row', 'col',
          'vector_id', 'vector_name', 'media_id', 'strain_ids', 'supplement_ids',
          'signal_id', 'signal_name', 'time', 'value')


class CSVRenderer(JSONRenderer):
    format = 'csv'
    media_type = 'text/csv'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if renderer_context['response'].exception:
            return super().render(data)
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(data['results'])
        return stream.getvalue().encode()


class JSONLinesRenderer(JSONRenderer):
    format = 'jsonl'
    media_type = 'application/x-ndjson'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        encode = super().render
        if renderer_context['response'].exception:
            return encode(data)
        return b''.join(encode(row) + b'\n' for row in data['results'])


def identifier(**kwargs):
    return serializers.IntegerField(min_value=1, max_value=2147483647, **kwargs)


def finite(value):
    if not math.isfinite(value):
        raise ValidationError('Expected a finite number.')


class ExportQuery(serializers.Serializer):
    study = identifier(required=False)
    assay = identifier(required=False)
    sample = identifier(required=False)
    strain = identifier(required=False)
    vector = identifier(required=False)
    signal = identifier(required=False)
    time_min = serializers.FloatField(required=False, validators=[finite])
    time_max = serializers.FloatField(required=False, validators=[finite])
    after = serializers.IntegerField(min_value=0, max_value=2147483647, default=0)
    limit = serializers.IntegerField(min_value=1, max_value=LIMIT, default=LIMIT)


def links(field, related_id, sample_ids):
    result = defaultdict(list)
    for sample, related in field.through.objects.filter(
            sample_id__in=sample_ids).values_list('sample_id', related_id):
        result[sample].append(related)
    return {key: sorted(values) for key, values in result.items()}


@gzip_page
@api_view(['GET'])
@renderer_classes([JSONRenderer, CSVRenderer, JSONLinesRenderer])
def bulk_export(request):
    query = ExportQuery(data=request.query_params)
    unknown = set(request.query_params) - set(query.fields) - {'format'}
    if unknown or any(len(v) != 1 for _, v in request.query_params.lists()):
        raise ValidationError('Unknown or repeated filters.')
    query.is_valid(raise_exception=True)
    params = query.validated_data
    limit = params['limit']
    filters = {'study': 'sample__assay__study_id', 'assay': 'sample__assay_id',
               'sample': 'sample_id', 'strain': 'sample__strain', 'vector': 'sample__vector_id',
               'signal': 'signal_id', 'time_min': 'time__gte', 'time_max': 'time__lte'}
    # Filter via a subquery so sharing a study with multiple people never multiplies rows.
    assays = Assay.objects.filter(visible_through_study(request.user, 'study')).values('id')
    qs = Measurement.objects.filter(sample__assay_id__in=assays, pk__gt=params['after'],
                                    **{path: params[k] for k, path in filters.items() if k in params})
    rows = list(qs.order_by('pk').values(
        'sample_id', 'signal_id', 'time', 'value', measurement_id=F('pk'),
        study_id=F('sample__assay__study_id'), assay_id=F('sample__assay_id'),
        row=F('sample__row'), col=F('sample__col'), vector_id=F('sample__vector_id'),
        vector_name=F('sample__vector__name'), media_id=F('sample__media_id'),
        signal_name=F('signal__name'))[:limit + 1])
    after = rows[limit - 1]['measurement_id'] if len(rows) > limit else None
    rows = rows[:limit]
    ids = {r['sample_id'] for r in rows}
    for key, field in [('strain_id', Sample.strain), ('supplement_id', Sample.supplements)]:
        grouped = links(field, key, ids)
        for r in rows:
            r[key + 's'] = grouped.get(r['sample_id'], [])
    response = Response({'results': rows, 'next_after': after})
    if after is not None:
        response['X-Next-After'] = str(after)
    return response


class Reading(serializers.Serializer):
    row = serializers.IntegerField(min_value=0, max_value=2147483647)
    col = serializers.IntegerField(min_value=0, max_value=2147483647)
    signal_id = identifier()
    time = serializers.FloatField(validators=[finite])
    value = serializers.FloatField(validators=[finite])
    vector_id = identifier(required=False, allow_null=True)
    vector_name = serializers.CharField(max_length=100, trim_whitespace=False,
                                        required=False, allow_null=True)
    sequence = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    validate_sequence = staticmethod(normalize_sequence)
    media_id = identifier(required=False, allow_null=True)
    strain_ids = serializers.ListField(child=identifier(), required=False)
    supplement_ids = serializers.ListField(child=identifier(), required=False)

    def to_internal_value(self, data):
        if isinstance(data, dict) and data.keys() - FIELDS - {'sequence'}:
            raise ValidationError({'detail': 'Unknown measurement field.'})
        return super().to_internal_value(data)


class Batch(serializers.Serializer):
    assay = identifier()
    dry_run = serializers.BooleanField(default=False)
    rows = Reading(many=True, allow_empty=False, max_length=LIMIT)

    def to_internal_value(self, data):
        # Reject misspellings such as dryrun before they can cause a write.
        if isinstance(data, dict) and data.keys() - self.fields.keys():
            raise ValidationError({'detail': 'Unknown batch field.'})
        return super().to_internal_value(data)


def validate_refs(user, model, ids):
    ids.discard(None)
    if ids and model.objects.filter(owner=user, pk__in=ids).count() != len(ids):
        raise ValidationError(f'Unknown or unowned {model.__name__} ID.')


@api_view(['POST'])
@transaction.atomic
def bulk_import(request):
    batch = Batch(data=request.data)
    batch.is_valid(raise_exception=True)
    data = batch.validated_data
    # Serialize concurrent bulk requests for the same assay, including retries.
    assay = Assay.objects.select_for_update().filter(
        pk=data['assay'], study__owner=request.user).first()
    if not assay:
        raise NotFound('Writable assay not found.')
    rows = data['rows']
    coords = {}
    keys = set()
    for i, r in enumerate(rows):
        pos = (r['row'], r['col'])
        key = (*pos, r['signal_id'], r['time'])
        if key in keys:
            raise ValidationError(f'Duplicate measurement at row index {i}.')
        keys.add(key)
        meta = {k: r[k] for k in ('vector_id', 'vector_name', 'sequence', 'media_id',
                                  'strain_ids', 'supplement_ids') if k in r}
        for k in ('strain_ids', 'supplement_ids'):
            if k in meta:
                meta[k] = sorted(set(meta[k]))
        if coords.setdefault(pos, meta) != meta:
            raise ValidationError(f'Conflicting sample metadata at {pos}.')
    validate_refs(request.user, Signal, {r['signal_id'] for r in rows})
    samples = {}
    found = Sample.objects.filter(assay=assay, row__in={p[0] for p in coords},
                                  col__in={p[1] for p in coords}).select_related('vector')
    for s in found:
        pos = (s.row, s.col)
        if pos in coords:
            if pos in samples:
                raise ValidationError(f'Ambiguous sample at {pos}.')
            samples[pos] = s
    existing = {s.pk: p for p, s in samples.items()}
    strains = links(Sample.strain, 'strain_id', list(existing))
    supplements = links(Sample.supplements, 'supplement_id', list(existing))
    for pos, s in samples.items():
        if 'sequence' in coords[pos]:
            raise ValidationError(f'Sequence requires a new sample at {pos}.')
        actual = dict(vector_id=s.vector_id, vector_name=s.vector.name if s.vector else None,
                      media_id=s.media_id, strain_ids=strains.get(s.pk, []),
                      supplement_ids=supplements.get(s.pk, []))
        if any(actual[k] != v for k, v in coords[pos].items()):
            raise ValidationError(f'Existing sample metadata differs at {pos}.')
    previous = Measurement.objects.filter(
        sample_id__in=list(existing), signal_id__in={r['signal_id'] for r in rows},
        time__in={r['time'] for r in rows})
    for sample, signal, time in previous.values_list('sample_id', 'signal_id', 'time').iterator():
        if (*existing[sample], signal, time) in keys:
            raise ValidationError('Measurement already exists for this sample, signal and time.')

    new = {p: m for p, m in coords.items() if p not in samples}
    for field, model in [('strain_ids', Strain), ('supplement_ids', Supplement)]:
        validate_refs(request.user, model, {v for m in new.values() for v in m.get(field, [])})
    validate_refs(request.user, Media, {m.get('media_id') for m in new.values()})
    vector_ids = {m['vector_id'] for m in new.values() if m.get('vector_id')}
    vectors = dict(Vector.objects.filter(owner=request.user, pk__in=vector_ids).values_list('pk', 'name'))
    for m in new.values():
        if 'sequence' in m and (m.get('vector_id') or not m.get('vector_name')):
            raise ValidationError('Sequence requires vector_name without vector_id.')
        if m.get('vector_id'):
            vid = m['vector_id']
            if vid not in vectors or m.get('vector_name', vectors[vid]) != vectors[vid]:
                raise ValidationError('Unknown, unowned or mismatched vector.')
    named = [m for m in new.values() if m.get('vector_name') and not m.get('vector_id')]
    result = dict(samples_created=len(new), vectors_created=len(named),
                  measurements_created=len(rows), dry_run=data['dry_run'])
    if data['dry_run']:
        return Response(result)

    # Names need not be unique. Only explicit IDs reuse a vector across samples.
    dnas = Dna.objects.bulk_create([
        Dna(owner=request.user, name=m['vector_name'], sequence=m.get('sequence'))
        for m in named])
    created = Vector.objects.bulk_create([Vector(owner=request.user, name=d.name) for d in dnas])
    Vector.dnas.through.objects.bulk_create([
        Vector.dnas.through(vector_id=v.pk, dna_id=d.pk) for v, d in zip(created, dnas)])
    for m, v in zip(named, created):
        m['vector_id'] = v.pk
    added = Sample.objects.bulk_create([
        Sample(assay=assay, row=p[0], col=p[1], media_id=m.get('media_id'),
               vector_id=m.get('vector_id')) for p, m in new.items()])
    samples.update(zip(new, added))
    Sample.strain.through.objects.bulk_create([
        Sample.strain.through(sample_id=s.pk, strain_id=v)
        for s, m in zip(added, new.values()) for v in m.get('strain_ids', [])])
    Sample.supplements.through.objects.bulk_create([
        Sample.supplements.through(sample_id=s.pk, supplement_id=v)
        for s, m in zip(added, new.values()) for v in m.get('supplement_ids', [])])
    measurements = Measurement.objects.bulk_create([
        Measurement(sample=samples[r['row'], r['col']], signal_id=r['signal_id'],
                    time=r['time'], value=r['value']) for r in rows])
    return Response(dict(result, sample_ids=[m.sample_id for m in measurements],
                         measurement_ids=[m.pk for m in measurements]), status=201)
