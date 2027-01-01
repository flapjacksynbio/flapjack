"""Local tests for the shared plan, configuration reader and E. coli adapter."""
import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import import_ecoli_cello as eco
from flapjack_import import ensure, upload
from flapjack_import.sequences import normalize_sequence
from flapjack_import.cytometry import event_summary, read_fcs
from flapjack_import.tabular import load


class MemoryAPI:
    def __init__(self):
        self.objects = {}
        self.rows = {}

    def pages(self, model, **filters):
        return (r for r in self.objects.get(model, []) if all(r[k] == v for k, v in filters.items()))

    def insert(self, model, **fields):
        items = self.objects.setdefault(model, [])
        item = dict(id=len(items) + 1, is_owner=True, **fields)
        items.append(item)
        return item

    def rest(self, method, path, *, assay=None, after=None, limit=None):
        if (method, path) == ("OPTIONS", "dna"):
            return {"actions": {"POST": {"sequence": {}}}}
        assert (method, path) == ("GET", "bulk_export")
        return {"results": self.rows.get(assay, []), "next_after": None}

    def bulk_import(self, assay, batch, *, batch_size):
        assert len(batch) <= batch_size
        for r in batch:
            self.rows.setdefault(assay, []).append(dict(r, assay_id=assay, sample_id=(r["row"], r["col"])))
        return {"measurements_created": len(batch)}


