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
            return {"candidate_score": score, "submission_sha256": "same" if same_hash else ("base" if is_baseline else "candidate")}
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

    def test_zero_baseline_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Baseline score must be positive"):
            self._run_case({1: 0.0, 77: 100.0}, {1: 0.0, 77: 99.0})

    def test_public_offset_is_rejected(self):
        with patch.object(holdout_gate, "_base_file", return_value=b"placeholder"):
            with self.assertRaisesRegex(ValueError, "nonzero"):
                holdout_gate.compare_holdouts(self.root, "base-sha", [0])

    def test_newly_seeded_capsule_missing_from_base_is_evaluated_without_failing(self):
        seen_offsets = []

        def fake_base_file(ref, path):
            if "CAP-006" in path:
                raise subprocess.CalledProcessError(128, ["git", "show"])
            return b"baseline" if path.endswith("submission.py") else b'{"champion_score": 100}'

        def fake_evaluate(capsule, root, holdout_seed_offset=0):
            if capsule == "CAP-006":
                seen_offsets.append(holdout_seed_offset)
            return {"candidate_score": 100.0, "submission_sha256": "same"}

        with patch.object(holdout_gate, "_base_file", side_effect=fake_base_file), patch.object(
            holdout_gate, "evaluate_capsule", side_effect=fake_evaluate
        ):
            results = holdout_gate.compare_holdouts(self.root, "base-sha", [1, 77])
        self.assertEqual(seen_offsets, [1, 77])
        self.assertEqual(len(results), 4)


if __name__ == "__main__":
    unittest.main()
