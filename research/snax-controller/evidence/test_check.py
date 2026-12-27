"""Portable decision, path, inventory and provenance mutations."""
from copy import deepcopy
from math import nextafter
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check
import collect


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = check.load()

    def setUp(self):
        self.data = deepcopy(self.records)
        self.r = self.data["results"]
        self.routes = self.r["routes"]

    def reject(self, why):
        with self.assertRaisesRegex(ValueError, why):
            check.check(**self.data)

    def test_saved(self):
        summary = check.check(**self.data)
        self.assertEqual(summary["outcome"], "INCONCLUSIVE")
        self.assertEqual(summary["misses"], {"A": 10, "B": 10})
        self.assertEqual(summary["checked_paths"], 60)

    def test_export_cannot_change_inputs(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            pre, lab = folder / "pre", folder / "measurements"
            pre.mkdir()
            lab.mkdir()
            alias = folder / "alias"
            alias.symlink_to(pre, target_is_directory=True)
            for dest in (pre / "export", lab / "export", alias / "export"):
                with self.assertRaisesRegex(ValueError, "outside both sealed"):
                    collect.export(pre, lab, dest)
            self.assertEqual(list(pre.iterdir()) + list(lab.iterdir()), [])

    def test_decision_edges(self):
        for build in self.routes.values():
            for rows in build.values():
                for row in rows:
                    row.update(achieved_MHz=50.0, **{"pass": True})
        self.assertEqual(check.decision(self.routes)["outcome"], "SUPPORTED_IN_TIER")
        for arm, status in (("B", "FALSIFIED"), ("A", "INCONCLUSIVE")):
            for b in self.routes.values():
                b[arm][4].update(achieved_MHz=nextafter(50.0, 0.0), **{"pass": False})
            self.assertEqual(check.decision(self.routes)["outcome"], status)

    def test_endpoint(self):
        self.data["paths"]["A1"][0][-1][-1][3] = "wrong"
        self.reject("path digest")

    def test_changed_async(self):
        self.data["paths"]["B2"][2][-1][1][1] += .001
        self.reject("path digest")

    def test_omitted_arc(self):
        self.data["paths"]["B5"][0][-1].pop(1)
        self.reject("path digest")

    def test_one_changed_build(self):
        self.routes["02"]["A"][0]["route_sha256"] = "0" * 64
        self.reject("placement drift")

    def test_wrong_frequency_with_consistent_summary(self):
        for rows in self.routes.values():
            rows["B"][1]["achieved_MHz"] += .5
        self.r["grade"] = check.decision(self.routes)
        self.reject("frequency or critical path")

    def test_reordered_seeds(self):
        for rows in self.routes.values():
            rows["A"].reverse()
        self.reject("timing rows")

    def test_wrong_final_decision(self):
        self.r["grade"]["outcome"] = "FALSIFIED"
        self.reject("decision drift")

    def test_resource_delta(self):
        self.r["placement_delta"][1]["packed"]["TRELLIS_COMB"] += 1
        self.reject("resource deltas")

    def test_packed_mode(self):
        for arm in self.routes.values():
            arm["A"][0]["comb_modes"]["LOGIC"] += 1
        self.reject("packed inventory")

    def test_false_pass_exit(self):
        self.data["sealed"]["02/B/seed-5/nextpnr.exit"] = check.sha256(b"0\n").hexdigest()
        self.reject("routing status")

    def test_mapping_drift(self):
        self.data["maps"]["records"]["02"]["A"]["logic_sha256"] = "a" * 64
        self.reject("mapped designs differ")

    def test_host_changed_in_both_maps(self):
        for pair in self.data["maps"]["records"].values():
            pair["B"]["host"]["commands"] -= 1
        self.reject("mapped host mismatch")

    def test_preflight_changed(self):
        self.data["preflight"]["builds"]["B"]["observations"]["internal"]["log"] = "0" * 64
        self.reject("RTL or mapped")

    def test_apparatus(self):
        self.data["preflight"]["kit"]["snax-ecp5/shell.sv"] = "0" * 64
        self.reject("staged kit")


if __name__ == "__main__":
    unittest.main()
