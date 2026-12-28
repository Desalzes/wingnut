"""Regression controls for the instance-relative holdout gate."""
from __future__ import annotations

import io
import subprocess
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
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
        self.enterContext(patch.object(holdout_gate, "_resolve_base_ref", return_value="base-sha"))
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

    def test_baseline_is_graded_by_the_base_revisions_referee(self):
        seen = []

        def fake_base_file(ref, path):
            return b"BASE REFEREE" if path.endswith("referee.py") else b"x"

        def fake_evaluate(capsule, root, holdout_seed_offset=0):
            ref = Path(root) / "capsules" / capsule / "referee.py"
            if Path(root) != self.root:
                seen.append(ref.read_bytes())
            return {"candidate_score": 10.0, "submission_sha256": "same", "containment": {"enforced": True}}

        self.enterContext(patch.object(holdout_gate, "_resolve_base_ref", return_value="base-sha"))
        with patch.object(holdout_gate, "_base_file", side_effect=fake_base_file), patch.object(
            holdout_gate, "_base_files", return_value=["submission.py", "capsule.json", "referee.py"]
        ), patch.object(holdout_gate, "evaluate_capsule", side_effect=fake_evaluate):
            holdout_gate.compare_holdouts(self.root, "base-sha", [1])
        self.assertEqual(seen, [b"BASE REFEREE"] * len(holdout_gate.SEEDED_CAPSULES))

    def test_base_tree_preserves_nested_binary_fixtures(self):
        import os

        relative = Path("fixtures/deep/row 1\nβ.bin")
        seen = []

        def inspect(capsule, root, holdout_seed_offset):
            if Path(root) != self.root:
                folder = Path(root) / "capsules" / capsule
                self.assertEqual((folder / relative).read_bytes(), b"\x00\xff" + capsule.encode())
                self.assertFalse((folder / "fixtures/untracked").exists())
                seen.append(capsule)
            return {"candidate_score": 1.0, "submission_sha256": "same",
                    "containment": {"enforced": True}}

        # Older gates have no published inventory. Include every paired capsule.
        capsules = getattr(holdout_gate, "SEEDED_CAPSULES", ("CAP-002", "CAP-003"))
        self.assertTrue({"CAP-002", "CAP-003"}.issubset(capsules))
        # Ignore any repository or index inherited from an enclosing Git hook.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        with chdir(self.root), patch.dict(os.environ, env, clear=True):
            subprocess.run(["git", "init", "-q"], check=True)
            folders = [Path("capsules") / cap for cap in capsules]
            for folder in folders:
                (folder / relative).parent.mkdir(parents=True)
                (folder / relative).write_bytes(b"\x00\xff" + folder.name.encode())
                (folder / "referee.py").write_bytes(b"# base")
            subprocess.run(["git", "add", "-f", "capsules"], check=True)
            tree = subprocess.check_output(["git", "write-tree"], text=True).strip()
            for folder in folders:
                (folder / relative).write_bytes(b"candidate")
                (folder / "fixtures/untracked").touch()
            with patch.object(holdout_gate, "evaluate_capsule", side_effect=inspect):
                holdout_gate.compare_holdouts(self.root, tree, [1])
        self.assertEqual(seen, list(capsules))

    def _legacy_tree(self):
        import os

        self.enterContext(chdir(self.root))
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.enterContext(patch.dict(os.environ, env, clear=True))
        subprocess.run(["git", "init", "-q"], check=True)
        runner = Path("wingnut_bench/runner.py")
        runner.parent.mkdir()
        runner.write_text("def _verify_and_score_cap002(): pass\ndef _verify_and_score_cap003(): pass\n")
        capsules = getattr(holdout_gate, "SEEDED_CAPSULES", ("CAP-002", "CAP-003"))
        folders = [Path("capsules") / c for c in capsules]
        for folder in folders:
            folder.mkdir(parents=True)
            (folder / "submission.py").write_bytes(b"# old")
        subprocess.run(["git", "add", "-f", "wingnut_bench", "capsules"], check=True)
        for folder in folders:
            (folder / "referee.py").write_bytes(b"# checkout")
        return folders

    def test_missing_referee_rejected_after_migration(self):
        folders = self._legacy_tree()
        loader = Path("wingnut_bench/_referee.py")
        loader.touch()
        legacy = subprocess.check_output(["git", "write-tree"], text=True).strip()
        for path in (loader, folders[-1] / "referee.py", Path("wingnut_bench/runner.py")):
            subprocess.run(["git", "read-tree", legacy], check=True)
            if path.name == "runner.py":
                path.write_text("from ._referee import load_referee_module\n")
            subprocess.run(["git", "add", "-f", path], check=True)
            tree = subprocess.check_output(["git", "write-tree"], text=True).strip()
            with self.subTest(path=path), patch.object(
                holdout_gate, "evaluate_capsule", side_effect=AssertionError("evaluated incomplete base")
            ):
                with self.assertRaisesRegex(ValueError, "CAP-002.*referee.py"):
                    holdout_gate.compare_holdouts(self.root, tree, [1])

    def test_legacy_referee_fallback_pins_moving_ref(self):
        folders = self._legacy_tree()
        tree = subprocess.check_output(["git", "write-tree"], text=True).strip()
        ref = "refs/test/paired"
        subprocess.run(["git", "update-ref", ref, tree], check=True)
        for folder in folders:
            (folder / "submission.py").write_bytes(b"# new")
        subprocess.run(["git", "add", "-f", "capsules"], check=True)
        later = subprocess.check_output(["git", "write-tree"], text=True).strip()
        seen = []

        def inspect(capsule, root, holdout_seed_offset):
            if Path(root) != self.root:
                folder = Path(root) / "capsules" / capsule
                self.assertEqual((folder / "submission.py").read_bytes(), b"# old")
                self.assertEqual((folder / "referee.py").read_bytes(), b"# checkout")
                seen.append(capsule)
                subprocess.run(["git", "update-ref", ref, later], check=True)
            return {"candidate_score": 1, "submission_sha256": "stub", "containment": {"enforced": True}}

        with patch.object(holdout_gate, "evaluate_capsule", side_effect=inspect):
            rows = holdout_gate.compare_holdouts(self.root, ref, [1])
        self.assertEqual(seen, [f.name for f in folders])
        self.assertEqual({r["base_ref"] for r in rows}, {tree})

    def test_base_tree_rejects_unsupported_entries(self):
        for entry in (b"120000 blob abc\tlink", b"160000 commit abc\tmodule",
                      b"100644 blob abc\t../outside", b"100644 blob abc\t/outside"):
            with self.subTest(entry=entry), patch.object(
                subprocess, "check_output", return_value=entry + b"\0"
            ):
                with self.assertRaises(ValueError):
                    holdout_gate._base_files("base", "capsules/CAP-002")

    def test_only_a_changed_referee_may_rescore_an_unchanged_submission(self):
        def verdict(referees, sources=("same", "same")):
            row = {
                "capsule_id": "CAP-002", "offset": 1, "status": "REGRESSION_VS_BASELINE",
                "baseline_submission_sha256": sources[0], "candidate_submission_sha256": sources[1],
                "baseline_referee_sha256": referees[0], "candidate_referee_sha256": referees[1],
            }
            err = io.StringIO()
            # One row is enough here. test_cap006_pairing covers complete inventories.
            with patch.object(holdout_gate, "_check_coverage"), patch.object(
                holdout_gate, "compare_holdouts", return_value=[row]
            ), patch.object(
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
        self.enterContext(patch.object(holdout_gate, "_resolve_base_ref", return_value="base-sha"))
        with patch.object(holdout_gate, "_base_file", return_value=b"placeholder"), patch.object(
            holdout_gate, "_base_files", return_value=["submission.py", "capsule.json", "referee.py"]
        ):
            with self.assertRaisesRegex(ValueError, "nonzero"):
                holdout_gate.compare_holdouts(self.root, "base-sha", [0])


if __name__ == "__main__":
    unittest.main()
