#!/usr/bin/env python3
"""Archive and import the yeast Cello SC1C1G1T1 v2 UCF with pyFlapjack.

    python3 scripts/import_yeast_cello.py --output-dir yeast-cello-data
    python3 scripts/import_yeast_cello.py --output-dir yeast-cello-data --session --commit

Preview downloads and verifies the UCF and writes the local archive only.
Repeat a commit to reconcile with the server. See yeast_cello/README.md.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

if __package__:
    from .flapjack_import import Assay, Dataset, api_options, client, fetch, upload, save, Sample as ReadingSample
    from .flapjack_import.ucf import REV, SIGNALS as GATE_SIGNALS, Sample, archive_tables, observations, parts_catalog, summarize
else:
    from flapjack_import import Assay, Dataset, api_options, client, fetch, upload, save, Sample as ReadingSample
    from flapjack_import.ucf import REV, SIGNALS as GATE_SIGNALS, Sample, archive_tables, observations, parts_catalog, summarize


FILE = "SC1C1G1T1.UCF.json"
URL = f"https://raw.githubusercontent.com/CIDARLAB/Cello-UCF/{REV}/files/v2/ucf/SC/{FILE}"
SHA = "de29b08ece0bcaa65fedb7776172be6072588a7eb3fb94e73646d5168765aab1"
DOI = "https://doi.org/10.1038/s41564-020-0757-2"
TITLE = "Yeast Cello | SC1C1G1T1 | UCF v2 + provisional IPTG"
SENSOR = "Plac IPTG sensor (CY639int)"
SENSOR_DATA = "IPTG-sensor-Fig4d.csv"
MAPPING = "IPTG-cytometry-comparison.csv"
SOURCE = "https://dspace.mit.edu/server/api/core/bitstreams/436dc354-cc8c-42da-b3a2-be409128e744/content"
PROVISIONAL = ("Provisional IPTG doses follow manuscript Fig. 5b, matched by order to the "
               "12 cytometry input RPUs. The third dose uses 0.25 mM as in the manuscript "
               "and digitized Fig. 4d. Published Extended Data Fig. 6a lists 0.2 mM.")
ASSAYS = {
    "sensor": ("IPTG sensor | Fig. 4d estimates",
               f"Plac sensor. Mean and sample SD estimated from three visible markers per "
               f"dose, not raw replicates. Concentrations inferred from the plot. {SOURCE}#page=29"),
    "cytometry": ("Gate cytometry | provisional IPTG",
                  f"{PROVISIONAL} {SOURCE}#page=19. SD and CV describe histogram spread."),
    "growth": ("Gate growth | UCF toxicity",
               "Separate UCF growth input axis. No IPTG assigned. Extended Data Fig. 6b "
               "describes a different calibration involving IPTG and aTc."),
}
STANDARD = "SC1C1G1T1 measurement standard"
SENSOR_MEAN = "Plac activity mean (RPU, estimated)"
SENSOR_SD = "Plac activity SD (RPU, estimated)"
SIGNALS = {
    SENSOR_MEAN: ("#0e7490", "Estimated mean of Fig. 4d sensor markers."),
    SENSOR_SD: ("#6655aa", "Estimated sample SD of Fig. 4d sensor markers."),
    **GATE_SIGNALS,
}
CAVEAT = ("Processed UCF tables, not raw events or independently verified experimental replicates. "
          "The v2 header identifies yeast. The older SC v1 file has matching arrays but a "
          "conflicting organism header. Provenance should be verified against the publication.")


def calibration():
    """Keep estimated sensor outputs distinct from the UCF input coordinates."""
    folder = Path(__file__).with_name("yeast_cello")
    sensor = {}
    with (folder / SENSOR_DATA).open(newline="") as stream:
        for col, item in enumerate(csv.DictReader(stream), 1):
            dose = float(item["IPTG_mM_inferred_from_plot"])
            values = {SENSOR_MEAN: float(item["PLac_RPU_estimated_mean"]),
                      SENSOR_SD: float(item["PLac_RPU_estimated_sample_SD"])}
            if any(not math.isfinite(v) or v < 0 for v in (dose, *values.values())):
                raise ValueError("Invalid sensor data")
            sensor[1, col] = Sample(SENSOR, None, dose, values)
    by_dose = {s.iptg_mm: s.values[SENSOR_MEAN] for s in sensor.values()}
    mapping = {}
    with (folder / MAPPING).open(newline="") as stream:
        for item in csv.DictReader(stream):
            x = float(item["UCF_cytometry_input_RPU"])
            dose = float(item["Fig5b_manuscript_IPTG_mM"])
            if not math.isfinite(x) or x in mapping or by_dose.get(dose) != float(item["Fig4d_est_RPU"]):
                raise ValueError("Inconsistent IPTG calibration")
            mapping[x] = dose
    if (len(sensor) != 14 or len(by_dose) != 14 or len(mapping) != 12
            or [mapping[x] for x in sorted(mapping)] != sorted(by_dose)[:12]):
        raise ValueError("Unexpected IPTG concentration grid")
    return sensor, mapping


def parse(data):
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("SC1C1G1T1 checksum mismatch. Check the source or cached file.")
    records = json.loads(data)
    header, = [r for r in records if r["collection"] == "header"]
    standard, = [r for r in records if r["collection"] == "measurement_std"]
    if (header["organism"] != "Saccharomyces cerevisiae BY4741"
            or standard["signal_carrier_units"] != "RPU"):
        raise ValueError("Unexpected UCF host or measurement units")
    parts = parts_catalog(records, standard, STANDARD)
    lookup = {(r["collection"], r["name"]): r for r in records if "name" in r}
    sensor, mapping = calibration()
    samples = {"sensor": sensor, "cytometry": {}, "growth": {}}
    members, histograms = {}, []
    for row, gate in enumerate((r for r in records if r["collection"] == "gates"), 1):
        name = gate["name"]
        structure = lookup["structures", gate["structure"]]
        devices = {entry["name"] for entry in structure["devices"]}
        refs = {part for dev in structure["devices"] for part in dev["components"]
                if part not in devices and not part.startswith("#")}
        refs.update(structure["outputs"])
        if not refs or refs - parts.keys() or name in members:
            raise ValueError(f"Unresolved gate structure for {name}")
        members[name] = sorted(refs)
        functions = lookup["models", gate["model"]]["functions"]
        cytometry = lookup["functions", functions["cytometry"]]
        growth = lookup["functions", functions["toxicity"]]
        histograms.append({"gate": name, "row": row, "function": cytometry})
        cyto_values, growth_values = observations(cytometry["table"], growth["table"])
        if cyto_values.keys() != mapping.keys():
            raise ValueError(f"Unrecognized cytometry input grid for {name}")
        for col, x in enumerate(sorted(cyto_values), 1):
            samples["cytometry"][row, col] = Sample(name, x, mapping[x], cyto_values[x])
        for col, x in enumerate(sorted(growth_values), 1):
            samples["growth"][row, col] = Sample(name, x, None, growth_values[x])
    return header, parts, members, samples, histograms


def archive(folder, source=None):
    data = fetch(URL, SHA, folder / FILE, source)
    header, parts, members, samples, histograms = parse(data)
    archive_tables(folder, URL, SHA, CAVEAT, samples, histograms, sensor=True)
    for filename in (SENSOR_DATA, MAPPING):
        save(folder / filename, (Path(__file__).with_name("yeast_cello") / filename).read_bytes())
    return header, parts, members, samples


def dataset(plan):
    header, parts, members, samples = plan
    result = Dataset(TITLE, "Cello", doi=DOI, signals=SIGNALS, description=(
        f"Chen et al. Genetic circuit design automation for yeast. {DOI}\n"
        f"Source: {URL}\nSHA256 {SHA}\n{CAVEAT}\n"
        "Each gate vector groups the named components and output parts of a UCF gate. "
        "These are annotations, not assembled plasmid sequences. CI434_a has two "
        "distinct source sequences preserved by UCF index. Its gate links use an "
        "unsequenced placeholder. Other library parts and the measurement standard "
        "are retained as independent DNA records. Histograms are archived separately."))
    result.sequences = {**parts, SENSOR: None}
    result.vectors = {**members, SENSOR: [SENSOR]}
    sensor_strain = "S. cerevisiae CY639int"
    result.strains = {header["organism"]: header["genome"],
                      sensor_strain: "IPTG sensor strain, Extended Data Fig. 6a. " + DOI}
    result.media["SD broth"] = header["media"]
    result.chemicals["IPTG"] = PROVISIONAL
    doses = {sample.iptg_mm for sample in samples["sensor"].values()}
    supplements = {dose: f"IPTG {dose:g} mM (provisional)" for dose in sorted(doses)}
    result.supplements = {label: ("IPTG", dose / 1000) for dose, label in supplements.items()}
    for kind, rows in samples.items():
        name, notes = ASSAYS[kind]
        conditions = {f"{r},{c}": [s.vector, s.input_rpu, s.iptg_mm] for (r, c), s in rows.items()}
        machine = "Flow cytometry" if kind == "sensor" else "Unspecified in UCF"
        assay = Assay(name=name, machine=machine,
                       temperature=float(header["temperature"]),
                       description=(
                           f"{notes} Time 0 denotes endpoints. Virtual coordinates only.\n"
                           f"UCF growth metadata: {header['growth']}\n"
                           "Virtual row,column to [vector, input RPU, provisional IPTG mM]:\n"
                           + json.dumps(conditions, separators=(",", ":"))))
        for pos, sample in rows.items():
            doses = () if sample.iptg_mm is None else (supplements[sample.iptg_mm],)
            strain = sensor_strain if kind == "sensor" else header["organism"]
            assay.add(*pos, ReadingSample([(k, 0, v) for k, v in sample.values.items()],
                                          sample.vector, "SD broth", (strain,), doses))
        result.assays.append(assay)
    result.validate()
    return result


def write(api, plan, batch_size):
    return upload(api, dataset(plan), batch_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, default=Path("yeast-cello-data"))
    parser.add_argument("--ucf", type=Path, help="local copy of the pinned GitHub file")
    args = api_options(parser)
    plan = archive(args.output_dir, args.ucf)
    study = dataset(plan)
    _, parts, members, samples = plan
    print(f"Archive: {args.output_dir.resolve()}")
    print(f"{len(members)} gates, {sum(bool(v) for v in parts.values())} sequences, "
          f"{sum(map(len, samples.values()))} samples")
    for kind, rows in samples.items():
        print(f"{kind}: {len(rows)} samples, {sum(len(s.values) for s in rows.values())} measurements")
    print(PROVISIONAL)
    print("CI434_a has conflicting source sequences. Both variants retained separately.")
    print(CAVEAT)
    if not args.commit:
        print("Preview only. No Flapjack writes.")
        return
    upload(client(args), study, args.batch_size,
           fill_missing_sequences=args.fill_missing_sequences)


if __name__ == "__main__":
    main()
