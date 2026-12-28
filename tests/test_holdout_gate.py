"""Regression controls for the instance-relative holdout gate."""
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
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
            holdout_gate, "_base_files", return_value=["submission.py", "capsule.json", "referee.py"]
        ), patch.object(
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
        self.assertEqual(len(results), 4)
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

    def test_baseline_is_graded_by_the_base_revisions_referee(self):
        seen = []

        def fake_base_file(ref, path):
            return b"BASE REFEREE" if path.endswith("referee.py") else b"x"

        def fake_evaluate(capsule, root, holdout_seed_offset=0):
            ref = Path(root) / "capsules" / capsule / "referee.py"
            if Path(root) != self.root:
                seen.append(ref.read_bytes())
            return {"candidate_score": 10.0, "submission_sha256": "same", "containment": {"enforced": True}}

        with patch.object(holdout_gate, "_base_file", side_effect=fake_base_file), patch.object(
            holdout_gate, "_base_files", return_value=["submission.py", "capsule.json", "referee.py"]
        ), patch.object(holdout_gate, "evaluate_capsule", side_effect=fake_evaluate):
            holdout_gate.compare_holdouts(self.root, "base-sha", [1])
        self.assertEqual(seen, [b"BASE REFEREE", b"BASE REFEREE"])

    def test_only_a_changed_referee_may_rescore_an_unchanged_submission(self):
        def verdict(referees, sources=("same", "same")):
            row = {
                "capsule_id": "CAP-002", "offset": 1, "status": "REGRESSION_VS_BASELINE",
                "baseline_submission_sha256": sources[0], "candidate_submission_sha256": sources[1],
                "baseline_referee_sha256": referees[0], "candidate_referee_sha256": referees[1],
            }
            err = io.StringIO()
            with patch.object(holdout_gate, "compare_holdouts", return_value=[row]), patch.object(
                holdout_gate.sys, "argv", ["holdout_gate"]
            ), redirect_stdout(io.StringIO()), redirect_stderr(err):
                return holdout_gate.main(), err.getvalue()

        code, message = verdict(("old", "new"))
        self.assertEqual(code, 0)
        self.assertIn("Maintainer review required", message)
        self.assertEqual(verdict(("old", "old"))[0], 1)
        self.assertEqual(verdict(("old", None))[0], 1)
        self.assertEqual(verdict(("old", "new"), ("base", "candidate"))[0], 1)

    def test_public_offset_is_rejected(self):
        with patch.object(holdout_gate, "_base_file", return_value=b"placeholder"), patch.object(
            holdout_gate, "_base_files", return_value=["submission.py", "capsule.json", "referee.py"]
        ):
            with self.assertRaisesRegex(ValueError, "nonzero"):
                holdout_gate.compare_holdouts(self.root, "base-sha", [0])


if __name__ == "__main__":
    unittest.main()
