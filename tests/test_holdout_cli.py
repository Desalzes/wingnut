"""CLI regressions for same-instance comparisons and per-offset acceptance."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wingnut_bench import holdout_gate, runner


class TestHoldoutCLI(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(chdir(self.root))
        # Git hooks can export a different repository and index.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.enterContext(patch.dict(os.environ, env, clear=True))
        subprocess.run(["git", "init", "-q"], check=True)
        # The paired EPFL gate publishes its inventory. Older gates have
        # only these two seeded capsules. Keep CAP-003 as the sole change.
        self.capsules = getattr(holdout_gate, "SEEDED_CAPSULES", ("CAP-002", "CAP-003"))
        self.assertTrue({"CAP-002", "CAP-003"}.issubset(self.capsules))
        for capsule in self.capsules:
            folder = self.root / "capsules" / capsule
            folder.mkdir(parents=True)
            (folder / "submission.py").write_bytes(b"# original\n")
            (folder / "capsule.json").write_text('{"champion_score": 9999}')
            (folder / "referee.py").write_text("# fixture\n")
        subprocess.run(["git", "add", "-f", "capsules"], check=True)
        self.base = subprocess.check_output(["git", "write-tree"], text=True).strip()

    def run_gate(self, scores, *, changed=True, baseline=None):
        if changed:
            (self.root / "capsules/CAP-003/submission.py").write_bytes(b"# candidate\n")

        # Only stub the expensive evaluation. Read the bytes selected by the
        # real Git lookup so a wrong base or changed-file decision is visible.
        def evaluate(capsule, root, holdout_seed_offset):
            source = (Path(root) / "capsules" / capsule / "submission.py").read_bytes()
            score = (baseline or {1: 100.0, 23: 200.0})[holdout_seed_offset]
            if capsule == "CAP-003" and Path(root) == self.root:
                score = scores[holdout_seed_offset]
            return {
                "candidate_score": score,
                "submission_sha256": hashlib.sha256(source).hexdigest(),
                "containment": {"enforced": True},
            }

        out, err = io.StringIO(), io.StringIO()
        argv = ["holdout_gate", "--base-ref", self.base, "--offsets", "1", "23"]
        with (
            patch.object(sys, "argv", argv),
            patch.object(holdout_gate, "evaluate_capsule", side_effect=evaluate),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = holdout_gate.main()
        payload = json.loads(out.getvalue())
        self.assertEqual(len(payload), 2 * len(self.capsules))
        rows = {(row["capsule_id"], row["offset"]): row for row in payload}
        self.assertEqual(set(rows), {(c, i) for c in self.capsules for i in (1, 23)})
        for (capsule, offset), row in rows.items():
            if capsule != "CAP-003":
                self.assertEqual(row["status"], "MATCHES_BASELINE", (capsule, offset))
        return code, rows, err.getvalue()

    def test_exact_threshold_on_both_offsets_passes(self):
        code, rows, err = self.run_gate({1: 98.0, 23: 196.0})
        self.assertEqual((code, err), (0, ""))
        for offset in (1, 23):
            self.assertEqual(rows["CAP-003", offset]["status"], "VERIFIED_IMPROVEMENT")

    def test_exact_decimal_gains_match_the_integer_threshold(self):
        code, rows, err = self.run_gate(
            {1: 9.8, 23: 9.212}, baseline={1: 10.0, 23: 9.4}
        )
        self.assertEqual((code, err), (0, ""))
        for offset in (1, 23):
            self.assertEqual(rows["CAP-003", offset]["status"], "VERIFIED_IMPROVEMENT")

    def test_rounded_two_percent_cannot_pass_on_second_offset(self):
        code, rows, err = self.run_gate({1: 90.0, 23: 196.0002})
        self.assertEqual(code, 1)
        self.assertEqual(rows["CAP-003", 23]["relative_improvement_pct"], 2.0)
        self.assertEqual(rows["CAP-003", 23]["status"], "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD")
        self.assertIn("CAP-003 offset 23", err)

    def test_changed_submission_cannot_tie_even_with_a_later_win(self):
        code, rows, err = self.run_gate({1: 100.0, 23: 180.0})
        self.assertEqual(code, 1)
        self.assertEqual(rows["CAP-003", 1]["status"], "MATCHES_BASELINE")
        self.assertEqual(rows["CAP-003", 23]["status"], "VERIFIED_IMPROVEMENT")
        self.assertIn("CAP-003 offset 1", err)

    def test_unchanged_submission_cannot_claim_an_improvement(self):
        code, _, err = self.run_gate({1: 100.0, 23: 180.0}, changed=False)
        self.assertEqual(code, 1)
        self.assertIn("unchanged CAP-003", err)


class TestPublicCutoff(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        capsule = Path("capsules/CAP-002")
        self.folder = self.root / capsule
        shutil.copytree(Path(__file__).resolve().parents[1] / capsule, self.folder)
        self.enterContext(patch.dict(os.environ, {runner.UNSAFE_NO_SANDBOX_ENV: "0"}))

    def score(self, champion, score, lower=True):
        path = self.folder / "capsule.json"
        meta = json.loads(path.read_text())
        meta["champion_score"] = champion
        path.write_text(json.dumps(meta))
        result = ({"score": score, "lower_is_better": lower}, {"enforced": True})
        with patch.object(runner, "_evaluate_isolated", return_value=result):
            return runner.evaluate_capsule("CAP-002", self.root)["status"]

    def test_nonpositive_champions_are_rejected(self):
        for champion in (0.0, -10.0):
            with self.subTest(champion=champion), self.assertRaisesRegex(ValueError, "positive"):
                self.score(champion, champion)

    def test_decimal_scores_on_both_sides_of_the_cutoff(self):
        for lower, score, passes in (
            (True, 9.7999, True), (True, 9.8, True), (True, 9.8001, False),
            (False, 10.1999, False), (False, 10.2, True), (False, 10.2001, True),
        ):
            with self.subTest(lower=lower, score=score):
                expected = "VERIFIED_IMPROVEMENT" if passes else "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD"
                self.assertEqual(self.score(10.0, score, lower), expected)
