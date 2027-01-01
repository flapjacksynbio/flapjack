# Shared Flapjack imports

Run commands from the Flapjack root with Python 3.9 or later. By default the
scripts validate locally. Downloads and archives can write local files.
Only `--commit` contacts Flapjack. Use the current [pyFlapjack](https://github.com/flapjacksynbio/pyflapjack)
client and either `--session` or the [environment configuration](../../docs/api/index.html.md#connect).
## DNA sequences

All importers use the nullable `dna.sequence` field introduced by
[registry migration 0034](../../flapjack_api/registry/migrations/0034_dna_sequence.py).
The importer checks the API creation schema when available and verifies the
returned sequence. It does not run migrations. Whitespace is removed and
IUPAC bases are uppercased. Missing or blank optional sequences become null.
Preview rejects invalid DNA and sequences longer than 100,000 bases, since
the server would silently discard an oversized sequence.

A normal rerun leaves existing sequences intact. If the source provides DNA
and the matching study-scoped record is null, the importer stops by default.
Add `--fill-missing-sequences` to the original `--commit` command to patch
those null records. A conflicting non-null sequence still stops the import.
An unknown source sequence never clears a populated server field. Study
fingerprints and vector membership must still match. Run one writer at a time.

## Publication adapters

- [VI-HDS](../vi_hds/README.md) preserves physical wells, decimal hours, named
  plasmid maps and existing study fingerprints.
- [Yeast Cello](../yeast_cello/README.md) preserves the sensor, provisional IPTG
  assignments, archived histograms and separate growth assay.
- [E. coli Cello](../import_ecoli_cello.py) reads the four pinned
  [v1 UCF files](https://github.com/CIDARLAB/Cello-UCF/tree/222827d30a28730404f0601d64f63436354fee9d/files/v1/ucf/Eco).

Preview the original library or all four. For offline use add `--ucf DIR`
containing the original UCF files, or specify a single file with a single library.

```sh
python3 scripts/import_ecoli_cello.py
python3 scripts/import_ecoli_cello.py --all --output-dir ecoli-cello-data
```

To create or resume a private study for the original library with a saved session, run

```sh
../pyflapjack/.venv/bin/python scripts/import_ecoli_cello.py \
  --library Eco1C1G1T1 --output-dir ecoli-cello-data --session --commit
```

| Library | Gates | Cytometry samples | Growth samples | Total scalar measurements |
|---|---:|---:|---:|---:|
| Eco1C1G1T1 (default) | 20 | 240 | 240 | 1,200 |
| Eco1C1G1T0 | 14 | 168 | 168 | 840 |
| Eco1C2G2T2 | 18 | 216 | 270 | 1,134 |
| Eco2C1G3T1 | 14 | 168 | 168 | 840 |

Each library has a separate study, so selecting it individually and later
using `--all` reuses its study. **The profiles overlap.** All 14 T0 cytometry
profiles recur in T1. The genomic library has seven pairs of equal profiles.
The importer keeps distinct gate identities, yielding 66 records with 45 unique
numerical profiles. Use the per-gate hashes in `profiles.json` to identify reuse.
Growth hashes are independent. The Eco1C2G2T2 source header says EcoJS4ib.
The study name follows the pinned filename and the description preserves the header.

Each library folder contains the source UCF, `histograms.json`, `cytometry.csv`,
`growth.csv`, `profiles.json`, `vectors.json` and `parts.json`. Existing files
must match. Each cytometry sample stores a weighted mean, lower weighted median,
population SD and fractional CV. Input activity stays in the manifest and CSV.
The genomic library uses RPUG, the others RPU. No inducer doses are assumed.
The UCF data are processed distributions. The separate legacy REU files are
outside this adapter. Endpoint time zero and row/column coordinates are synthetic.

The vector links reference the UCF cassette parts and output promoter. The
measurement standard has its own record. An ambiguous part name links to an
unsequenced placeholder and all variants are preserved under indexed names.
The original UCF preserves component order and the complete source metadata.

## Map a simple table without Python

[import_dataset.py](../import_dataset.py) takes a JSON or YAML mapping and a
CSV, TSV or XLSX with one header row. Each data row represents a sample or a
sample and time, with one column per signal. Paths are relative to the mapping.
The following example uses the two bundled [example files](example.json).

```sh
python3 scripts/import_dataset.py scripts/flapjack_import/example.json --dry-run
```

```yaml
study:
  name: Example measurements
assay:
  name: Example plate
  temperature: 25
source:
  file: example.csv
  time_unit: min
columns:
  sample: Sample
  time: Minutes
  vector: Construct
supplements:
  Input:
    column: Dose
    unit: mM
signals:
  Reporter (AU):
    column: Reporter
    unit: AU
```

- JSON, CSV and TSV use the standard library. YAML requires PyYAML. XLSX
  requires openpyxl and a named `source.sheet`. Excel uses cached cell values.
  Optional `source.sha256` pins the file. Both file and mapping hashes are stored.
- Supply `study.doi`, `study.description`, `assay.machine`, `assay.media`,
  `assay.strain` and `assay.description` if known. Temperature in °C is required.
- Map positive integer `row` and `col` together for physical plates. Otherwise
  sample ID and optional `replicate` determine a stable virtual position in
  first-seen order. Without either identifier each row is a separate endpoint.
  Time units are h (default), min or s. No time column means endpoint time zero.
- A `sequence` column optionally supplies one DNA per vector. Use a Python
  adapter for multi-part vectors. Blank measurements are skipped, zero values
  retained. A blank dose means unassigned. Concentration units are M, mM, uM,
  µM, nM or pM. Include units in signal names for plots.
- Use the Python interface for multi-block workbooks, inference from figure
  panels, raw events or study-specific calibration.

## Python adapters

Create a [Dataset](dataset.py) with named registries, then append Assay
objects. Use `assay.add(row, col, Sample(...))` with a list of
`(signal_name, elapsed_hours, value)` triples. Supplement definitions contain
a chemical name and molar concentration. Call `plan.validate()` during preview
and `upload(api, plan, batch_size)` on commit.

[cytometry.py](cytometry.py) provides `read_fcs(path, channel)` (optional
FlowIO 1.4), `event_summary(values)` and `summarize(bins, masses)`. FCS reads
one exact PnN channel with no compensation, gating or scaling. Choose the
population in the adapter and retain the original files. Histogram weights
must be normalized and bins must be increasing discrete support values.

Run one import per study at a time. Each batch commits independently. On
interruption rerun with the same source and settings. Changing the batch
size is safe. The uploader compares remote measurements by assay, position,
signal and time and verifies metadata and numeric values before inserting
missing measurements. Conflicts stop the run. No existing records are deleted.

```sh
python3 -m unittest discover -s scripts -p 'test_import*.py'
```
