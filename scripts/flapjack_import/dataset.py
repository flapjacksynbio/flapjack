"""A study in source coordinates, before resolving any API IDs."""
from dataclasses import dataclass, field
from typing import Optional
import math

from .sequences import normalize_sequence


@dataclass
class Sample:
    # A reusable sequence of (signal name, elapsed hours, value) triples.
    readings: list
    vector: Optional[str] = None
    media: Optional[str] = None
    strains: tuple = ()
    supplements: tuple = ()


@dataclass
class Assay:
    name: str
    temperature: float
    machine: str
    description: str
    samples: dict = field(default_factory=dict)

    def add(self, row, col, sample):
        if (row, col) in self.samples:
            raise ValueError(f"Repeated sample position in {self.name}: {(row, col)}")
        self.samples[row, col] = sample


@dataclass
class Dataset:
    name: str
    namespace: str
    description: str
    doi: str = ""
    sequences: dict = field(default_factory=dict)  # part -> sequence or None
    vectors: dict = field(default_factory=dict)    # vector -> part names
    signals: dict = field(default_factory=dict)    # signal -> (color, description)
    media: dict = field(default_factory=dict)
    strains: dict = field(default_factory=dict)
    chemicals: dict = field(default_factory=dict)
    supplements: dict = field(default_factory=dict)  # label -> (chemical, molar)
    assays: list = field(default_factory=list)

    def validate(self):
        if not self.name or not self.assays or len({a.name for a in self.assays}) != len(self.assays):
            raise ValueError("Expected a study and distinct assays")
        for name, sequence in self.sequences.items():
            self.sequences[name] = normalize_sequence(sequence)
        for name, parts in self.vectors.items():
            if not parts or len(set(parts)) != len(parts) or set(parts) - self.sequences.keys():
                raise ValueError(f"Invalid DNA references for {name}")
        for label, (chemical, concentration) in self.supplements.items():
            if chemical not in self.chemicals or not math.isfinite(concentration) or concentration < 0:
                raise ValueError(f"Invalid supplement: {label}")
        for assay in self.assays:
            if not assay.name or not assay.samples or not math.isfinite(assay.temperature):
                raise ValueError(f"Invalid assay: {assay.name}")
            for pos, sample in assay.samples.items():
                if (len(pos) != 2 or any(type(x) is not int or x < 1 for x in pos)
                        or (sample.vector is not None and sample.vector not in self.vectors)
                        or (sample.media is not None and sample.media not in self.media)
                        or set(sample.strains) - self.strains.keys()
                        or set(sample.supplements) - self.supplements.keys()
                        or len(set(sample.strains)) != len(sample.strains)
                        or len(set(sample.supplements)) != len(sample.supplements)
                        or not sample.readings):
                    raise ValueError(f"Invalid sample in {assay.name} at {pos}")
                seen = set()
                for label, time, value in sample.readings:
                    if (label not in self.signals or not math.isfinite(time) or time < 0
                            or not math.isfinite(value) or (label, time) in seen):
                        raise ValueError(f"Invalid or duplicate reading: {assay.name} {pos} {label} {time}")
                    seen.add((label, time))
