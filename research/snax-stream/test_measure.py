"""Small matrix and evidence controls. No simulator, build or network."""

from copy import deepcopy
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import measure


class MatrixTests(unittest.TestCase):
    def setUp(self):
        self.rows = {(g, m, r): 91 if m else 100 for g in measure.GAPS
                     for m in measure.MODES for r in measure.REPS}

    def test_exact_boundary_and_diagnostics(self):
        self.assertEqual(measure.decide(self.rows), "FALSIFIED")
        # At 90% exactly, both controls and the no-win diagnostics stand.
        for r in (1, 2):
            self.rows[4, 1, r] = 90
        self.assertEqual(measure.decide(self.rows), "SUPPORTED_IN_TIER")
        for g in (0, 1, 16):
            for r in (1, 2):
                self.rows[g, 1, r] = 1
        for r in (1, 2):
            self.rows[4, 1, r] = 90_001
            self.rows[4, 0, r] = 100_000
        self.assertEqual(measure.decide(self.rows), "FALSIFIED")

    def test_reject_incomplete_and_disagreeing(self):
        for key in self.rows:
            damaged = dict(self.rows)
            del damaged[key]
            with self.assertRaises(ValueError):
                measure.decide(damaged)
            for value in (0, True, 5_000_000, 10.0, self.rows[key]+1):
                with self.assertRaises(ValueError):
                    measure.decide({**self.rows, key: value})
        self.rows[0, 0, 1] = self.rows[0, 0, 2] = 99
        with self.assertRaises(ValueError):
            measure.decide(self.rows)

    def test_parity_compares_all_other_data(self):
        first = dict(files={"x": "unchanged", "logs/wn_wide.trace": "full0"},
                     result=dict(gap=0, external=dict(gap=0, wide=dict(trace_sha256="norm"))))
        second = deepcopy(first)
        second["result"]["gap"] = second["result"]["external"]["gap"] = 1
        second["files"]["logs/wn_wide.trace"] = "full1"
        measure.same_capture(first, second, parity=True)
        with self.assertRaises(ValueError):
            measure.same_capture(first, second)
        with patch.dict(second["files"], x="changed"), self.assertRaises(ValueError):
            measure.same_capture(first, second, parity=True)
        second["result"]["external"]["wide"]["trace_sha256"] = "different"
        with self.assertRaises(ValueError):
            measure.same_capture(first, second, parity=True)

    def test_copied_repetition_and_changed_input(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            p = folder / "receipt.json"
            record = {"job": measure.JOBS[3], "digest": "frozen"}
            measure.receipt(p, record, True)
            measure.receipt(p, record, False)
            with self.assertRaises(FileExistsError):
                measure.receipt(p, record, True)
            for update in (dict(job=measure.JOBS[6]), dict(digest="changed")):
                with self.assertRaises(ValueError):
                    measure.receipt(p, {**record, **update}, False)
            other = folder / "wrong.json"
            other.hardlink_to(p)
            with self.assertRaises(ValueError):
                measure.receipt(other, record, False)
            # Hold every observation constant. Reusing a full directory with
            # its original receipt must not satisfy the second reset.
            def fake_start(run, mode, bad, argv):
                (run / "logs").mkdir(parents=True)
                (run / "host.bin").touch()
                (run / "logs/.rtlbinary").write_text(f"{folder}/program\n")
            with patch.object(measure, "batch_files", return_value=(folder/"model", folder/"program")), \
                 patch.object(measure, "start", side_effect=fake_start), \
                 patch.object(measure, "raw_files", return_value={"host.bin": "a", "logs/x": "x"}), \
                 patch.object(measure.readout, "check", return_value={"elapsed": 1}):
                def run_case(index, write):
                    measure.trial(folder, folder, measure.JOBS[index], {"inputs": ["a", "b"]}, write)
                run_case(3, True)
                copytree(folder/"gap-0-0-1", folder/"gap-0-0-2")
                with self.assertRaisesRegex(ValueError, "receipt mismatch"):
                    run_case(6, False)

    def test_manifest_roles(self):
        self.assertEqual(len(measure.JOBS), 19)
        self.assertEqual(len(set(job[0] for job in measure.JOBS)), 19)
        self.assertEqual(measure.JOBS[0], ("illegal", 0, 0, False))
        self.assertEqual(measure.JOBS[1:3], [("trace-0", 0, 0, True), ("trace-1", 1, 0, True)])
        for g in (0, 1, 4, 16):
            for r in (1, 2):
                for m in (0, 1):
                    self.assertIn((f"gap-{g}-{m}-{r}", m, g, False), measure.JOBS)
