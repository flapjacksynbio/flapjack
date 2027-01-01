"""Rebuild CSV metadata from the publisher's Supplementary Data 1 and 2."""
import csv
import hashlib
from pathlib import Path
import sys
import xlrd

OUT = Path(__file__).resolve().parent


def sheet(number, digest):
    path = Path(sys.argv[1]) / f"41592_2013_BFnmeth2404_MOESM{number}_ESM.xls"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    return xlrd.open_workbook(path).sheet_by_index(0)


s = sheet(322,"0111c39af9d1240b173b0f6432add2fec0479ba98649a67ff85366c1a875586b")
primers = sheet(323,"075cf82d0c91b03ce76cf6c9e5db0a82ceae44b583330c12740bbb1a03aba40c")
parts = {}
with (OUT/"constructs.csv").open("w",newline="") as f:
    w = csv.writer(f)
    w.writerow("promoter promoter_id bcd bcd_id reporter reporter_id plasmid strain_id host backbone origin marker".split())
    for i in range(1,s.nrows):
        r = s.row_values(i)
        if r[13] != "Promoter-BCD-GOI combinatorial library" or r[11]!="BW25113":
            continue
        p = r[3].strip()
        assert parts.setdefault(p,r[2]) == r[2]
        w.writerow([p,r[2],r[5],r[4],r[7],r[6],f"pFAB{int(r[8])}",f"sFAB{int(r[12])}",r[11],r[1],r[10],r[9]])
with (OUT/"promoters.csv").open("w",newline="") as f:
    w = csv.writer(f)
    w.writerow(["promoter","id","sequence","minus35_offset"])
    for i in range(147,161):
        p = primers.cell_value(i,3)
        assert p == primers.cell_value(i+14,3)
        left = primers.cell_value(i,4)
        right = primers.cell_value(i+14,4).translate(str.maketrans("ACGT","TGCA"))[::-1]
        assert left[4:] == right[:-4]
        w.writerow([p,parts[p],right,{ "P1":10,"P2":10,"P3":11,"P7":11 }.get(p,0)])
