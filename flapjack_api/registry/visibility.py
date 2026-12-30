from django.db.models import Q

from .models import Strain


def visible_through_study(user, path, own_owner=False):
    """Rows reachable through a study the requester is allowed to read.

    `path` is the query path from the model being filtered to Study, or the
    empty string when filtering Study itself. Anonymous callers get the public
    branch only; the owner and shared_with branches need a real user, and
    comparing against AnonymousUser raises rather than matching nothing.

    `own_owner` adds the model's own owner field, so a row you created stays
    visible before it is used in any study. Only for models that have one:
    Assay, Sample and Measurement do not, and asking for it raises FieldError.
    """
    prefix = f'{path}__' if path else ''
    q = Q(**{f'{prefix}public': True})
    if not user.is_authenticated:
        return q
    q |= Q(**{f'{prefix}owner': user}) | Q(**{f'{prefix}shared_with': user})
    if own_owner:
        q |= Q(owner=user)
    return q


def visible_strains(user):
    """Use the same strain IDs for registry reads, sample links and imports."""
    return Strain.objects.filter(visible_through_study(
        user, own_owner=True, path='samples__assay__study')).distinct()
