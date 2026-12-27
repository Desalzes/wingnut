"""Regression controls for the instance-relative holdout gate."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from contextlib import chdir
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
        import os

        # A real tree must resolve first. A bad ref also raises CalledProcessError,
        # but says nothing about whether either required file is checked.
        folder = Path("capsules/CAP-006")
        (self.root / folder).mkdir(parents=True)
        for name in ("capsule.json", "submission.py", "referee.py"):
            (self.root / folder / name).write_text("checkout must not supply a missing file")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        for missing in ("capsule.json", "submission.py"):
            with (
                self.subTest(missing=missing),
                tempfile.TemporaryDirectory() as repo,
                chdir(repo),
                patch.dict(os.environ, env, clear=True),
                patch.object(holdout_gate, "SEEDED_CAPSULES", ("CAP-006",)),
            ):
                subprocess.run(["git", "init", "-q"], check=True)
                folder.mkdir(parents=True)
                for path in (self.root / folder).iterdir():
                    if path.name != missing:
                        (folder / path.name).write_bytes(path.read_bytes())
                subprocess.run(["git", "add", "-f", "capsules"], check=True)
                tree = subprocess.check_output(["git", "write-tree"], text=True).strip()
                present = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", tree], text=True)
                self.assertEqual(set(present.splitlines()),
                                 {str(folder / name) for name in ("capsule.json", "submission.py", "referee.py")
                                  if name != missing})
                with self.assertRaises((subprocess.CalledProcessError, FileNotFoundError)) as caught:
                    holdout_gate.compare_holdouts(self.root, tree, [1, 77])
                error = caught.exception
                if isinstance(error, subprocess.CalledProcessError):
                    self.assertEqual(error.cmd, ["git", "show", f"{tree}:{folder / missing}"])
                else:
                    # A recursively restored tree reaches the runner's required-file check.
                    self.assertEqual(str(error), "Capsule CAP-006 missing capsule.json or submission.py")

    def test_zero_baseline_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Baseline score must be positive"):
            self._run_case({1: 0.0, 77: 100.0}, {1: 0.0, 77: 99.0})

    def test_public_offset_is_rejected(self):
        with patch.object(holdout_gate, "_base_file", return_value=b"placeholder"):
            with self.assertRaisesRegex(ValueError, "nonzero"):
                holdout_gate.compare_holdouts(self.root, "base-sha", [0])


if __name__ == "__main__":
    unittest.main()
