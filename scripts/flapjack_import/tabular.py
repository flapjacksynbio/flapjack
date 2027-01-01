"""Configurable flat tables with one row per sample or sample/time pair."""
import csv
import hashlib
import json

from .dataset import Assay, Dataset, Sample
from .sequences import normalize_sequence, unique_keys

MOLAR = {"M": 1, "mM": 1e-3, "uM": 1e-6, "µM": 1e-6, "nM": 1e-9, "pM": 1e-12}


def read_table(path, sheet=None):
    if path.suffix.lower() == ".xlsx":
        import openpyxl
        book = openpyxl.load_workbook(path, data_only=True, read_only=True)
        try:
            yield from records(book[sheet].values)
        finally:
            book.close()
    elif path.suffix.lower() in (".csv", ".tsv"):
        with path.open(encoding="utf-8-sig", newline="") as f:
            yield from records(csv.reader(f, delimiter="\t" if path.suffix.lower() == ".tsv" else ","))
    else:
        raise ValueError("Expected CSV, TSV or XLSX")


def records(rows):
    rows = iter(rows)
    names = next(rows, ())
    if not names or not all(names) or len(set(names)) != len(names):
        raise ValueError("Missing or duplicate column names")
    for i, row in enumerate(rows, 2):
        if all(v in ("", None) for v in row):
            continue
        if len(row) != len(names):
            raise ValueError(f"Wrong number of fields on row {i}")
        yield dict(zip(names, row))


def load(path):
    if path.suffix in (".yaml", ".yml"):
        import yaml
        config = yaml.safe_load(path.read_text())
    else:
        config = json.loads(path.read_text(), object_pairs_hook=unique_keys)
    source = config["source"]
    file = path.parent / source["file"]
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    if digest != source.get("sha256", digest):
        raise ValueError("Source checksum mismatch")
    study = config["study"]
    settings = config["assay"]
    columns = config["columns"]
    if not columns.keys() <= {"row", "col", "sample", "time", "vector", "sequence", "replicate"}:
        raise ValueError("Unrecognized column mapping")
    if ("row" in columns) != ("col" in columns):
        raise ValueError("Specify both row and col")
    if "sequence" in columns and "vector" not in columns:
        raise ValueError("A sequence requires a vector")
    if "time" in columns and not ({"sample", "row"} & columns.keys()):
        raise ValueError("Time series require sample identifiers or well coordinates")
    reader = source.get("reader", "table")
    if reader not in ("table", "endpoints", "summary", "library", "plate"):
        raise ValueError(f"Unsupported reader {reader}")
    factor = {"h": 1, "min": 60, "s": 3600}[source.get("time_unit", "h")]
    description = (f"{study.get('description', '')}\n{source['file']} SHA256 {digest}\n"
                   f"Mapping SHA256 {hashlib.sha256(path.read_bytes()).hexdigest()}")
    plan = Dataset(study["name"], "Table", description, doi=study.get("doi", ""))
    assay = Assay(settings["name"], float(settings["temperature"]),
                  settings.get("machine", "Unspecified"), settings.get("description", ""))
    plan.assays.append(assay)
    for name, spec in config["signals"].items():
        plan.signals[name] = spec.get("color", "#15736b"), spec.get("unit", "Unspecified")
    if "strain" in settings:
        plan.strains[settings["strain"]] = "Source table strain"
    if "media" in settings:
        plan.media[settings["media"]] = "Source table medium"
    positions, identities = {}, {}
    for i, row in enumerate(read_table(file, source.get("sheet")), 1):
        fields = {k: row[v] for k, v in columns.items()}
        identity = fields.get("sample", i if "row" not in fields else None), fields.get("replicate")
        if "sample" in fields and identity[0] in ("", None):
            raise ValueError("Missing sample identifier")
        if "row" in fields:
            pos = tuple(int(str(fields[k])) for k in ("row", "col"))
        else:
            pos = positions.setdefault(identity, (len(positions) + 1, 1))
        vector = fields.get("vector")
        if "vector" in fields:
            if vector in (None, ""):
                raise ValueError("Missing vector name")
            vector = str(vector)
            sequence = normalize_sequence(fields.get("sequence"))
            previous = plan.sequences.get(vector)
            if previous and sequence and previous != sequence:
                raise ValueError(f"Inconsistent sequence for {vector}")
            plan.sequences[vector] = previous or sequence
            plan.vectors[vector] = [vector]
        doses = []
        for chemical, spec in config.get("supplements", {}).items():
            value = row[spec["column"]]
            if value in (None, ""):
                continue
            unit = spec["unit"]
            label = f"{chemical} {float(value)} {unit}"
            plan.chemicals[chemical] = chemical
            plan.supplements[label] = chemical, float(value) * MOLAR[unit]
            doses.append(label)
        if pos not in assay.samples:
            assay.add(*pos, Sample([], vector, settings.get("media"), tuple(plan.strains), tuple(doses)))
            identities[pos] = identity
        sample = assay.samples[pos]
        if (identities[pos], sample.vector, sample.supplements) != (identity, vector, tuple(doses)):
            raise ValueError(f"Sample metadata changed at {pos}")
        hour = float(fields.get("time", 0)) / factor
        for name, spec in config["signals"].items():
            value = row[spec["column"]]
            if value not in (None, ""):
                sample.readings.append((name, hour, float(value)))
    assay.description += "\nPosition to [sample, replicate]: " + json.dumps(
        {f"{r},{c}": v for (r, c), v in identities.items()})
    plan.validate()
    return plan