class TestFramework(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.config = self.folder / "mapping.json"
        self.data = self.folder / "table.csv"
        self.data.write_text("sample,vector,dose,time,Y\na,X,0,0,1\na,X,0,30,2\nb,X,,0,0\n")
        self.mapping = dict(study=dict(name="Example"), assay=dict(name="Test", temperature=23),
                            source=dict(file=self.data.name, time_unit="min"),
                            columns=dict(sample="sample", vector="vector", time="time"),
                            supplements={"Input": dict(column="dose", unit="mM")},
                            signals={"Output": dict(column="Y")})
        self.config.write_text(json.dumps(self.mapping))

    def test_mapped_rows_and_resume(self):
        plan = load(self.config)
        a, b = plan.assays[0].samples.values()
        self.assertEqual(a.readings[-1], ("Output", .5, 2))
        self.assertEqual(b.readings, [("Output", 0, 0)])
        self.assertTrue(a.supplements)
        self.assertFalse(b.supplements)
        api = MemoryAPI()
        self.assertEqual(upload(api, plan, 1), 3)
        self.assertEqual(upload(api, plan, 2), 0)
        self.assertEqual(len(api.rows[1]), 3)
        self.assertEqual(len(api.objects["vector"]), 1)

    def test_invalid_input(self):
        source = self.data.read_text()
        for bad in ("a,X,0,0,2", "a,X,1,30,2", "a,X,0,30,nan"):
            self.data.write_text(source.replace("a,X,0,30,2", bad))
            with self.assertRaises(ValueError):
                load(self.config)

    def test_reject_before_post(self):
        api = MemoryAPI()
        plan = load(self.config)
        plan.assays[0].samples[1, 1].vector = "no such vector"
        with self.assertRaises(ValueError):
            upload(api, plan)
        self.assertFalse(api.objects)

    def test_no_sequence_support(self):
        api = MemoryAPI()
        plan = load(self.config)
        plan.sequences["X"] = "AC"
        with patch.object(api, "rest", return_value={"actions": {"POST": {"name": {}}}}):
            with self.assertRaisesRegex(ValueError, "dna.sequence"):
                upload(api, plan)
        self.assertFalse(api.objects)

    def test_dna_sequence_contract(self):
        self.assertEqual(normalize_sequence(" acgt ry\nswkmbdhvn "), "ACGTRYSWKMBDHVN")
        for value in (None, "", " \t"):
            self.assertIsNone(normalize_sequence(value))
        self.assertEqual(len(normalize_sequence("a " * 100000)), 100000)
        for bad in ("A" * 100001, "ACGU", "A-C", "Aſ", 0):
            with self.subTest(length=len(str(bad))), self.assertRaises(ValueError):
                normalize_sequence(bad)

    def test_sparse_table_sequences(self):
        self.mapping["columns"]["sequence"] = "DNA"
        self.config.write_text(json.dumps(self.mapping))
        self.data.write_text("sample,vector,dose,time,Y,DNA\na,X,0,0,1, \na,X,0,30,2,ac gt\nb,X,,0,0,\n")
        self.assertEqual(load(self.config).sequences, {"X": "ACGT"})
        self.data.write_text(self.data.read_text().replace("b,X,,0,0,", "b,X,,0,0,TT"))
        with self.assertRaisesRegex(ValueError, "Inconsistent sequence"):
            load(self.config)

    def test_fill_only_missing_sequences(self):
        api = MemoryAPI()
        item = api.insert("dna", name="part", sequence=None)
        with patch.object(api, "rest", return_value={"sequence": "AC"}) as patch_dna:
            with self.assertRaisesRegex(ValueError, "different sequence"):
                ensure(api, "dna", name="part", sequence="AC")
            patch_dna.assert_not_called()
            self.assertEqual(ensure(api, "dna", name="part", sequence="AC",
                                    fill_missing_sequences=True), item["id"])
            patch_dna.assert_called_once_with("PATCH", "dna/1", sequence="AC")
            item["sequence"] = "TT"
            self.assertEqual(ensure(api, "dna", name="part", sequence=None), item["id"])
            with self.assertRaisesRegex(ValueError, "different sequence"):
                ensure(api, "dna", name="part", sequence="AC", fill_missing_sequences=True)
            self.assertEqual(patch_dna.call_count, 1)

    def test_events(self):
        self.assertEqual(event_summary([1, 3]), dict(mean=2, median=2, sd=1, count=2, cv=.5))
        self.assertNotIn("cv", event_summary([0]))
        with self.assertRaises(ValueError):
            event_summary([float("nan")])

    @unittest.skipUnless(find_spec("flowio"), "optional flowio")
    def test_fcs(self):
        from flowio import create_fcs
        file = self.folder / "events.fcs"
        with file.open("wb") as f:
            create_fcs(f, [1, 2, 3, 4], ["A", "B"])
        self.assertEqual(list(read_fcs(file, "B")), [2, 4])
        with self.assertRaises(ValueError):
            read_fcs(file, "C")

    @unittest.skipUnless(find_spec("openpyxl") and find_spec("yaml"), "optional Excel and YAML")
    def test_excel_mapping(self):
        import openpyxl
        import yaml
        book = openpyxl.Workbook()
        book.active.append(["sample", "vector", "dose", "time", "Y"])
        book.active.append(["a", "X", .25, 60, 0])
        book.save(self.folder / "table.xlsx")
        self.mapping["source"].update(file="table.xlsx", sheet=book.active.title)
        mapping = self.config.with_suffix(".yaml")
        mapping.write_text(yaml.safe_dump(self.mapping))
        plan = load(mapping)
        self.assertEqual(plan.supplements["Input 0.25 mM"], ("Input", .00025))
        self.assertEqual(plan.assays[0].samples[1, 1].readings, [("Output", 1, 0)])

    def test_ecoli_ucf(self):
        key = "test"
        hist = [dict(input=i, output_bins=[1, 3], output_counts=[.25, .75]) for i in range(12)]
        records = [
            dict(collection="header", organism="Escherichia coli test", genome="test", media="M9", temperature=37),
            dict(collection="measurement_std", signal_carrier_units="RPUG",
                 plasmid_sequence=["ORIGIN", " 1 acgt", "//"]),
            dict(collection="parts", name="part", dnasequence="AC"),
            dict(collection="parts", name="out", dnasequence="GT"),
            dict(collection="gates", gate_name="gate"),
            dict(collection="gate_parts", gate_name="gate", promoter="out",
                 expression_cassettes=[dict(cassette_parts=["part"])]),
            dict(collection="gate_cytometry", gate_name="gate", cytometry_data=hist),
            dict(collection="gate_toxicity", gate_name="gate", input=[.5, 2], growth=[0, .9]),
        ]
        source = self.folder / "source.json"
        source.write_text(json.dumps(records))
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        folder = self.folder / "archive"
        with patch.dict(eco.LIBRARIES, {key: (digest, "test", 1, 2, "RPUG")}):
            plan, profiles = eco.archive(folder, key, source)
            self.assertEqual((plan, profiles), eco.archive(folder, key))
            self.assertEqual(plan.vectors["gate"], ["out", "part"])
            self.assertEqual(plan.sequences["test measurement standard"], "ACGT")
            self.assertFalse(plan.supplements)
            self.assertEqual(len(plan.signals), 5)
            self.assertIn("Median fluorescence (RPUG)", plan.signals)
            self.assertEqual(len(plan.assays[1].samples), 2)
            self.assertEqual(json.loads((folder / "histograms.json").read_bytes())
                             ["histograms"][0]["function"], records[-2])
            api = MemoryAPI()
            self.assertEqual(upload(api, plan), 50)
            self.assertEqual(upload(api, plan), 0)
            self.assertEqual(len(api.rows[1]), 48)
            self.assertEqual(len(api.rows[2]), 2)
            records.append(records[-1])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                eco.parse(records, key)
            source.write_bytes(b"[]")
            with self.assertRaisesRegex(ValueError, "Checksum"):
                eco.archive(folder, key, source)


if __name__ == "__main__":
    unittest.main()
