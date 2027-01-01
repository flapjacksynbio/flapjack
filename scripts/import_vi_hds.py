#!/usr/bin/env python3
"""Import Microsoft VI-HDS measurements as a private Flapjack study.

Preview without credentials, or use pyFlapjack (Python 3.9+) for writes:
    python3 scripts/import_vi_hds.py --cache /tmp/vi-hds
    python3 scripts/import_vi_hds.py --sequences scripts/vi_hds/plates.json --commit

Configure FLAPJACK_HTTP_API and pyFlapjack credentials, or use --session.
Rerun the same command after an interruption. Run only one importer per study.

Default: all wells of the six ICML source plates. --scope icml selects the
312 published device series. --scope extended adds five other experiments.
By default use the bundled map for the selected scope. --sequences JSON
maps exact CSV device labels to DNA strings
or objects mapping each plasmid name to its sequence (null if unavailable).
See scripts/vi_hds/README.md for authentication and recovery.
"""
import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys

if __package__:
    from .flapjack_import import Assay, Dataset, api_options, client, fetch, upload, Sample, ensure, sync_rows
    from .flapjack_import.sequences import dna_plan, unique_keys
else:
    from flapjack_import import Assay, Dataset, api_options, client, fetch, upload, Sample, ensure, sync_rows
    from flapjack_import.sequences import dna_plan, unique_keys


REV = "007b40a13342ca5410126ea122585a12fba60137"
ROOT = f"https://raw.githubusercontent.com/microsoft/vi-hds/{REV}/data/"
PAPER = "https://proceedings.mlr.press/v97/meeds19a.html"
METHODS = "https://doi.org/10.1101/635672"
PLATES = {
    "proc140916.csv": "f0b5304db0fbcaddd32d54257964b5b3136687c272028a677a057e7db5d6d3b0",
    "proc140930.csv": "f38530f862f3b82f86a867b0185ba9881695e17b4fca352e66af614dffb9b698",
    "proc141006.csv": "d8a7694b9d3b6535fb9c3a5d510f1b9e57eb40cc700f801fa04e7b9572a87d78",
    "proc141021.csv": "ea89cfee94d7f3e9b0fb2571c912a28ea2375c697dfe3b0eab67af75100b80e5",
    "proc141023.csv": "a5bf53b54bc0d894fd94f4a251a558a7c0d5398f020508d9551dafffc0ad81a5",
    "proc141028.csv": "2888ca87df776851d0a98e92a56d78be621c88681e24d826017bab10491d13aa",
}
EXTRA = {
    "proc_EC10G_EtOH.csv": "5b81c8aae6bc2dfca463d1255e283612b815560803cd3963e57b930d27471de2",
    "proc_PBadYFP.csv": "5734f35ff26060c01a1776a83fa0db94cec57eb0b59d4125a3f944505337b72b",
    "proc_PRPR_Chlor.csv": "14f591bfe4b958ee16154b65f7017219c45f93d85788848a50baceff20910bf4",
    "proc_Relays_RemovedOutlier.csv": "b5cae493099eb7e09bbd4f519f2c3747aca7ec2e0531850a80ed247ba2d86200",
    "proc_degrader_RemovedDuplicates.csv": "d13eef7f68c0a6a26b8f6af20ef7961cde10fc0676debc54c87ae9610e2088eb",
}
# specs/dr_constant_icml.yaml, exact match to avoid including relay devices.
DEVICES = {
    "Pcat_Y81C76": "Pcat-Pcat", "RS100S32_Y81C76": "R100-S32",
    "RS100S34_Y81C76": "R100-S34", "R33S32_Y81C76": "R33-S32",
    "R33S34_Y81C76": "R33-S34", "R33S175_Y81C76": "R33-S175",
}
CHANNELS = {
    "OD": ("Optical density, wavelength unspecified in CSV", "#444444"),
    "OD700": ("Optical density at 700 nm", "#795548"),
    "ECFP": ("Cyan fluorescence, instrument units", "#00acc1"),
    "EYFP": ("Yellow fluorescence, instrument units", "#e6b800"),
    "mRFP1": ("Red fluorescence, instrument units", "#d32f2f"),
}
HSL = {"C6": "3-oxo-C6-HSL", "C12": "3-oxo-C12-HSL"}


