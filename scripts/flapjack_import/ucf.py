"""Shared Cello UCF v1/v2 measurements, sequences and archival tables."""
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional
import csv
import io
import json
import math
import re

from .cytometry import summarize
from .sources import save
from .sequences import dna

REV = "222827d30a28730404f0601d64f63436354fee9d"
SIGNALS = {
    "Mean fluorescence (RPU)": ("#13847c", "Arithmetic mean weighted by histogram mass."),
    "Median fluorescence (RPU)": ("#c99400", "First bin reaching 50% cumulative mass."),
    "Fluorescence SD (RPU)": ("#3d71ad", "Population SD within the histogram."),
    "Fluorescence CV": ("#9358a3", "Population SD divided by mean, as a fraction."),
    "Relative growth": ("#b65044", "Dimensionless UCF toxicity table output, untransformed."),
}


@dataclass
class Sample:
    vector: str
    input_rpu: Optional[float]
    iptg_mm: Optional[float]
    values: dict


def observations(histograms, growth):
    """Independent measurements, even when two input coordinates coincide."""
    cytometry, growth_values = {}, {}
    for table in histograms:
        x = table["x"]
        if not math.isfinite(x) or x in cytometry:
            raise ValueError("Invalid or repeated cytometry input")
        cytometry[x] = summarize(table["bin"], table["output"])
    if len(growth["x"]) != len(growth["output"]):
        raise ValueError("Mismatched growth arrays")
    for x, value in zip(growth["x"], growth["output"]):
        if not math.isfinite(x) or not math.isfinite(value) or x in growth_values:
            raise ValueError("Invalid or repeated growth input")
        growth_values[x] = {"Relative growth": value}
    return cytometry, growth_values


def parts_catalog(records, standard, label, field="integrated_sequence"):
    # Keep duplicate-name variants separate. A structure referencing just
    # the ambiguous name links to a null placeholder, never a guessed allele.
    variants = defaultdict(dict)
    for i, part in enumerate(records):
        if part["collection"] == "parts":
            variants[part["name"]].setdefault(dna(part["dnasequence"]), []).append(i)
    parts = {}
    for name, versions in variants.items():
        if len(versions) == 1:
            parts[name] = next(iter(versions))
        else:
            parts[name] = None
            for sequence, indices in versions.items():
                parts[f"{name} [UCF index {indices[0]}]"] = sequence
    genbank = "\n".join(standard[field])
    origin = genbank.split("ORIGIN", 1)[1].split("//", 1)[0]
    parts[label] = dna(re.sub("[0-9]", "", origin))
    return parts


def signal_definitions(unit):
    return {name.replace("(RPU)", f"({unit})"): details for name, details in SIGNALS.items()}


def archive_tables(folder, url, digest, caveat, samples, histograms, unit="RPU", sensor=False):
    payload = {"source": url, "sha256": digest, "provenance": caveat,
               "units": unit, "histograms": histograms}
    save(folder / "histograms.json", (json.dumps(payload, indent=2) + "\n").encode())
    for kind, rows in samples.items():
        table = io.StringIO()
        writer = csv.writer(table, lineterminator="\n")
        labels = list(next(iter(rows.values())).values)
        extra = ["IPTG (mM, provisional)"] if sensor else []
        writer.writerow(["row", "col", "vector", f"Input ({unit})", *extra, *labels])
        for (row, col), sample in rows.items():
            if sample.values.keys() != set(labels):
                raise ValueError(f"Inconsistent signals in {kind}")
            writer.writerow([row, col, sample.vector, sample.input_rpu,
                             *([sample.iptg_mm] if sensor else []),
                             *(sample.values[k] for k in labels)])
        save(folder / f"{kind}.csv", table.getvalue().encode())
