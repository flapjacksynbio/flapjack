# Yeast Cello via pyFlapjack

[Importer](../import_yeast_cello.py) for the [pinned SC1C1G1T1 v2 UCF](https://github.com/CIDARLAB/Cello-UCF/blob/222827d30a28730404f0601d64f63436354fee9d/files/v2/ucf/SC/SC1C1G1T1.UCF.json)
associated with [Chen et al. (2020)](https://doi.org/10.1038/s41564-020-0757-2).
The importer reads processed UCF tables and the two bundled IPTG CSVs.
The sensor values are estimates digitized from the manuscript. The GitHub v2 header identifies yeast, but
the v1 SC file has a conflicting organism header and matching numerical arrays.
Treat these as UCF summaries pending independent confirmation of provenance.

## Run from the Flapjack root

Preview, download and archive with Python 3.9+ using only the standard library.

```sh
python3 scripts/import_yeast_cello.py --output-dir yeast-cello-data
```

Create or resume a private study with the current pyFlapjack client and a
saved local macOS session.

```sh
../pyflapjack/.venv/bin/python scripts/import_yeast_cello.py \
  --output-dir yeast-cello-data --session --commit
```

For [environment credentials](../../docs/api/index.html.md#connect), omit
`--session` and configure `FLAPJACK_HTTP_API` and your credentials. Use
`--ucf PATH` for an offline copy of the pinned file. The importer verifies
SHA-256 before processing and reuses the original file in the output directory.

Repeat the same command after an interruption. The shared
[API helpers](../flapjack_import/README.md#dna-sequences) compare existing registry metadata and
export saved measurements before uploading missing rows. Each request commits
independently. A conflict stops the run. Do not run concurrent imports to the
same account or rename the study while importing. Batch size is adjustable
with `--batch-size` from 1 to 5000. Existing local files with different
contents are never intentionally overwritten.

## Three assays

The importer uses a new study title ending in `+ provisional IPTG`. An earlier
combined study is left untouched. Importing this version alongside it creates
a separate copy of the UCF data. Repeat this version to resume it.

| Assay | Samples | Measurements | IPTG supplements |
|---|---:|---:|---|
| Sensor, Fig. 4d | 14 | 28 | 14 inferred doses including zero |
| Gate cytometry | 144 | 576 | 12 provisional doses for each of 12 gates |
| Gate growth | 144 | 144 | None |

The [sensor CSV](IPTG-sensor-Fig4d.csv) contains estimated mean and sample
SD across three visible markers per dose in
[Fig. 4d of the MIT manuscript](https://dspace.mit.edu/server/api/core/bitstreams/436dc354-cc8c-42da-b3a2-be409128e744/content#page=29).
The sensor uses a CY639int strain record and a Plac reporter vector with
unknown DNA sequence. The measurements summarize markers, not raw events.

The [provisional mapping](IPTG-cytometry-comparison.csv) pairs the sorted
UCF cytometry input coordinates with the dose series in
[manuscript Fig. 5b](https://dspace.mit.edu/server/api/core/bitstreams/436dc354-cc8c-42da-b3a2-be409128e744/content#page=19).
The lookup uses exact UCF input RPU keys. The importer rejects unexpected
grids. It uses **0.25 mM** for the disputed third dose, consistent with that
caption and the sensor plot. [Published Extended Data Fig. 6a](https://www.nature.com/articles/s41564-020-0757-2)
lists **0.2 mM**. Verify the provisional assignments before quantitative use.

Sensor and cytometry samples share an IPTG chemical and reuse supplements
for matching concentrations. The importer converts mM to mol/L. Zero is
explicitly linked. Growth has a different calibration (Extended Data Fig. 6b)
and receives no inducer assignments, even where the input RPU coincides.
Input RPU stays in the assay descriptions and CSV files as condition metadata.
All readings use time zero as an endpoint convention.

## Archive

- `SC1C1G1T1.UCF.json` is the byte-for-byte source including DNA, models,
  structure definitions and growth tables.
- `histograms.json` contains all 144 original histograms. Look up each by gate
  and input RPU. No event counts are inferred.
- `sensor.csv`, `cytometry.csv` and `growth.csv` give the virtual coordinates,
  conditions and readings for the three assays. The two IPTG source CSVs are
  copied alongside them. An old `summaries.csv` is ignored.
- Keep the archive with the study. Only registry records, metadata and
  summary measurements go to Flapjack.

## Interpretation

The histogram bins are interpreted as discrete RPU values. Means and
population standard deviations use normalized bin masses as weights. Median
is the first bin reaching half the mass. CV is SD divided by the mean, stored
as a fraction. These are within-distribution summaries, not replicate error
bars. Growth is the UCF toxicity table output without rescaling.

The 106 part entries reduce to 87 distinct name/sequence pairs. The separate
measurement standard brings the sequence count to 88. The two conflicting
CI434_a records are retained by zero-based UCF index. A null placeholder
holds the unresolved gate references. This gives 89 DNA records. Each
Flapjack vector groups named gate components and outputs. Input placeholders
are excluded. Unassigned library parts and the standard remain standalone
DNA records. The source archive retains component order and part types.
