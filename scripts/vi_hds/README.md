# VI-HDS API import and sequence provenance

[import_vi_hds.py](../import_vi_hds.py) automatically uses the bundled JSON file named for the selected scope.
Each file is self-contained. The importer rejects keys outside the selected scope.
For example, preview the default six plates from the repository root with

```sh
python3 scripts/import_vi_hds.py
```

## Upload and resume

Use Python 3.9+ and the current [pyFlapjack checkout](https://github.com/flapjacksynbio/pyflapjack)
with `pages`, `insert`, `rest` and `bulk_import`. From the Flapjack root,
install the client in your Python environment and select the destination.

```sh
python3 -m pip install -e ../pyflapjack
export FLAPJACK_HTTP_API=http://localhost:8000/api/
```

Configure `FLAPJACK_USERNAME` and `FLAPJACK_PASSWORD` through your environment
or secret manager, or use `FLAPJACK_ACCESS_TOKEN` and optionally
`FLAPJACK_REFRESH_TOKEN`. Use HTTPS remotely. On macOS, `--session` instead
selects the local Keychain session from `pyflapjack login` on 127.0.0.1:8000.
See the [API guide](../../docs/api/index.html.md#connect).

```sh
python3 scripts/import_vi_hds.py --scope extended \
  --cache /tmp/vi-hds --commit
```

Omit `--commit` to preview without contacting Flapjack (the CSVs download on a cache
miss). With `--commit`, the authenticated account owns a private study for
the selected scope. Scopes overlap and create separate studies. The cache
contains only checksum-verified source CSVs.

**If interrupted, repeat the same command.** The server holds the progress.
Keep the same account, scope, sequences and temperature. You may change
`--batch-size` (1–5000, default 4000) or the cache directory. The importer
matches the owned study, verifies its settings and reuses registry records.
DNA and strain names carry the study ID because the registry also exposes
objects owned by other accounts. Vector and signal labels stay unchanged.

For each assay the importer checks existing readings using well position,
signal and exact time in hours, including values and sample metadata.
Only missing readings are uploaded. A completed rerun adds zero rows.
Each request commits independently. A conflict stops the run and preserves
previously committed data. Inspect conflicts before retrying. Older direct
database imports lack the matching fingerprint and are left untouched if
the study title matches.

Run only one importer per account and scope at a time. Avoid renaming or
editing records during the import. The server does not enforce unique
study or registry names across concurrent requests.

## Sequence sources

The files preserve the complete ORIGIN strings as deposited, uppercased with
position numbers and whitespace removed. Each length matches its LOCUS line.
These are published reference records, not sequencing results for individual wells.

| First scope | Exact device key | Source record | bp |
|---|---|---|---:|
| icml | Pcat_Y81C76 | PCat.gb | 6365 |
| icml | RS100S32_Y81C76 | pR100S32.gb | 6580 |
| icml | R33S32_Y81C76 | pR33S32.gb | 6562 |
| icml | R33S175_Y81C76 | pR33S175.gb, also [KU523973.1](https://www.ncbi.nlm.nih.gov/nuccore/KU523973.1) | 6575 |
| plates | Pcat_LL76 | [KU523971.1](https://www.ncbi.nlm.nih.gov/nuccore/KU523971.1) | 6359 |
| plates | Pcat_LL81 | [KU523972.1](https://www.ncbi.nlm.nih.gov/nuccore/KU523972.1) | 6359 |
| extended | PBad_eYFP | PBADYFP.gb.ape | 5126 |
| extended | PRPR | PRPR.gb | 4620 |

## Sources and checks

- [Dalchau et al., Zenodo v1](https://doi.org/10.5281/zenodo.5461108), supplement to
  [Scalable dynamic characterization of synthetic gene circuits](https://doi.org/10.1101/635672).
  The GenBank filenames above are from DynamicCharacterizationGenbanks.zip
  (MD5 b7ea741a7c7130c027c2ac344f77c4bf). Device mappings come from
  Models/Full_Ratiometric.yaml in DynamicCharacterizationWrapper.zip
  (MD5 93e38df7bad2b2b58a316335305b53ba).
- [Grant et al. (2016)](https://doi.org/10.15252/msb.20156590) report the GenBank accessions.
  Both LL records match their deposited plasmid names. The pR33S175 sequence
  agrees between the two deposits allowing for circular origin.
- PBADYFP.gb.ape has an inconsistent LOCUS name referring to Aiia. Its filename,
  eYFP feature annotation, YAML mapping and matching measurement table support
  the YFP assignment. PRPR is called PLPL in the wrapper. Its YAML maps PLPL
  to prpr, and all 96 rows match the VI-HDS PRPR file after excluding the device
  name. These two assignments are specific to extended.json.

## Multi-plasmid devices

A string value creates one DNA record named after the device. An object value
maps plasmid names to individual sequences. Each device gets one vector linked
to all its DNA records. Within an import, the same exact plasmid name identifies
one record. A null sequence is filled if another entry supplies that plasmid.
Conflicting sequences abort the preview or import. Use `--sequences PATH` to override the bundled map.
For a legacy study originally imported without a sequence file, use
`--no-sequences` to reproduce its original one-record-per-device mapping.
[Repairing null sequences](../flapjack_import/README.md#dna-sequences)
does not change the study fingerprint or migrate a legacy vector layout.

All combinations below share the R33S175_Y81C76 record with the standalone
receiver. The additional plasmids are from the same Zenodo archive.

| First scope | Device key | Second record | bp |
|---|---|---|---:|
| plates | R33S175_Y81C76 P76LasI | P76LasI.gb | 3877 |
| plates | R33S175_Y81C76 P81LuxI | P81LuxI.gb | 3833 |
| plates | R33S175_Y81C76 P81LasI | P81LasI (unknown sequence) | — |
| extended | R33S175DR_P76LasI | P76LasI.gb | 3877 |
| extended | R33S175DR_P81LuxI | P81LuxI.gb | 3833 |
| extended | R33S175_PBadaiia | PBADAiia.gb | 5192 |

The dated files use the literal space-separated component labels. The wrapper
YAML supplies the extended aliases. P81LasI is distinct from P81LuxI and
P76LasI. Its sequence remains null. The ICML subset has no combinations.

## Unresolved devices

No exact full record was located for RS100S34_Y81C76 or R33S34_Y81C76 in the
above deposits. Likewise R33S250_Y81C76, R0011 LL123, PbadLasR R81 and
StdStdStd remain unresolved. No substitute variants were used.
