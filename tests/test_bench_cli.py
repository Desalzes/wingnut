"""Exercise CLI output and exit codes with synthetic results only."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wingnut_bench import __main__ as cli


def invoke(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = cli.main(list(args))
    return status, out.getvalue(), err.getvalue()


class TestBenchCLI(unittest.TestCase):
    def setUp(self):
        self.one = self.enterContext(patch.object(cli, "evaluate_capsule"))
        self.all_capsules = self.enterContext(patch.object(cli, "evaluate_all_capsules"))
        self.result = {
            "capsule_id": "CAP-DEMO",
            "containment": {"enforced": True, "mode": "mock"},
            "status": "VERIFIED_IMPROVEMENT",
        }
        self.one.return_value = self.result
        self.all_capsules.return_value = [self.result]

    def test_help_describes_unpaired_offset(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as exit_call:
            cli.main(["evaluate", "--help"])
        self.assertEqual(exit_call.exception.code, 0)
        self.assertIn("unpaired", out.getvalue().lower())

    def test_zero_offset_stays_quiet(self):
        for args in ([], ["--holdout-offset", "0"]):
            with self.subTest(args=args):
                self.assertEqual(invoke("evaluate", "CAP-DEMO", *args),
                                 (0, json.dumps(self.result, indent=2) + "\n", ""))
                self.one.assert_called_with("CAP-DEMO", Path("."), holdout_seed_offset=0)

    def test_single_offset_diagnostic_keeps_strict_success_and_json(self):
        status, out, err = invoke("evaluate", "CAP-DEMO", "--root", "demo",
                                  "--holdout-offset", "12", "--strict")
        self.one.assert_called_once_with("CAP-DEMO", Path("demo"), holdout_seed_offset=12)
        self.assertEqual(status, 0)
        self.assertEqual(out, json.dumps(self.result, indent=2) + "\n")
        self.assertIn("--holdout-offset 12", err)
        self.assertIn("unpaired diagnostic", err)
        self.assertIn("python3 -m wingnut_bench.holdout_gate --base-ref <trusted-full-sha> --offsets 1 77", err)

    def test_all_offset_keeps_strict_regression(self):
        self.all_capsules.return_value.append(
            dict(self.result, capsule_id="CAP-OTHER", status="REGRESSION_VS_CHAMPION")
        )
        status, out, err = invoke("evaluate", "--all", "--holdout-offset", "-3", "--strict")
        self.all_capsules.assert_called_once_with(Path("."), holdout_seed_offset=-3)
        self.assertEqual(status, 1)
        self.assertEqual(out, json.dumps(self.all_capsules.return_value, indent=2) + "\n")
        self.assertIn("CAP-OTHER regressed", err)
        self.assertIn("--holdout-offset -3", err)
        self.assertEqual(err.count("unpaired diagnostic"), 1)

    def test_containment_warning_and_strict_failure_survive(self):
        self.result.update(containment={"enforced": False, "mode": "mock"},
                           status="UNSANDBOXED_MATCHES_CHAMPION_BASELINE")
        for args, expected in (([], 0), (["--strict"], 1)):
            with self.subTest(args=args):
                status, out, err = invoke("evaluate", "CAP-DEMO", "--holdout-offset", "9", *args)
                self.assertEqual(status, expected)
                self.assertEqual(out, json.dumps(self.result, indent=2) + "\n")
                self.assertIn("WITHOUT containment (mock)", err)
                self.assertEqual("was not scored under containment" in err, bool(args))
                self.assertIn("unpaired diagnostic", err)

    def test_preview_matches_written_board(self):
        md = "# Test board\n\nRank 1 ✓\n"
        with tempfile.TemporaryDirectory() as root, patch.object(
            cli, "render_leaderboard_markdown", return_value=md
        ) as render:
            board = Path(root) / "LEADERBOARD.md"
            args = ["render-leaderboard", "--root", root]
            status, preview, err = invoke(*args)
            render.assert_called_once_with(Path(root))
            self.assertFalse(board.exists())
            self.assertEqual((status, err), (0, ""))
            self.assertEqual(invoke(*args, "--write"), (0, "Wrote LEADERBOARD.md\n", ""))
            self.assertEqual(board.read_text(encoding="utf-8"), md)
            self.assertEqual(preview, md)
