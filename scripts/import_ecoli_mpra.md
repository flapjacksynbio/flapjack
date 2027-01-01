# Kosuri Lab E. coli promoter MPRA import

[Importer](import_ecoli_mpra.py) for the [combined expression table](https://github.com/KosuriLab/ecoli_promoter_mpra/blob/484abdb6ba2d398501009ee6eb25ca7f190d3b4c/processed_data/combined/tss_scramble_peak_expression_model_format.txt).
This is separate from the smaller `ecoli_minimal_promoter` dataset in `mpra-data`.

From the Flapjack root, run a local preview with Python 3.9 or later.

```sh
python3 scripts/import_ecoli_mpra.py --dry-run
```

The preview downloads the pinned table once, validates SHA-256 and archives it in
`ecoli-mpra-data/`. Set `--cache DIRECTORY` to change that directory or
`--source FILE` to provide the original unmodified file offline. Keep the archive
with exports to recover per-row source identifiers and original coordinates.

For a private upload, use a pyFlapjack environment and a server supporting
`sequence` in `bulk_import`. Flapjack requires a numeric assay temperature.
The combined table does not specify one. Set `MPRA_TEMP_C` to the verified
temperature in Celsius before running the following command. Confirm a single
temperature applies to the combined table before treating it as one assay.

```sh
../pyflapjack/.venv/bin/python scripts/import_ecoli_mpra.py --session --commit --temperature "${MPRA_TEMP_C:?Set MPRA_TEMP_C first}"
```

Omit `--session` for pyFlapjack environment credentials. Use the same account,
temperature and source on resume. The default batch size is 1,000 rows. Batches
commit independently. If interrupted, rerun the same command. The importer
checks existing endpoint values, labels and vector assignments against bulk
exports before adding missing rows. Bulk export does not expose DNA bases,
so those cannot be independently verified by this reconciliation.

## Mapping

- One private study, one combined assay and 119,797 endpoint samples. Time zero is a placeholder.
- Virtual row equals the original one-based line number, with no header. Virtual column encodes the published class, 1 for inactive and 2 for active. No class is inferred from expression.
- Source field 2 becomes a single numeric signal on its original scale. Negative and zero values are retained.
- Exact DNA matches share one vector and DNA record within this import (116,018 total each). Vector names contain the first source identifier and a sequence hash prefix. These represent measured sequence fragments, not complete plasmids.
- The archive retains both source coordinate fields, including NA, and every original name. Repeated rows have distinct samples. Their statistical independence is unknown.

Run `python3 scripts/test_import_ecoli_mpra.py` for offline tests.