def download(name, digest, cache):
    return fetch(ROOT + name, digest, cache / name if cache else None).decode("utf-8-sig")


def parse(data, scope):
    reader = csv.reader(io.StringIO(data), skipinitialspace=True)
    headers, times = next(reader), next(reader)
    if len(headers) != len(times) or len(headers) <= 5:
        raise ValueError("Mismatched plate headers and times")
    columns = []
    seen = set()
    for label, hour in zip(headers[5:], times[5:]):
        channel = re.sub(r"^Raw Data \(([^)]+)\).*", r"\1", label.strip())
        t = float(hour)
        if channel not in CHANNELS or not math.isfinite(t) or t < 0:
            raise ValueError((channel, hour))
        # Even the corrected degrader export retains two distinct OD700
        # readings at one timestamp. Keep the second under its own signal.
        if (channel, t) in seen:
            channel += " (repeat)"
        if (channel, t) in seen:
            raise ValueError(f"Unexpected duplicate {channel} at {t}")
        seen.add((channel, t))
        columns.append((channel, t))

    wells = {}
    for device, colony, col, row, treatment, *values in reader:
        if scope == "icml" and device not in DEVICES:
            continue
        well = (ord(row) - 64, int(col))
        values = list(map(float, values))
        if (well in wells or not 1 <= well[0] <= 8 or not 1 <= well[1] <= 12
                or len(values) != len(columns) or not all(map(math.isfinite, values))):
            raise ValueError(f"Invalid well {row}{col}")
        wells[well] = (device, colony, treatment, values)
    return columns, wells


def load(args):
    files = dict(PLATES)
    if args.scope == "extended":
        files.update(EXTRA)
    plates = {}
    for name, digest in files.items():
        columns, wells = parse(download(name, digest, args.cache), args.scope)
        plates[name] = (columns, wells)
        print(f"{name}: {len(wells)} wells, {len(columns)*len(wells)} measurements")
    labels = sorted({d for _, wells in plates.values() for d, *_ in wells.values()
                     if d and d != "EC10G"})
    print("Device labels:", ", ".join(labels))
    entries = (json.loads(args.sequences.read_text(), object_pairs_hook=unique_keys)
               if args.sequences else {})
    members, sequences = dna_plan(labels, entries)
    total = sum(len(c)*len(w) for c, w in plates.values())
    print(f"{sum(len(w) for _, w in plates.values())} wells, {total} measurements, "
          f"{sum(bool(seq) for seq in sequences.values())}/{len(sequences)} DNA records with sequences, "
          f"{sum(len(parts) > 1 for parts in members.values())} multi-plasmid devices")
    return plates, members, sequences


def sync_assay(api, assay, columns, wells, signals, metadata, batch_size):
    # Bound memory to one plate. Use raw JSON via the client to preserve null
    # foreign keys and exact floating-point timestamps across export pages.
    pending = {(row, col, signals[ch], time): value
               for (row, col), (_, _, _, values) in wells.items()
               for (ch, time), value in zip(columns, values)}
    return sync_rows(api, assay, pending, metadata, batch_size)


