#!/usr/bin/env python3
"""Import pinned E. coli Cello v1 UCFs. Preview locally unless --commit is set.

    python3 scripts/import_ecoli_cello.py --all
    python3 scripts/import_ecoli_cello.py --library Eco1C1G1T1 --session --commit
"""
import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from .flapjack_import import Assay, Dataset, Sample, api_options, client, fetch, save, upload
    from .flapjack_import import ucf
else:
    from flapjack_import import Assay, Dataset, Sample, api_options, client, fetch, save, upload
    from flapjack_import import ucf

BASE = f"https://raw.githubusercontent.com/CIDARLAB/Cello-UCF/{ucf.REV}/files/v1/ucf/Eco/"
DEFAULT = "Eco1C1G1T1"
# Digest, related publication, number of gates, growth points per gate, unit.
LIBRARIES = {
    DEFAULT: ("55700031d764a7741251ea63ca5773fbe29bdaca25715968c87847c27837acf5",
              "10.1126/science.aac7341", 20, 12, "RPU"),
    "Eco1C1G1T0": ("04538465d0047b4654c686aca23948e19c1b9b0b557e04787b094c4484eccc69",
                   "10.1126/science.aac7341", 14, 12, "RPU"),
    "Eco1C2G2T2": ("825f40f5de2de1537c727f100eb7fe78a188302ce8e28e1455deb51b8cec4832",
                   "10.15252/msb.20199401", 18, 15, "RPU"),
    "Eco2C1G3T1": ("4c3ee8eaad37060ef4576e64d37e396dcaa500054e073ada1ad8188819fa6059",
                   "10.15252/msb.20209584", 14, 12, "RPUG"),
}
NOTES = ("Processed UCF tables. Input activity is a condition only. No inducer or dose "
         "inferred. Time zero denotes an endpoint. Coordinates are virtual. "
         "Repeated profiles across gates or libraries are not independent replicates. "
         "Each vector links named UCF parts, not an assembled construct. Conflicting "
         "part sequences are stored by source index with an unresolved name placeholder.")


def index(records, collection):
    result = {}
    for item in records:
        if item["collection"] != collection:
            continue
        name = item["gate_name"]
        if name in result:
            raise ValueError(f"Duplicate {collection} entry for {name}")
        result[name] = item
    return result


def profile_id(values):
    """Stable across v1 gate labels and optional maps_to_variable annotations."""
    return hashlib.sha256(json.dumps(values, allow_nan=False).encode()).hexdigest()


