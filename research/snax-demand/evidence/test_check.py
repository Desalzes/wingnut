"""Offline mutations of EXP-077 publication evidence. No simulator or private lab."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check
import collect


class TestEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = check.read(check.HERE / "verified.json", check.VERIFIED)
        cls.bundle = check.read(check.HERE / "files.json", check.FILES)

    def setUp(self):
        self.data = deepcopy(self.report)
        self.export = deepcopy(self.bundle)
        self.obs = self.data["observations"]
        self.files = self.export["files"]
        self.runs = self.export["runs"]
        self.chain = self.obs["gap-4-C-0"]["result"]

    def reject(self, why):
        with self.assertRaisesRegex(ValueError, why):
            check.check(self.data, self.export)

    def replace(self, ref):
        """Update both labs and reset commitments, keeping the actual publication seals fixed."""
        obs = self.obs[ref]
        for lab in check.LABS:
            for job in check.rows():
                if check.reference(job) == ref:
                    item = dict(job=job, files=self.files[ref], result=obs["result"])
                    self.data["jobs"][job[0]] = check.commitment(item)
                    run = next(r for r in self.runs if r["lab"] == lab and r["name"] == job[0])
                    run["sha256"] = check.commitment(dict(item, lab=lab, ports=obs["ports"]))

    def test_summary(self):
        summary = check.check(self.data, self.export)
        self.assertEqual(summary["outcome"], "SUPPORTED_IN_TIER")
        self.assertEqual((summary["runs"], summary["primary_triplets"]), (72, 4))
        self.assertEqual(len(self.files), 24)
        self.assertEqual(len({r["sha256"] for r in self.runs}), 72)
        self.assertEqual([sum(summary["primary_phases"][a].values()) for a in "DCS"],
                         [15478, 13432, 13366])

    def test_plan_order(self):
        self.assertEqual([r["name"] for r in self.runs[12:18]], [
            "gap-0-D-0", "gap-0-C-0", "gap-0-S-0", "gap-0-S-1", "gap-0-C-1", "gap-0-D-1"])
        self.runs[12], self.runs[13] = self.runs[13], self.runs[12]
        self.reject("run order")

    def test_repeated_lab(self):
        self.runs[36]["sha256"] = self.runs[0]["sha256"]
        self.reject("lab commitment")

    def test_missing_reset(self):
        del self.data["jobs"]["gap-16-S-1"]
        self.reject("matrix inventory")

    def test_reset_commitment(self):
        self.data["jobs"]["gap-4-D-1"] = self.data["jobs"]["gap-4-D-0"]
        self.reject("job commitment")

    def test_wrong_arm(self):
        self.export["inputs"]["arms"]["C"] = self.export["inputs"]["arms"]["D"]
        self.reject("build or control")

    def test_legacy(self):
        self.files["gap-4-S-0"]["logs/wn.trace"] = "0"*64
        self.replace("gap-4-S-0")
        self.reject("S history")

    def test_setup(self):
        self.chain["csr"]["tile"]["initial"] += 1
        self.replace("gap-4-C-0")
        self.reject("common setup")

    def test_blocked_read(self):
        self.obs["gap-4-D-0"]["result"]["reads"]["grant_to_take"] = [[2, 2112]]
        self.reject("direct retirement")

    def test_extra_replacement(self):
        self.chain["accelerator"]["replacement_grants"] += 1
        self.replace("gap-4-C-0")
        self.reject("replacement")

    def test_port_omission(self):
        self.obs["gap-4-C-0"]["ports"]["write_replies"] -= 1
        self.replace("gap-4-C-0")
        self.reject("port witness")

    def test_status(self):
        self.files["illegal-first-D"]["status"] = self.files["gap-0-D-0"]["status"]
        self.reject("file inventory")

    def test_illegal_completion(self):
        self.obs["illegal-last-C"]["result"]["elapsed"] = 100
        self.reject("illegal control")

    def test_wrong_operand(self):
        self.files["gap-4-C-0"]["packed.bin"] = self.files["gap-4-C-0"]["expected.bin"]
        self.reject("tile, payload")

    def test_phase_shift_same_total(self):
        self.chain["phases"]["mover"] -= 1
        self.chain["phases"]["poll_tail"] += 1
        self.replace("gap-4-C-0")
        self.reject("charged phases")

    def test_drain(self):
        self.chain["shutdown"]["poll"] += 1
        self.reject("drain")

    def test_trace(self):
        self.files["trace-16-C"]["logs/wn_csr.trace"] = "0"*64
        self.replace("trace-16-C")
        self.reject("tracing drift")

    def test_gap_one(self):
        self.files["gap-1-D-0"]["logs/wn_dma.trace"] = "0"*64
        self.reject("bypass drift")

    def test_false_decision(self):
        self.data["outcome"] = "FALSIFIED"
        self.reject("decision")
        with self.assertRaisesRegex(ValueError, "verify output"):
            collect.collect(check.HERE, self.data)

    def test_seal(self):
        self.files["gap-4-C-0"]["sim.txt"] = "0"*64
        self.replace("gap-4-C-0")
        self.reject("publication drift")


class TestDecision(unittest.TestCase):
    @staticmethod
    def grid(primary):
        return {(lab, g, r): primary if g == 4 else (100, 200, 50)
                for lab in check.LABS for g in check.GAPS for r in (0, 1)}

    def test_inclusive_and_only_primary(self):
        self.assertEqual(check.decision(self.grid((170, 153, 150)))[0], "SUPPORTED_IN_TIER")
        for values in ((169, 153, 150), (170, 153, 149)):
            self.assertEqual(check.decision(self.grid(values))[0], "FALSIFIED")

    def test_incomplete_or_inconsistent(self):
        for bad in (-1, 0, True, 1.0, 5_000_000):
            with self.assertRaisesRegex(ValueError, "invalid cycles"):
                check.decision(self.grid((170, bad, 150)))
        grid = self.grid((170, 153, 150))
        grid["02", 4, 1] = (170, 154, 150)
        with self.assertRaisesRegex(ValueError, "lab, reset"):
            check.decision(grid)
        del grid["02", 4, 1]
        with self.assertRaisesRegex(ValueError, "incomplete"):
            check.decision(grid)


if __name__ == "__main__":
    unittest.main()
