"""Import the Mutalik 2013 promoter x BCD GFP and RFP panels."""
import argparse
import csv
from pathlib import Path

if __package__:
    from .flapjack_import import Assay, Dataset, Sample, api_options, client, upload
else:
    from flapjack_import import Assay, Dataset, Sample, api_options, client, upload

DATA = Path(__file__).resolve().parents[1] / "biofab-data"


def load():
    plan = Dataset("BIOFAB • Mutalik 2013 • Promoter × BCD", "BIOFAB",
                   "Supplementary Figures 24 and 25, nmeth.2404. Published mean fluorescence in AU. "
                   "Virtual positions follow table rows and columns. Time zero denotes an endpoint. "
                   "Plasmids link promoter, BCD and reporter. Only promoter sequences are provided.",
                   "https://doi.org/10.1038/nmeth.2404")
    with (DATA / "promoters.csv").open() as f:
        promoters = {r["promoter"]: r for r in csv.DictReader(f)}
    with (DATA / "constructs.csv").open() as f:
        constructs = {(r["reporter"],r["bcd"],r["promoter"]):r for r in csv.DictReader(f)}
    plan.strains["BW25113"] = "Escherichia coli BW25113"
    for reporter, fig in [("GFP",24), ("RFP",25)]:
        assay = Assay(f"BIOFAB {reporter} • Supplementary Fig. {fig}",37,"Flow cytometry",
                      f"Promoter × BCD library in BW25113. Source table order. Mean {reporter} fluorescence.")
        signal = f"{reporter} mean fluorescence (AU)"
        plan.signals[signal] = ("#299c70" if reporter=="GFP" else "#d64e55", assay.description)
        with (DATA / f"{reporter}.csv").open() as f:
            reader = csv.reader(f)
            label, *cols = next(reader)
            if label != reporter or len(cols)!=14 or set(cols)!=set(promoters):
                raise ValueError("Invalid promoter headers")
            for row, (bcd,*values) in enumerate(reader,1):
                if len(values)!=14:
                    raise ValueError("Incomplete table")
                for col,(p,value) in enumerate(zip(cols,values),1):
                    r = constructs.pop((reporter,bcd,p))
                    if r["promoter_id"] != promoters[p]["id"]:
                        raise ValueError(p)
                    refs = [f"{p} {r['promoter_id']}",f"{bcd} {r['bcd_id']}",f"{reporter} {r['reporter_id']}"]
                    plan.sequences[refs[0]] = promoters[p]["sequence"]
                    plan.sequences[refs[1]] = plan.sequences[refs[2]] = None
                    vector = r["plasmid"]
                    plan.vectors[vector] = refs
                    assay.add(row,col,Sample([(signal,0,float(value))],vector=vector,strains=("BW25113",)))
        plan.assays.append(assay)
    if constructs or len(plan.vectors)!=616 or len(plan.sequences)!=38:
        raise ValueError("Inconsistent BIOFAB panel")
    plan.validate()
    return plan


if __name__ == "__main__":
    args = api_options(argparse.ArgumentParser(description=__doc__))
    plan = load()
    print(len(plan.vectors), "plasmids", [len(a.samples) for a in plan.assays])
    if args.commit:
        upload(client(args), plan, args.batch_size, fill_missing_sequences=args.fill_missing_sequences)
