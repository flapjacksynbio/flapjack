from rest_framework import serializers
from django.contrib.auth.models import User
from .models import *
from .visibility import visible_strains


class StudySerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())
    is_owner = serializers.SerializerMethodField()
    is_shared_with_me = serializers.SerializerMethodField()
    collaborators = serializers.SerializerMethodField()
    shared_with = serializers.SlugRelatedField(
        many=True,
        slug_field='email',
        queryset=User.objects.all(),
        required=False
    )

    class Meta:
        model = Study
        fields = '__all__'

    def get_is_owner(self, obj):
        return self.context['request'].user.id == obj.owner_id

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Only the owner manages sharing. Public readers need no email list.
        if not data['is_owner']:
            data['shared_with'] = []
            data['collaborators'] = []
        return data

    def get_collaborators(self, obj):
        # shared_with writes by email, so it cannot also carry usernames. This
        # read-only companion lets the dialog show a name with the address
        # beneath it rather than a bare list of addresses.
        return [{'username': u.username, 'email': u.email}
                for u in obj.shared_with.all()]

    def get_is_shared_with_me(self, obj):
        # Distinct from merely being visible: a public study is readable by
        # everyone but there is nothing to leave.
        user = self.context['request'].user
        if not user.is_authenticated:
            return False
        return any(u.pk == user.pk for u in obj.shared_with.all())


class AssaySerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()

    def validate_study(self, study):
        if study.owner_id != self.context['request'].user.pk:
            raise serializers.ValidationError('You must own the destination study.')
        return study

    class Meta:
        model = Assay
        fields = '__all__'


class MediaSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    class Meta:
        model = Media
        fields = '__all__'


class StrainSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    class Meta:
        model = Strain
        fields = '__all__'


class ChemicalSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    class Meta:
        model = Chemical
        fields = '__all__'


class SupplementSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    class Meta:
        model = Supplement
        fields = '__all__'


class DnaSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    class Meta:
        model = Dna
        fields = '__all__'


class VectorAllSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    dnas = DnaSerializer(many=True)
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    class Meta:
        model = Vector
        fields = '__all__'
        
class VectorSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    class Meta:
        model = Vector
        fields = '__all__'


class VisibleStrainField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self):
        return visible_strains(self.context['request'].user)


class SampleSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    strain = VisibleStrainField(many=True, allow_empty=False)

    def validate_assay(self, assay):
        if assay.study.owner_id != self.context['request'].user.pk:
            raise serializers.ValidationError('You must own the destination study.')
        return assay

    class Meta:
        model = Sample
        fields = '__all__'


class SampleSerializerCreate(SampleSerializer):
    """POST uses this smaller field set. PATCH attaches supplements and sboluri."""

    class Meta(SampleSerializer.Meta):
        fields = ['id', 'assay', 'media', 'strain', 'row', 'col', 'vector']


class SignalSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    def validate_color(self, value):
        return value.lower()

    class Meta:
        model = Signal
        fields = '__all__'
        extra_kwargs = {'color': {'allow_blank': True}}


class MeasurementSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()

    def validate_sample(self, sample):
        if sample.assay.study.owner_id != self.context['request'].user.pk:
            raise serializers.ValidationError('You must own the destination study.')
        return sample

    class Meta:
        model = Measurement
        fields = '__all__'


class UserSerializer(serializers.ModelSerializer):
    id = serializers.ReadOnlyField()

    class Meta:
        model = User
        # Explicit whitelist. '__all__' on auth.User serializes the password
        # hash and the is_superuser/is_staff flags to any authenticated caller.
        # Only what the share-study picker needs is exposed.
        fields = ['id', 'username', 'email']
