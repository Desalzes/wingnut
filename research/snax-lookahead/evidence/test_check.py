"""Mutations of the portable EXP-074 receipts, separate from the timed apparatus."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check


class TestReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = check.read(check.HERE / "verified.json", check.VERIFIED)
        cls.inventory = check.read(check.HERE / "files.json", check.FILES)

    def setUp(self):
        self.data, self.files = deepcopy(self.report), deepcopy(self.inventory)

    def reject(self, message):
        with self.assertRaisesRegex(ValueError, message):
            check.check(self.data, self.files)

    def replace(self, name):
        # Replace both reset commitments so a stale digest cannot explain rejection.
        for row in check.rows():
            actual, mode, gap, traced, fault = row
            ref = actual if traced or fault else f"gap-{gap}-{mode}-0"
            if ref == name:
                item = dict(job=row, result=self.data["observations"][ref], files=self.files[ref])
                self.data["jobs"][actual] = sha256(check.encode(item)).hexdigest()

    def test_public_summary(self):
        summary = check.check(self.data, self.files)
        self.assertEqual(summary["outcome"], "SUPPORTED_IN_TIER")
        self.assertEqual(summary["software_hardware"]["4"], (56028, 13366))
        self.assertEqual(sum(summary["saved_by_phase"].values()), 42662)

    def test_threshold(self):
        grid = {(i, g, r): (100, 80 if g == 4 else 101)
                for i in ("01", "02") for g in check.GAPS for r in (0, 1)}
        self.assertEqual(check.compare(grid), "SUPPORTED_IN_TIER")
        grid["02", 4, 1] = (100, 81)
        self.assertEqual(check.compare(grid), "FALSIFIED")
        for bad in (0, -1, True, 80.0, 5_000_000):
            grid["02", 4, 1] = (100, bad)
            with self.assertRaises(ValueError):
                check.compare(grid)
        del grid["02", 4, 1]
        with self.assertRaises(ValueError):
            check.compare(grid)

    def test_missing_reset(self):
        del self.data["jobs"]["gap-4-1-1"]
        self.reject("matrix inventory")

    def test_digest_drift(self):
        self.files["gap-4-1-0"]["logs/wn.trace"] = "1"*64
        self.reject("job commitment")

    def test_history(self):
        self.files["illegal-first-0"]["host.bin"] = "0"*64
        self.reject("historical witness")

    def test_counted_fault(self):
        self.data["observations"]["illegal-last-1"]["elapsed"] = 20
        self.reject("illegal control")

    def test_extra_read(self):
        self.data["observations"]["gap-4-0-0"]["traffic"]["image"]["tail"][2][1] += 32
        self.reject("image tail")

    def test_short_drain(self):
        self.data["observations"]["gap-4-1-0"]["shutdown"]["poll"] += 1
        self.reject("drain")

    def test_credit_change(self):
        self.data["observations"]["gap-4-1-0"]["accelerator"]["max_reserved"] -= 1
        self.reject("common tile")

    def test_early_offer(self):
        v = self.data["observations"]["gap-4-1-0"]
        v["owner"]["first_offer"] = v["retirement"]["inbound"]["last_reply"]
        self.reject("retirement")

    def test_misassigned_cycles(self):
        phases = self.data["observations"]["gap-4-0-0"]["phases"]
        phases["configuration"] += 1
        phases["conversion_and_sync"] -= 1
        self.reject("phase accounting")

    def test_false_hart(self):
        self.files["trace-16-1"]["logs/trace_chip_00_hart_00001.dasm"] = "4"*64
        self.reject("hart exit")

    def test_stale_bypass(self):
        name = "gap-1-0-0"
        self.files[name]["logs/wn.trace"] = "2"*64
        self.replace(name)
        self.reject("bypass drift")

    def test_instrumentation(self):
        name = "trace-16-1"
        self.files[name]["logs/wn_dma.trace"] = "3"*64
        self.replace(name)
        self.reject("instrumentation drift")

    def test_wrong_outputs_everywhere(self):
        for name, files in self.files.items():
            if "expected.bin" in files:
                files["expected.bin"] = "4"*64
                self.replace(name)
        self.reject("operand drift")

    def test_repeated_timing(self):
        self.data["cycles"][-1] = self.data["cycles"][0]
        self.reject("decision or timing drift")

    def test_false_outcome(self):
        self.data["outcome"] = "FALSIFIED"
        self.reject("decision or timing drift")


if __name__ == "__main__":
    unittest.main()
