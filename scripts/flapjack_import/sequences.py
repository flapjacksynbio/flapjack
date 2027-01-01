import re


# Mirror registry.sequences without requiring Django for offline imports.
MAX_SEQUENCE_LENGTH = 100_000


def normalize_sequence(text):
    """Canonicalize nullable DNA, rejecting values the API would silently discard."""
    if text is None:
        return None
    if not isinstance(text, str):
        raise ValueError("Expected a DNA string or null")
    sequence = "".join(text.split())
    if not sequence:
        return None
    if len(sequence) > MAX_SEQUENCE_LENGTH:
        raise ValueError(f"DNA exceeds the API limit of {MAX_SEQUENCE_LENGTH} bases")
    if not sequence.isascii() or not re.fullmatch("[ACGTRYSWKMBDHVN]+", sequence.upper()):
        raise ValueError("Invalid IUPAC DNA")
    return sequence.upper()


def dna(text):
    """Require a nonempty sequence for an explicitly sequenced UCF part."""
    sequence = normalize_sequence(text)
    if sequence is None:
        raise ValueError("Missing DNA sequence")
    return sequence


def unique_keys(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"Duplicate device or plasmid key: {name}")
        result[name] = value
    return result


def dna_plan(labels, entries):
    """Resolve shared plasmids once per import, independent of input order."""
    if not isinstance(entries, dict) or set(entries) - set(labels):
        raise ValueError("Expected JSON object keyed by exact selected device labels")
    members, sequences = {}, {}
    for label in labels:
        parts = entries.get(label)
        if isinstance(parts, str) or label not in entries:
            parts = {label: parts}
        if not isinstance(parts, dict) or not parts:
            raise ValueError(f"Expected a sequence or nonempty plasmid map for {label}")
        members[label] = list(parts)
        for name, seq in parts.items():
            if not name or name != name.strip() or len(name) > 100:
                raise ValueError(f"Invalid plasmid name for {label}")
            sequences.setdefault(name, None)
            seq = normalize_sequence(seq)
            if seq is None:
                continue
            if sequences[name] is not None and sequences[name] != seq:
                raise ValueError(f"Conflicting sequences for shared plasmid {name}")
            sequences[name] = seq
    return members, sequences