def parse(records, library):
    digest, doi, count, growth_points, unit = LIBRARIES[library]
    header, = [r for r in records if r["collection"] == "header"]
    standard, = [r for r in records if r["collection"] == "measurement_std"]
    host = header["organism"]
    if not host.startswith("Escherichia coli ") or standard["signal_carrier_units"] != unit:
        raise ValueError("Unexpected UCF host or unit")
    parts = ucf.parts_catalog(records, standard, library + " measurement standard", "plasmid_sequence")
    gates, structures, hist, growth = (index(records, key) for key in
                                       ("gates", "gate_parts", "gate_cytometry", "gate_toxicity"))
    if len(gates) != count or not gates.keys() == structures.keys() == hist.keys() == growth.keys():
        raise ValueError("Incomplete UCF gate collections")

    url = BASE + library + ".UCF.json"
    medium = "M9 minimal media"
    study = Dataset(f"E. coli Cello | {library} | UCF v1", "Cello",
                    f"{url}\nSHA256 {digest}\n{NOTES}\nUCF header: {json.dumps(header)}",
                    doi="https://doi.org/" + doi, sequences=parts,
                    signals=ucf.signal_definitions(unit), media={medium: header["media"]},
                    strains={host: header["genome"]})
    tables = {"cytometry": {}, "growth": {}}
    profiles = {}
    histograms = []
    for row, name in enumerate(gates, 1):
        entry = structures[name]
        refs = {part for c in entry["expression_cassettes"] for part in c["cassette_parts"]}
        if not refs:
            raise ValueError(f"Missing cassette for {name}")
        study.vectors[name] = sorted(refs | {entry["promoter"]})
        raw = hist[name]["cytometry_data"]
        histograms.append({"gate": name, "row": row, "function": hist[name]})
        points = [{"x": h["input"], "bin": h["output_bins"], "output": h["output_counts"]}
                  for h in raw]
        tox = growth[name]
        cyto, relative = ucf.observations(points, {"x": tox["input"], "output": tox["growth"]})
        if len(cyto) != 12 or len(relative) != growth_points:
            raise ValueError(f"Unexpected grid for {name}")
        profiles[name] = {
            "row": row,
            "cytometry": profile_id([[p["x"], p["bin"], p["output"]] for p in points]),
            "growth": profile_id([tox["input"], tox["growth"]]),
        }
        for kind, values in (("cytometry", cyto), ("growth", relative)):
            for col, x in enumerate(sorted(values), 1):
                signals = {k.replace("(RPU)", f"({unit})"): v for k, v in values[x].items()}
                tables[kind][row, col] = ucf.Sample(name, x, None, signals)

    for kind, rows in tables.items():
        coords = {f"{r},{c}": [s.vector, s.input_rpu] for (r, c), s in rows.items()}
        ids = {k: v[kind] for k, v in profiles.items()}
        assay = Assay(f"Gate {kind} | UCF v1", float(header["temperature"]),
                      "Flow cytometry" if kind == "cytometry" else "Unspecified in UCF",
                      f"{NOTES}\nGate profile SHA256: {json.dumps(ids)}\n"
                      f"row,col to [gate, input ({unit})]: {json.dumps(coords)}")
        for pos, item in rows.items():
            readings = [(signal, 0, value) for signal, value in item.values.items()]
            assay.add(*pos, Sample(readings, item.vector, medium, (host,)))
        study.assays.append(assay)
    study.validate()
    return study, tables, histograms, profiles


def archive(folder, library, source=None):
    digest, _, _, _, unit = LIBRARIES[library]
    filename = library + ".UCF.json"
    url = BASE + filename
    data = fetch(url, digest, folder / filename, source)
    study, tables, histograms, profiles = parse(json.loads(data), library)
    ucf.archive_tables(folder, url, digest, NOTES, tables, histograms, unit)
    for name, obj in (("profiles", profiles), ("vectors", study.vectors), ("parts", study.sequences)):
        save(folder / (name + ".json"), (json.dumps(obj, indent=2) + "\n").encode())
    return study, profiles


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--library", choices=LIBRARIES, default=DEFAULT)
    group.add_argument("--all", action="store_true", help="one study per library, including overlapping profiles")
    parser.add_argument("--output-dir", type=Path, default=Path("ecoli-cello-data"))
    parser.add_argument("--ucf", type=Path, help="local UCF file or folder containing pinned files")
    args = api_options(parser)
    if args.all and args.ucf and not args.ucf.is_dir():
        parser.error("--all requires a directory if using --ucf")
    studies, distinct = [], set()
    for library in LIBRARIES if args.all else [args.library]:
        source = args.ucf
        if source and source.is_dir():
            source = source / (library + ".UCF.json")
        plan, profiles = archive(args.output_dir / library, library, source)
        studies.append(plan)
        distinct.update(v["cytometry"] for v in profiles.values())
        print(f"{library}: {len(profiles)} gates, {sum(bool(x) for x in plan.sequences.values())} sequences")
        for assay in plan.assays:
            print(f"  {assay.name}: {len(assay.samples)} samples, "
                  f"{sum(len(s.readings) for s in assay.samples.values())} measurements")
    print(f"{len(distinct)} distinct cytometry profiles. {NOTES}")
    if args.commit:
        api = client(args)
        for study in studies:
            upload(api, study, args.batch_size,
                   fill_missing_sequences=args.fill_missing_sequences)
    else:
        print(f"Preview only. Archive: {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
