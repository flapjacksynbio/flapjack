import logging
import re

from django.core.exceptions import ValidationError

logger = logging.getLogger(__name__)

MAX_SEQUENCE_LENGTH = 100_000
DNA_PATTERN = '^[ACGTRYSWKMBDHVN]+$'


def normalize_sequence(value):
    """Return canonical IUPAC DNA or None when no sequence can be stored."""
    if value is None:
        return None
    value = ''.join(value.split())
    if not value:
        return None
    if len(value) > MAX_SEQUENCE_LENGTH:
        logger.warning('Discarding DNA sequence of %d bases (limit %d).',
                       len(value), MAX_SEQUENCE_LENGTH)
        return None
    if not value.isascii() or not re.fullmatch(DNA_PATTERN, value.upper()):
        raise ValidationError('Sequence must contain only IUPAC DNA bases.')
    return value.upper()
