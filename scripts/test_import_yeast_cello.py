"""Run with python3 -m unittest discover -s scripts -p 'test_import*.py'."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import hashlib

import import_yeast_cello as yc


class TestCello(unittest.TestCase):
    def test_summary(self):
        values = yc.summarize([1, 2, 5], [.25, .25, .5])
        self.assertEqual(values["Mean fluorescence (RPU)"], 3.25)
        self.assertEqual(values["Median fluorescence (RPU)"], 2)
        self.assertAlmostEqual(values["Fluorescence SD (RPU)"], 3.1875 ** .5)
        self.assertAlmostEqual(values["Fluorescence CV"], 3.1875 ** .5 / 3.25)

    def test_reject_bad_histograms(self):
        for bins, weights in [([1], []), ([1, 1], [.5, .5]), ([1], [.9]),
                              ([1, 2], [-.1, 1.1]), ([float("nan")], [1])]:
            with self.subTest(bins=bins), self.assertRaises(ValueError):
                yc.summarize(bins, weights)

    def test_independent_grids(self):
        hist = [dict(x=x, bin=[1, 2], output=[.2, .8]) for x in [1, 2]]
        growth = dict(x=[2, 3], output=[0, .4])
        cytometry, separate = yc.observations(hist, growth)
        self.assertEqual(set(cytometry), {1, 2})
        self.assertEqual(set(separate), {2, 3})
        self.assertNotIn("Relative growth", cytometry[2])
        self.assertEqual(separate[2], {"Relative growth": 0})
        self.assertEqual(separate[3], {"Relative growth": .4})
        with self.assertRaises(ValueError):
            yc.observations(hist, dict(x=[1, 1], output=[0, 0]))

    def test_provisional_calibration(self):
        sensor, mapping = yc.calibration()
        self.assertEqual(len(sensor), 14)
        self.assertEqual(len(mapping), 12)
        self.assertEqual(sensor[1, 1].iptg_mm, 0)
        self.assertEqual(mapping[0.027857326], .25)
        self.assertEqual(set(mapping.values()), {s.iptg_mm for s in sensor.values()} - {30, 40})
        self.assertTrue(all(s.input_rpu is None for s in sensor.values()))

    def test_archive_and_conflicting_parts(self):
        data = [
            dict(collection="header", organism="Saccharomyces cerevisiae BY4741"),
            dict(collection="measurement_std", signal_carrier_units="RPU",
                 integrated_sequence=["ORIGIN", "1 acgt", "//"]),
            dict(collection="parts", name="part", dnasequence="AA"),
            dict(collection="parts", name="part", dnasequence="TT"),
            dict(collection="parts", name="out", dnasequence="GG"),
            dict(collection="gates", name="gate", model="m", structure="s"),
            dict(collection="models", name="m", functions=dict(cytometry="c", toxicity="t")),
            dict(collection="structures", name="s", outputs=["out"],
                 devices=[dict(name="device", components=["#in1", "sub"]),
                          dict(name="sub", components=["part"])]),
            dict(collection="functions", name="t", table=dict(x=[2], output=[1])),
            dict(collection="functions", name="c", table=[dict(x=1, bin=[1, 2], output=[.3, .7])]),
        ]
        raw = json.dumps(data).encode()
        with TemporaryDirectory() as tmp, patch.object(yc, "SHA", hashlib.sha256(raw).hexdigest()):
            folder = Path(tmp)
            source = folder / "fixture.json"
            source.write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "input grid"):
                yc.archive(folder, source)
            sensor, _ = yc.calibration()
            with patch.object(yc, "calibration", return_value=(sensor, {1: 0.0})):
                plan = yc.archive(folder, source)
                self.assertEqual(plan, yc.archive(folder))
            _, parts, members, samples = plan
            self.assertEqual(members["gate"], ["out", "part"])
            self.assertIsNone(parts["part"])
            self.assertEqual(parts["part [UCF index 2]"], "AA")
            self.assertEqual(parts["part [UCF index 3]"], "TT")
            self.assertEqual(set(samples), {"sensor", "cytometry", "growth"})
            self.assertEqual(samples["cytometry"][1, 1].iptg_mm, 0)
            self.assertIsNone(samples["growth"][1, 1].iptg_mm)
            self.assertNotIn("Input (RPU)", yc.SIGNALS)
            self.assertIn("Input (RPU)", (folder / "cytometry.csv").read_text())
            hist = folder / "histograms.json"
            self.assertEqual(json.loads(hist.read_bytes())["histograms"][0]["function"], data[-1])
            hist.write_text("changed")
            with self.assertRaisesRegex(ValueError, "differs"):
                yc.save(hist, b"original")
            self.assertEqual(hist.read_text(), "changed")

    def test_assay_supplements(self):
        sensor, _ = yc.calibration()
        samples = {
            "sensor": sensor,
            "cytometry": {(1, 1): yc.Sample("gate", 1, 0, yc.summarize([1], [1])),
                          (1, 2): yc.Sample("gate", 2, .25, yc.summarize([1], [1]))},
            "growth": {(1, 1): yc.Sample("gate", 1, None, {"Relative growth": .8})},
        }
        header = dict(organism="host", genome="genome", media="medium", temperature=30, growth="info")
        plan = header, {"part": None}, {"gate": ["part"]}, samples
        with patch("flapjack_import.registry.ensure", side_effect=range(1, 100)) as ensure, patch(
                "flapjack_import.registry.sync_rows", return_value=0) as sync:
            api = Mock()
            api.rest.return_value = {"actions": {"POST": {"sequence": {}}}}
            yc.write(api, plan, 50)
        supplements = [c.kwargs["concentration"] for c in ensure.call_args_list
                       if c.args[1] == "supplement"]
        self.assertEqual(len(supplements), 14)
        self.assertEqual(supplements[:3], [0, .0001, .00025])
        sensor_meta, gate_meta, growth_meta = [c.args[3] for c in sync.call_args_list]
        self.assertTrue(gate_meta[1, 1]["supplement_ids"])
        self.assertEqual(gate_meta[1, 1]["supplement_ids"], sensor_meta[1, 1]["supplement_ids"])
        self.assertEqual(gate_meta[1, 2]["supplement_ids"], sensor_meta[1, 3]["supplement_ids"])
        self.assertEqual(growth_meta[1, 1]["supplement_ids"], [])

    def test_wrong_source_rejected(self):
        with self.assertRaisesRegex(ValueError, "checksum"):
            yc.parse(b"[]")


if __name__ == "__main__":
    unittest.main()
