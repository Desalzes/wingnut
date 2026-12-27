"""Exercise the optional v1 toolchain field in a disposable database."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from wingnut_registry import ExperimentRegistry


class ToolchainReceipts(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.sqlite"
        self.registry = ExperimentRegistry(self.path)
        self.registry.register_hypothesis("H2.9", "track2_memory_ai", "Test", "base", "criterion")

    def record(self, **fields):
        return self.registry.record_run(
            experiment_id="EXP-999", hypothesis_id="H2.9", track="track2_memory_ai",
            evidence_tier="CYCLE_ACCURATE_RTL_SIM", deterministic_seed=1,
            matched_baseline={"name": "base", "workload_id": "test", "parameters": {}},
            metrics={"baseline": {}, "candidate": {}, "comparison": {}},
            negative_controls=[{"name": "fault", "expected_failure_detected": True,
                                "detail": "synthetic fixture"}],
            falsification_criterion="criterion", outcome="INCONCLUSIVE", notes="test",
            **fields,
        )

    def read_back(self, receipt):
        with closing(sqlite3.connect(self.path)) as conn:
            row = conn.execute("SELECT receipt_json FROM runs WHERE receipt_id = ?",
                               (receipt["receipt_id"],)).fetchone()
        return json.loads(row[0])

    def test_versions_survive_round_trip_without_mutating_old_receipts(self):
        old = self.record()
        self.assertNotIn("toolchain", old["environment"])
        supplied = {"simulator": "v1.2.3 (build 12)", "compiler": "example 7\nsecond line",
                    "seed_bases": [1, 77], "source_sha256": {"top.sv": "a" * 64}}
        receipt = self.record(toolchain=supplied)
        self.assertEqual(receipt["environment"]["toolchain"], supplied)
        supplied["simulator"] = "changed later"
        supplied["seed_bases"].append(100)
        supplied["source_sha256"].clear()
        self.assertEqual(receipt, self.read_back(receipt))
        self.assertEqual(old, self.read_back(old))

    def test_non_json_or_lossy_toolchain_leaves_no_run(self):
        for value in ([], {"nested": {1: "tool"}}, {"sim": float("nan")}, {"sim": object()}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "toolchain"):
                self.record(toolchain=value)
        self.assertEqual(self.registry.list_runs(), [])
