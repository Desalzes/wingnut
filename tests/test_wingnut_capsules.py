"""Unit tests for Wingnut zero-trust Challenge Capsules and AST sandbox guard."""

from __future__ import annotations

import json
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
        self.assertEqual(md, (REPO_ROOT / "LEADERBOARD.md").read_text(encoding="utf-8"))

        data = json.loads((REPO_ROOT / "results" / "leaderboard.json").read_text(encoding="utf-8"))
        research = data["research_contributions"]
        self.assertIn("## Research Contributions", md)
        for record in research:
            self.assertIn(record["summary"], md)
            self.assertIn(record["reference"], md)
        records = sum(e["github_handle"] == "Desalzes" for e in data["entries"])
        rank_table = md.split("## Contributors", 1)[1].split("## Research Contributions", 1)[0]
        des_row = next(row for row in rank_table.splitlines() if "`@Desalzes`" in row)
        self.assertEqual(int(des_row.split("|")[4].strip()), records)

    def test_cap001_prices_wide_adds_above_narrow_adds(self) -> None:
        """Issue #17: a wide product add (ADD_P/SUB_P) costs 2.1, a narrow limb add costs 1."""
        meta = json.loads((REPO_ROOT / "capsules" / "CAP-001" / "capsule.json").read_text(encoding="utf-8"))
        self.assertIn("2.1 * wide_add_ops", meta["formula"])
        res = [r for r in evaluate_all_capsules(REPO_ROOT) if r["capsule_id"] == "CAP-001"][0]
        d = res["evaluation"]["details"]
        self.assertEqual(d["add_sub_ops"], d["narrow_add_ops"] + d["wide_add_ops"])
        self.assertGreater(d["wide_add_ops"], 0)
        self.assertAlmostEqual(res["candidate_score"], 120 * d["dsp18_muls"] + d["narrow_add_ops"] + 2.1 * d["wide_add_ops"], places=4)
        self.assertEqual(res["champion_score"], meta["champion_score"])


if __name__ == "__main__":
    unittest.main()
