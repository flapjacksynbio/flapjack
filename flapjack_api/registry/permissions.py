from rest_framework.permissions import BasePermission, IsAuthenticated, SAFE_METHODS


class ReadAnyWriteAuthenticated(BasePermission):
    """Anonymous reads, authenticated writes.

    Read access is still bounded by each viewset's get_queryset, which admits a
    row only through a study that is public, owned, or shared. This class only
    decides whether the request gets that far.
    """

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated)


class StudyPermission(ReadAnyWriteAuthenticated):
    """Only the study owner may edit it."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return request.user == obj.owner


class AssayPermission(ReadAnyWriteAuthenticated):
    """Only the parent study owner may edit an assay."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return request.user == obj.study.owner


class MediaPermission(ReadAnyWriteAuthenticated):
    """Only the owner may edit a medium with no samples."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return request.user.pk == obj.owner_id and not obj.sample_set.exists()


class StrainPermission(ReadAnyWriteAuthenticated):
    """Only the owner may edit a strain with no samples."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return request.user.pk == obj.owner_id and not obj.samples.exists()


class ChemicalPermission(ReadAnyWriteAuthenticated):
    """Only the owner may edit a chemical with no supplements."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            # The return was missing here, so this fell through to None and
            # every chemical detail read was refused, including the owner's.
            return True
        return request.user.pk == obj.owner_id and not obj.supplement_set.exists()

class SupplementPermission(ReadAnyWriteAuthenticated):
    """Only the owner may edit a supplement with no samples."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return request.user.pk == obj.owner_id and not obj.samples.exists()


class DnaPermission(ReadAnyWriteAuthenticated):
    """The caller must own every study that uses this DNA through a vector."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        else:
            for vector in obj.vectors.all():
                for sample in vector.sample_set.all():
                    if request.user != sample.assay.study.owner:
                        return False
            return True


class VectorPermission(ReadAnyWriteAuthenticated):
    """The caller must own every study that uses this vector."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        else:
            for sample in obj.sample_set.all():
                if request.user != sample.assay.study.owner:
                    return False
            return True


class SamplePermission(ReadAnyWriteAuthenticated):
    """Editing requires ownership of the parent study."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return request.user == obj.assay.study.owner


class SignalPermission(ReadAnyWriteAuthenticated):
    """Only the owner may edit a signal without measurements."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return request.user.pk == obj.owner_id and not obj.measurement_set.exists()


class MeasurementPermission(ReadAnyWriteAuthenticated):
    """Editing requires ownership of the sample’s study."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        else:
            return request.user == obj.sample.assay.study.owner

class UserPermission(IsAuthenticated):
    """Allow authenticated reads from the identifier lookup."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True