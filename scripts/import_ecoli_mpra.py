"""Import KosuriLab/ecoli_promoter_mpra's combined expression table into Flapjack."""
import argparse
import csv
import hashlib
import io
import math
from pathlib import Path
from typing import NamedTuple

if __package__:
    from .flapjack_import import client, ensure, fetch
    from .flapjack_import.sequences import dna
else:
    from flapjack_import import client, ensure, fetch
    from flapjack_import.sequences import dna

REV = "484abdb6ba2d398501009ee6eb25ca7f190d3b4c"
FILE = "tss_scramble_peak_expression_model_format.txt"
URL = f"https://raw.githubusercontent.com/KosuriLab/ecoli_promoter_mpra/{REV}/processed_data/combined/{FILE}"
SHA256 = "50ee37ba503c7627231c85d69acad8fa568b49f317189caacb226077105a4219"
COLUMNS = {"inactive": 1, "active": 2}


class Record(NamedTuple):
    sequence: str
    value: float
    name: str
    col: int


def parse(data):
    records = {}
    for line, fields in enumerate(csv.reader(io.StringIO(data.decode()), delimiter="\t"), 1):
        try:
            seq, expression, start, end, name, label = fields
            value = float(expression)
            if not math.isfinite(value) or not name.strip() or len(name) > 67:
                raise ValueError("Invalid expression or identifier")
            if (start, end) != ("NA", "NA"):
                int(start), int(end)
            records[line] = Record(dna(seq), value, name, COLUMNS[label])
        except (KeyError, ValueError) as exc:
            raise ValueError(f"Invalid MPRA source line {line}: {exc}") from exc
    if not records:
        raise ValueError("Empty MPRA table")
    return records


def vector_names(records):
    names = {}
    for r in records.values():
        if r.sequence not in names:
            digest = hashlib.sha256(r.sequence.encode()).hexdigest()[:20]
            names[r.sequence] = f"MPRA {r.name} {digest}"
    if len(set(names.values())) != len(names):
        raise ValueError("Ambiguous vector names")
    return names


def reconcile(api, assay, signal, records, names):
    """Check every exported endpoint and resolve IDs for repeated sequences."""
    seen, vectors, reverse = set(), {}, {}
    after = 0
    while after is not None:
        page = api.rest("GET", "bulk_export", assay=assay, after=after, limit=5000)
        for item in page["results"]:
            line = item["row"]
            r = records.get(line)
            vid = item["vector_id"]
            if (r is None or line in seen or item["assay_id"] != assay
                    or item["signal_id"] != signal or item["time"] != 0
                    or item["col"] != r.col or item["value"] != r.value
                    or item["media_id"] is not None or item["strain_ids"] or item["supplement_ids"]
                    or not vid or item["vector_name"] != names[r.sequence]
                    or vectors.setdefault(r.sequence, vid) != vid
                    or reverse.setdefault(vid, r.sequence) != r.sequence):
                raise ValueError(f"Conflicting or duplicate MPRA record at source line {line}")
            seen.add(line)
        after = page["next_after"]
    return seen, vectors


def sync(api, assay, signal, records, names, batch_size):
    seen, vectors = reconcile(api, assay, signal, records, names)
    initial = len(seen)
    # First create one sample per new sequence. Bulk export supplies vector IDs
    # for the remaining samples without a registry lookup per sequence.
    for create in (True, False):
        assigned = set(vectors)
        batch = []

        def flush():
            # pyFlapjack.bulk_import currently drops the sequence column.
            result = api.rest("POST", "bulk_import", assay=assay, rows=batch, dry_run=False)
            if (result["measurements_created"] != len(batch)
                    or result["samples_created"] != len(batch)
                    or result["vectors_created"] != (len(batch) if create else 0)):
                raise RuntimeError("Unexpected bulk counts. Rerun to reconcile.")
            batch.clear()

        if len(seen) == len(records):
            break
        for line, r in records.items():
            if line in seen:
                continue
            row = dict(row=line, col=r.col, time=0, signal_id=signal, value=r.value)
            if create:
                if r.sequence in assigned:
                    continue
                assigned.add(r.sequence)
                row.update(vector_name=names[r.sequence], sequence=r.sequence)
            else:
                row["vector_id"] = vectors[r.sequence]
            batch.append(row)
            if len(batch) == batch_size:
                flush()
        if batch:
            flush()
        seen, vectors = reconcile(api, assay, signal, records, names)
        print(f"Verified {len(seen)} endpoints, {len(vectors)} vectors", flush=True)
        if len(vectors) != len(names):
            raise RuntimeError("Missing vectors after import")
    if len(seen) != len(records):
        raise RuntimeError("Incomplete import")
    return len(seen) - initial


def upload(api, records, names, temperature, batch_size):
    study = ensure(api, "study", name="KosuriLab • E. coli promoter MPRA • combined", public=False,
                   description=f"{URL}\nSHA256 {SHA256}\nOne sample per source line. "
                   "Identical sequences share a vector labelled with the first source ID and sequence hash. "
                   "Use the source line for original identifiers and coordinates.")
    signal = ensure(api, "signal", name="MPRA expression (published scale)", color="#4365aa",
                    description=f"[ecoli_promoter_mpra #{study}]\nColumn 2, unchanged, including negative values.")
    assay = ensure(api, "assay", name="Combined TSS, scramble and peak table", study=study,
                   machine="MPRA", temperature=temperature,
                   description="Time 0 denotes an endpoint. Virtual row = 1-based source line. "
                   "Column 1 = inactive, 2 = active (source labels). Temperature supplied at import. "
                   "Repeated sequences are separate observations, not assumed independent replicates.")
    print(f"Private study {study}, assay {assay}", flush=True)
    return sync(api, assay, signal, records, names, batch_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="read a local copy of the pinned table")
    parser.add_argument("--cache", type=Path, default=Path("ecoli-mpra-data"), help="source archive directory")
    parser.add_argument("--temperature", type=float, help="verified assay temperature in °C (required for upload)")
    parser.add_argument("--session", action="store_true", help="use saved pyFlapjack credentials")
    parser.add_argument("--batch-size", type=int, default=1000)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="local validation only (default)")
    mode.add_argument("--commit", action="store_true", help="create or resume a private import")
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 5000:
        parser.error("--batch-size must be between 1 and 5000")
    if args.commit and (args.temperature is None or not math.isfinite(args.temperature)):
        parser.error("--commit requires a finite --temperature in °C")
    archive = args.cache / FILE
    records = parse(fetch(URL, SHA256, cache=archive, source=args.source))
    names = vector_names(records)
    active = sum(r.col == 2 for r in records.values())
    print(f"Source: {archive}\n{len(records)} endpoints, {len(names)} unique sequences, "
          f"{active} active, {len(records)-active} inactive")
    if args.commit:
        added = upload(client(args), records, names, args.temperature, args.batch_size)
        print(f"Added {added} measurements.")
    else:
        print("Local preview only. No database writes.")


if __name__ == "__main__":
    main()