def dataset(args, plates, members, sequences):
    title = f"VI-HDS | Meeds et al. (2019) | {args.scope}"
    identity = json.dumps([REV, args.temperature, members, sequences], sort_keys=True)
    fingerprint = hashlib.sha256(identity.encode()).hexdigest()
    plan = Dataset(title, "VI-HDS", sequences=sequences, vectors=members, description=(
        f"Meeds et al., ICML 2019. {PAPER}\n"
        f"https://github.com/microsoft/vi-hds/tree/{REV}\n"
        f"Scope: {args.scope}. Only the six named receiver devices in "
        "specs/dr_constant_icml.yaml constitute the 312-series analysis. "
        f"Device aliases: {json.dumps(DEVICES)}\n"
        "Published CSV values without further normalization. Decimal hours. "
        "Source Content labels identify vectors. Shared plasmid names link "
        "to the same DNA record within this study. DNA records with sequence: "
        + json.dumps(sorted(k for k, seq in sequences.items() if seq)) +
        ". Other sequences unknown. C6 and C12 interpreted as nM following "
        "Szep (2022), supplementary methods pp. 172–177. Other treatments "
        "retained verbatim by well where units are uncertain. "
        "Extended scope uses the revised degrader file in place of "
        "proc_PBadAiia_Ara_C6C12.csv. Repeated timestamps use a separate signal."
        f"\nVI-HDS import SHA256 {fingerprint}"))
    for channel in sorted({ch for columns, _ in plates.values() for ch, _ in columns}):
        desc, color = CHANNELS[channel.split()[0]]
        plan.signals[channel] = color, desc
    medium = "VI-HDS supplemented M9"
    plan.media[medium] = f"Receiver study methods, {METHODS}"
    for name, (columns, wells) in plates.items():
        manifest = {f"{chr(64+r)}{c}": [d, colony, treatment]
                    for (r, c), (d, colony, treatment, _) in wells.items()}
        source = PLATES if name in PLATES else EXTRA
        provenance = (f"Receiver plate metadata inferred from {METHODS}."
                      if name in PLATES else "Additional VI-HDS dataset. Instrument unspecified.")
        assay = Assay(name=Path(name).stem,
                       temperature=args.temperature,
                       machine="BMG FLUOstar Omega" if name in PLATES else "Unspecified",
                       description=f"{ROOT}{name}\nSHA256 {source[name]}\n{provenance} "
                                   f"Temperature {args.temperature} °C supplied at import "
                                   "(default assumption 37 °C, absent from CSV). "
                                   "Source well map [Content, Colony, treatment]:\n" +
                                   json.dumps(manifest, separators=(",", ":")))
        for pos, (device, _, treatment, values) in wells.items():
            strains = ()
            if device in DEVICES or device == "EC10G":
                strain = "EC10G" if device == "EC10G" else "E. coli (receiver)"
                plan.strains[strain] = ("CSV EC10G label" if device == "EC10G" else
                                        f"Receiver host, exact strain unspecified. {METHODS}")
                strains = (strain,)
            supplements = []
            for term in treatment.split(";"):
                code, _, amount = term.strip().partition("=")
                if code in HSL:
                    dose = float(amount)
                    label = f"{code} {dose} nM"
                    plan.chemicals[code] = HSL[code]
                    plan.supplements[label] = code, dose * 1e-9
                    supplements.append(label)
            readings = [(ch, hour, value) for (ch, hour), value in zip(columns, values)]
            assay.add(*pos, Sample(readings, device if device in members else None,
                                   medium if name in PLATES else None, strains, tuple(supplements)))
        plan.assays.append(assay)
    plan.validate()
    return plan


def write(api, args, plates, members, sequences):
    return upload(api, dataset(args, plates, members, sequences), args.batch_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scope", choices=["plates", "icml", "extended"], default="plates")
    parser.add_argument("--cache", type=Path, help="reuse verified CSV downloads")
    maps = parser.add_mutually_exclusive_group()
    maps.add_argument("--sequences", type=Path, help="override the bundled map for this scope")
    maps.add_argument("--no-sequences", action="store_true",
                      help="legacy import with one unsequenced DNA per device")
    parser.add_argument("--temperature", type=float, default=37.0, help="assumed °C for all plates (37)")
    args = api_options(parser, 4000)
    if args.sequences is None and not args.no_sequences:
        args.sequences = Path(__file__).with_name("vi_hds") / (args.scope + ".json")
    if not math.isfinite(args.temperature):
        parser.error("temperature must be finite")
    plan = dataset(args, *load(args))
    if args.commit:
        try:
            upload(client(args), plan, args.batch_size,
                   fill_missing_sequences=args.fill_missing_sequences)
        except (Exception, KeyboardInterrupt):
            print("Import stopped. Check the error and repeat the same command to resume.",
                  file=sys.stderr)
            raise
    else:
        print("Preview only. No database writes.")


if __name__ == "__main__":
    main()
