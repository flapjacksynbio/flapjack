#!/usr/bin/env python3
"""Preview or upload a mapped CSV, TSV or XLSX table. See flapjack_import/README.md."""
import argparse
from pathlib import Path

if __package__:
    from .flapjack_import import api_options, client, upload
    from .flapjack_import.tabular import load
else:
    from flapjack_import import api_options, client, upload
    from flapjack_import.tabular import load


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mapping", type=Path, help="JSON or YAML mapping file")
    args = api_options(parser)
    plan = load(args.mapping)
    for assay in plan.assays:
        print(f"{assay.name}: {len(assay.samples)} samples, "
              f"{sum(len(s.readings) for s in assay.samples.values())} measurements")
    if args.commit:
        upload(client(args), plan, args.batch_size,
               fill_missing_sequences=args.fill_missing_sequences)
    else:
        print("Preview only. No database writes.")


if __name__ == "__main__":
    main()
