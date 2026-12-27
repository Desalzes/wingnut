"""Regression controls for the instance-relative holdout gate."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wingnut_bench import holdout_gate


class TestHoldoutGate(unittest.TestCase):
    def _run_case(self, baseline, candidate, same_hash=False):
        def fake_base_file(ref, path):
            return b"baseline" if path.endswith("submission.py") else b'{"champion_score": 999999}'
        def fake_evaluate(capsule, root, holdout_seed_offset=0):
            is_baseline = Path(root) != self.root
            score = baseline[holdout_seed_offset] if is_baseline else candidate[holdout_seed_offset]
            return {"candidate_score": score, "submission_sha256": "same" if same_hash else ("base" if is_baseline else "candidate"),
                    "containment": {"enforced": True}}
        with patch.object(holdout_gate, "_base_file", side_effect=fake_base_file), patch.object(
            holdout_gate, "evaluate_capsule", side_effect=fake_evaluate
        ):
            return holdout_gate.compare_holdouts(self.root, "base-sha", [1, 77])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()

    def tearDown(self):
        self.tmp.cleanup()

    def test_unchanged_submission_cannot_win_from_easier_holdout(self):
        results = self._run_case({1: 1456.0, 77: 1443.0}, {1: 1456.0, 77: 1443.0}, same_hash=True)
        self.assertEqual(len(results), 6)
        self.assertEqual(
            {(r["capsule_id"], r["offset"]) for r in results},
            {(c, i) for c in ("CAP-002", "CAP-003", "CAP-006") for i in (1, 77)},
        )
        self.assertTrue(all(x["status"] == "MATCHES_BASELINE" for x in results))
        self.assertTrue(all(x["relative_improvement_pct"] == 0 for x in results))

    def test_real_gain_requires_same_seed_improvement(self):
        results = self._run_case({1: 100.0, 77: 200.0}, {1: 97.0, 77: 194.0})
        self.assertTrue(all(x["status"] == "VERIFIED_IMPROVEMENT" for x in results))
        self.assertTrue(all(x["relative_improvement_pct"] == 3.0 for x in results))

    def test_mixed_seed_results_are_not_universally_verified(self):
        results = self._run_case({1: 100.0, 77: 200.0}, {1: 97.0, 77: 201.0})
        self.assertEqual([x["status"] for x in results[:2]],
                         ["VERIFIED_IMPROVEMENT", "REGRESSION_VS_BASELINE"])

    def test_missing_epfl_base_cannot_be_treated_as_new(self):
        def load(ref, path):
            if path == missing:
                raise subprocess.CalledProcessError(128, ["git", "show"])
            return b"fixture"

        scored = {"containment": {"enforced": True}, "submission_sha256": "same", "candidate_score": 1}
        for name in ("capsule.json", "submission.py"):
            missing = f"capsules/CAP-006/{name}"
            with (
                self.subTest(name=name),
                patch.object(holdout_gate, "_base_file", side_effect=load),
                patch.object(holdout_gate, "evaluate_capsule", return_value=scored),
                self.assertRaises(subprocess.CalledProcessError),
            ):
                holdout_gate.compare_holdouts(self.root, "base-sha", [1, 77])

    def test_zero_baseline_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Baseline score must be positive"):
            self._run_case({1: 0.0, 77: 100.0}, {1: 0.0, 77: 99.0})

    def test_public_offset_is_rejected(self):
        with patch.object(holdout_gate, "_base_file", return_value=b"placeholder"):
            with self.assertRaisesRegex(ValueError, "nonzero"):
                holdout_gate.compare_holdouts(self.root, "base-sha", [0])


if __name__ == "__main__":
    unittest.main()
