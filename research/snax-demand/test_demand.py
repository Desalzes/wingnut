"""Registration, integration contracts and integer decision checks. No models."""

from contextlib import redirect_stderr
import inspect
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import campaign
import compare_jobs as score
import designs
import direct_hardware
import direct_job
import observation
import preflight
import release


class Comparison(unittest.TestCase):
    def test_registration(self):
        spec = designs.registration()
        self.assertEqual(spec["experiment_id"], "EXP-077")
        files = designs.sources()
        for name in ("preflight.py", "compare_jobs.py", "component.py", "campaign.py",
                     "direct_job.py", "direct_hardware.py", "direct/wn_direct.sv",
                     "structure/direct_check.py", "reader/port_parity.py", "reader/demand_trace.py"):
            self.assertIn("snax-demand/" + name, files)
        self.assertIn("snax-lookahead/evidence/verified.json", files)
        self.assertIn("snax-pack/trial.py", files)

    def test_matrix_order(self):
        arms = "DCS"
        names = [f"illegal-{bad}-{a}" for bad in ("first", "last") for a in arms]
        names += [f"trace-{g}-{a}" for g in (0, 16) for a in arms]
        names += [f"gap-{g}-{a}-{n//3}" for g in (0, 1, 4, 16) for n, a in enumerate("DCSSCD")]
        self.assertEqual(names, [row[0] for row in designs.JOBS])
        self.assertEqual(len(set(names)), 36)
        self.assertEqual([score.legacy(row) for row in designs.JOBS if row[1] == "S"],
                         [row for row in release.JOBS if row[1] == 1])

    def test_enforce_parent_hardware(self):
        parent = inspect.getsource(release.hardware)
        self.assertEqual(inspect.getsource(direct_hardware.hardware),
                         parent.replace("hardware(work)", "hardware(work, arm)").replace(
                             "structure.check(sx)", "direct_check.check(sx, arm)"))
        for attr in ("identity", "measure", "require", "trial", "install"):
            self.assertIs(getattr(direct_hardware, attr), getattr(release, attr))

    def test_common_setup(self):
        observations = json.loads(designs.REPORT.read_bytes())["observations"]
        for name in ("illegal-first-1", "illegal-last-1", "trace-16-1", "gap-4-1-0"):
            result = observations[name]
            original = score.setup(result)
            for field in ("start", "descriptor", "first_input", "last_input"):
                ext = dict(result["external"])
                ext[field] += 1
                self.assertNotEqual(original, score.setup(dict(result, external=ext)))
            if not result["fault"]:
                self.assertEqual(original, score.setup(dict(result, elapsed=result["elapsed"] + 1)))

    def test_enforce_parent_reader(self):
        old = inspect.getsource(observation.check)
        for before, after in [
            ("mode: int, gap:", "arm: str, gap:"),
            ("    require(type(gap)", '    require(arm in ("D", "C"), "expected direct arm")\n'
                                      "    mode = 1\n    require(type(gap)"),
            ("controls.inactive(", "demand_trace.inactive("),
            ("tile.verify(", "demand_trace.verify("),
            ('run/"expected.bin", 1)', 'run/"expected.bin", arm)'),
            ("readout.timing(", "demand_trace.timing("),
        ]:
            self.assertEqual(old.count(before), 1)
            old = old.replace(before, after)
        self.assertEqual(inspect.getsource(direct_job.check), old)
        for attr in ("image_bus", "controls", "drain_job", "elf", "execution", "handoff", "memory",
                     "observe", "packio", "partition", "ports", "require", "retirement", "shutdown"):
            self.assertIs(getattr(direct_job, attr), getattr(observation, attr))
        with self.assertRaisesRegex(ValueError, "direct arm"):
            direct_job.check(None, None, "S", 0, False, None)

    @staticmethod
    def times():
        # Equality at both boundaries on primary, deliberate misses elsewhere.
        return {(i, g, a, r): dict(D=170, C=153 if g == 4 else 200, S=150)[a]
                for i in ("01", "02") for g in (0, 1, 4, 16) for a in "DCS" for r in (0, 1)}

    def test_thresholds(self):
        times = self.times()
        result = score.decision(times)
        self.assertEqual(result["outcome"], "SUPPORTED_IN_TIER")
        self.assertEqual(len(result["cycles"]), 16)
        self.assertEqual(score.triplet(170, 153, 150),
                         dict(D=170, C=153, S=150, stream_minus_direct=-20, stream_minus_chain=-3,
                              direct_minus_chain=17, within_stream=True, beats_blocking=True))
        for arm, bad in (("D", 169), ("S", 149), ("C", 154)):
            with self.subTest(arm=arm):
                changes = {(i, 4, arm, r): bad for i in ("01", "02") for r in (0, 1)}
                self.assertEqual(score.decision(times | changes)["outcome"], "FALSIFIED")

    def test_incomplete_and_invalid(self):
        times = self.times()
        key = ("02", 4, "S", 1)
        for bad in (False, True, 150.0, 0, -3, 5_000_000):
            with self.assertRaisesRegex(ValueError, "invalid cycles"):
                score.decision(times | {key: bad})
        with self.assertRaisesRegex(ValueError, "reset or lab drift"):
            score.decision(times | {key: 149})
        with self.assertRaisesRegex(ValueError, "bypass"):
            score.decision(times | {k: 169 for k in times if k[1:3] == (1, "D")})
        del times[key]
        with self.assertRaisesRegex(ValueError, "incomplete"):
            score.decision(times)
        with self.assertRaisesRegex(ValueError, "missing lab"):
            score.report({"01": {}})

    def test_failure_consumes_attempt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for a in designs.ARMS:
                designs.work(root, a, "01").mkdir(parents=True)
            plan = dict(sources=designs.sources())
            transcript = StringIO()
            with (patch.object(campaign, "record", side_effect=ValueError("job failed")) as record,
                  redirect_stderr(transcript)):
                with self.assertRaisesRegex(ValueError, "job failed"):
                    campaign.matrix(root, "01", plan, {}, True, None)
                record.assert_called_once_with(root, "01", plan, designs.JOBS[0], True)
                with self.assertRaises(FileExistsError):
                    campaign.matrix(root, "01", plan, {}, True, None)
                self.assertEqual(record.call_count, 1)
            self.assertEqual(transcript.getvalue(), "starting 01 illegal-first-D\n")
            for a in designs.ARMS:
                self.assertTrue((designs.work(root, a, "01") / "pack-started.json").is_file())
            self.assertFalse((root / "batch-02").exists())
            with self.assertRaisesRegex(ValueError, "existing plan"):
                preflight.blank(root)

    def test_binding_changed_before_dispatch(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for a in designs.ARMS:
                designs.work(root, a, "01").mkdir(parents=True)
            with patch.object(campaign, "record") as record:
                with self.assertRaisesRegex(ValueError, "reader changed"):
                    campaign.matrix(root, "01", {"sources": {}}, {}, True, None)
                record.assert_not_called()

    def test_second_requires_first(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            plans = {"01": {}, "02": {}}
            with (patch.object(preflight, "bind", return_value=(plans, {})),
                  patch.object(campaign, "matrix", side_effect=ValueError("first failed")) as run):
                with self.assertRaisesRegex(ValueError, "first failed"):
                    campaign.campaign("second", root)
                run.assert_called_once_with(root, "01", {}, {}, False, None)


if __name__ == "__main__":
    unittest.main()
