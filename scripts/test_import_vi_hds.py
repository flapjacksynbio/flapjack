"""Run with python3 -m unittest discover -s scripts -p 'test_import_vi_hds.py'."""
import json
import unittest
from unittest.mock import Mock
from pathlib import Path
from tempfile import TemporaryDirectory

import import_vi_hds as vi


class ViHdsTest(unittest.TestCase):
    def test_icml_selection_preserves_physical_wells_and_decimal_hours(self):
        data = """Content,Colony,Well Col,Well Row,Content,Raw Data (EYFP) 1 - 0 h,Raw Data (OD) 1 - 0 h
,,,,,0,0.01234
R33S175_Y81C76 P76LasI,,1,A,C6=0,16,0.2
R33S175_Y81C76,,12,H,C12=0,14,0.1
"""
        columns, wells = vi.parse(data, "icml")
        self.assertEqual(columns, [("EYFP", 0), ("OD", 0.01234)])
        self.assertEqual(wells, {(8, 12): ("R33S175_Y81C76", "", "C12=0", [14, 0.1])})
        self.assertEqual(len(vi.parse(data, "plates")[1]), 2)

    def test_repeat_is_not_averaged_or_retimed(self):
        data = """Content,Colony,Well Col,Well Row,Content,OD700,OD700
,,,,,17.54,17.54
device,,1,A,Ara=25; C6=0,0.1,0.2
"""
        columns, wells = vi.parse(data, "extended")
        self.assertEqual(columns, [("OD700", 17.54), ("OD700 (repeat)", 17.54)])
        self.assertEqual(wells[1, 1][2:], ("Ara=25; C6=0", [0.1, 0.2]))
        with self.assertRaises(ValueError):
            vi.parse(data.replace("0.2", "nan"), "extended")

    def test_shared_dna_and_unknown_sequences(self):
        labels = ["pair", "single", "unknown"]
        members, sequences = vi.dna_plan(labels, {
            "pair": {"single": None, "other": "t t"},
            "single": "ac",
        })
        self.assertEqual(members, {"pair": ["single", "other"],
                                   "single": ["single"], "unknown": ["unknown"]})
        self.assertEqual(sequences, {"single": "AC", "other": "TT", "unknown": None})

    def test_bad_plasmid_maps_are_rejected(self):
        for parts in [{}, {"": "AC"}, {"bad": "X"}, {"single": "TT"}, {"p": 0}]:
            with self.subTest(parts=parts), self.assertRaises(ValueError):
                vi.dna_plan(["single", "pair"], {"single": "AC", "pair": parts})
        with self.assertRaises(ValueError):
            json.loads('{"pair":{"p":"AC","p":"TT"}}', object_pairs_hook=vi.unique_keys)

    def test_bundled_maps(self):
        for scope, count in [("icml", 0), ("plates", 3), ("extended", 6)]:
            path = Path(__file__).parent / "vi_hds" / (scope + ".json")
            data = json.loads(path.read_text(), object_pairs_hook=vi.unique_keys)
            members, sequences = vi.dna_plan(list(data), data)
            pairs = [names for names in members.values() if len(names) > 1]
            self.assertEqual(len(pairs), count)
            for names in pairs:
                self.assertEqual(len(names), 2)
                self.assertIn("R33S175_Y81C76", names)
            if count:
                self.assertIsNone(sequences["P81LasI"])
                self.assertEqual(len(sequences["P81LuxI"]), 3833)
                self.assertEqual(len(sequences["P76LasI"]), 3877)
            if scope == "extended":
                self.assertEqual(len(sequences["PBADAiia"]), 5192)

    def test_invalid_cache_is_rejected(self):
        with TemporaryDirectory() as directory:
            name = next(iter(vi.PLATES))
            (Path(directory) / name).write_text("incomplete")
            with self.assertRaisesRegex(ValueError, "Checksum"):
                vi.download(name, vi.PLATES[name], Path(directory))


class ResumeTest(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.stored = []
        self.api.rest.side_effect = self.export
        self.api.bulk_import.side_effect = self.upload
        self.meta = dict(vector_id=None, media_id=8, strain_ids=[], supplement_ids=[4])

    def export(self, method, path, *, assay, after, limit):
        self.assertEqual((method, path, assay), ("GET", "bulk_export", 7))
        # One reading per page exercises cursor handling.
        return {"results": self.stored[after:after + 1],
                "next_after": after + 1 if after + 1 < len(self.stored) else None}

    def upload(self, assay, batch, *, batch_size):
        self.assertLessEqual(len(batch), batch_size)
        self.stored.extend(dict(item, assay_id=assay, sample_id=3) for item in batch)
        if len(self.stored) == 2:
            raise TimeoutError("Reply lost after commit")
        return {"measurements_created": len(batch)}

    def sync(self, batch_size=2):
        return vi.sync_assay(self.api, 7, [("OD", t) for t in (0, 0.25, 1)],
                             {(1, 2): ("", "", "", [7, 8, 9])}, {"OD": 6},
                             {(1, 2): self.meta}, batch_size)

    def test_lost_response_then_changed_batch_size_and_complete_rerun(self):
        with self.assertRaises(TimeoutError):
            self.sync()
        self.assertEqual(self.sync(batch_size=1), 1)
        self.assertEqual(self.sync(), 0)
        self.assertEqual([r["value"] for r in self.stored], [7, 8, 9])
        self.assertEqual(self.api.bulk_import.call_count, 2)

    def test_conflicts_stop_before_writing(self):
        with self.assertRaises(TimeoutError):
            self.sync()
        for key, value in [("value", 99), ("media_id", 1), ("sample_id", 99), ("time", 0)]:
            with self.subTest(key=key):
                original = self.stored[1][key]
                self.stored[1][key] = value
                with self.assertRaises(ValueError):
                    self.sync()
                self.stored[1][key] = original
        self.api.bulk_import.assert_called_once()

    def test_registry_reuse_and_conflicts(self):
        record = dict(name="pair", dnas=[4, 8], id=9)
        self.api.pages.return_value = [record]
        self.assertEqual(vi.ensure(self.api, "vector", name="pair", dnas=[8, 4]), 9)
        with self.assertRaisesRegex(ValueError, "different dnas"):
            vi.ensure(self.api, "vector", name="pair", dnas=[4])
        self.api.pages.return_value = [record, record]
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            vi.ensure(self.api, "vector", name="pair", dnas=[4, 8])
        self.api.insert.assert_not_called()

    def test_different_study_fingerprint_is_rejected(self):
        self.api.pages.return_value = [dict(name="test", is_owner=True, description="old")]
        with self.assertRaisesRegex(ValueError, "different description"):
            vi.ensure(self.api, "study", name="test", description="new")
        self.api.insert.assert_not_called()


if __name__ == "__main__":
    unittest.main()
