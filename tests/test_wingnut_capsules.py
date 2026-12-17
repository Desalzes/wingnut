"""Unit tests for Wingnut zero-trust Challenge Capsules and AST sandbox guard."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from wingnut_bench import (
    SandboxViolationError,
    assert_safe_submission,
    evaluate_all_capsules,
    render_leaderboard_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestWingnutCapsules(unittest.TestCase):
    def test_ast_sandbox_rejects_dangerous_imports_and_builtins(self) -> None:
        bad_snippets = [
            "import os\nx = 1\n",
            "from subprocess import Popen\n",
            "x = open('/etc/passwd').read()\n",
            "y = eval('1+1')\n",
            "z = ().__class__.__bases__[0].__subclasses__()\n",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "submission.py"
            for code in bad_snippets:
                p.write_text(code, encoding="utf-8")
                with self.assertRaises(SandboxViolationError):
                    assert_safe_submission(p)

            p.write_text("import math\nfrom collections import deque\nx = math.gcd(12, 18)\n", encoding="utf-8")
            assert_safe_submission(p)

    def test_all_capsules_verify_without_regressing(self) -> None:
        """Every capsule must verify formally and never score worse than its champion.

        A submission that beats the recorded champion is a valid repository state:
        contributors may only edit `capsules/CAP-xxx/submission.py`, so pinning the
        status to MATCHES_CHAMPION_BASELINE would fail CI on every legitimate
        improvement. Regressions and verification failures are still hard errors.
        """
        results = evaluate_all_capsules(REPO_ROOT)
        self.assertEqual([r["capsule_id"] for r in results], ["CAP-001", "CAP-002", "CAP-003", "CAP-006"])
        for res in results:
            self.assertIn(
                res["status"],
                ("MATCHES_CHAMPION_BASELINE", "VERIFIED_IMPROVEMENT"),
                f"{res['capsule_id']} failed verification or regressed: {res}",
            )
            self.assertLessEqual(
                res["candidate_score"],
                res["champion_score"],
                f"{res['capsule_id']} scored worse than its recorded champion: {res}",
            )

        md = render_leaderboard_markdown(REPO_ROOT)
        self.assertIn("CAP-001", md)
        self.assertIn("CAP-002", md)
        self.assertIn("CAP-003", md)
        self.assertIn("CAP-006", md)
        self.assertIn("@Desalzes", md)
        self.assertIn("Note on rewards", md)
        self.assertNotIn("CHARTER.md", md)
        self.assertNotIn("VIPs", md)

    def test_cap006_negative_control_rejects_flipped_lut_mask(self) -> None:
        import importlib.util
        import json
        from wingnut_bench.runner import _verify_and_score_cap006

        sub_path = REPO_ROOT / "capsules" / "CAP-006" / "submission.py"
        meta = json.loads((REPO_ROOT / "capsules" / "CAP-006" / "capsule.json").read_text(encoding="utf-8"))
        spec = importlib.util.spec_from_file_location("cap006_orig", str(sub_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        orig_fn = mod.map_aig_to_lut4

        class FaultyMod:
            @staticmethod
            def map_aig_to_lut4(num_inputs, and_gates, output_lits):
                luts, outs = orig_fn(num_inputs, and_gates, output_lits)
                i0, i1, i2, i3, mask16 = luts[-1]
                luts[-1] = (i0, i1, i2, i3, mask16 ^ 0x1)
                return luts, outs

        with self.assertRaisesRegex(ValueError, "equivalence FAILED"):
            _verify_and_score_cap006(FaultyMod, meta)


if __name__ == "__main__":
    unittest.main()
