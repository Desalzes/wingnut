# SPDX-License-Identifier: Apache-2.0
"""Unit & adversarial negative-control tests for `wingnut_formal` (`CAP-004`, `CAP-005`).

Static trust-gate tests run on pure Python 3.11 stdlib (zero external packages required),
while live Lean 4.37+ and Amaranth/Yosys/Z3 kernel tests execute automatically when
the formal toolchain is installed.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from wingnut_formal.trust_gate import (
    FormalTrustViolationError,
    assert_safe_amaranth_submission,
    audit_lean_submission,
    find_lean_binary,
)


def _has_lean() -> bool:
    try:
        find_lean_binary()
        return True
    except FileNotFoundError:
        return False


def _has_amaranth_and_yosys() -> bool:
    try:
        import amaranth  # noqa: F401
    except ImportError:
        return False
    return bool(shutil.which("yowasp-yosys") and shutil.which("yowasp-yosys-smtbmc"))


class TestWingnutFormalTrustGates(unittest.TestCase):
    def test_lean_static_gate_blocks_custom_axiom_and_native_decide(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            bad_axiom = Path(tmpd) / "BadAxiom.lean"
            bad_axiom.write_text(
                "axiom cheat_all : ∀ (x : BitVec 16), x = 0#16\n"
                "theorem fake (x : BitVec 16) : x = 0#16 := cheat_all x\n",
                encoding="utf-8",
            )
            with self.assertRaises(FormalTrustViolationError):
                audit_lean_submission(bad_axiom, required_theorems=["fake"])

            bad_native = Path(tmpd) / "BadNative.lean"
            bad_native.write_text(
                "theorem fake2 : (1 + 1 = 2) := by native_decide\n",
                encoding="utf-8",
            )
            with self.assertRaises(FormalTrustViolationError):
                audit_lean_submission(bad_native, required_theorems=["fake2"])

    def test_amaranth_ast_gate_blocks_assert_tampering_and_os_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            bad_os = Path(tmpd) / "bad_os.py"
            bad_os.write_text("import os\n", encoding="utf-8")
            with self.assertRaises(FormalTrustViolationError):
                assert_safe_amaranth_submission(bad_os)

            bad_assume = Path(tmpd) / "bad_assume.py"
            bad_assume.write_text("from amaranth import Assume, Module\n", encoding="utf-8")
            with self.assertRaises(FormalTrustViolationError):
                assert_safe_amaranth_submission(bad_assume)

    @unittest.skipUnless(_has_lean(), "Lean 4 binary not installed")
    def test_cap004_lean_kernel_evaluation(self) -> None:
        from wingnut_formal.runner import evaluate_formal_capsule

        repo_root = Path(__file__).resolve().parents[1]
        res = evaluate_formal_capsule("CAP-004", repo_root=repo_root)
        # CAP-004's cost is counted from the Lean proof itself, not from a synthesis
        # tool, so it is exactly reproducible and stays pinned.
        self.assertIn(
            res["status"], ("MATCHES_CHAMPION_BASELINE", "VERIFIED_IMPROVEMENT"), res
        )
        self.assertLessEqual(res["candidate_score"], 1104.0, res)

    @unittest.skipUnless(_has_amaranth_and_yosys(), "Amaranth + YoWASP Yosys not installed")
    def test_cap005_amaranth_k_induction_and_mutant_canary(self) -> None:
        from wingnut_formal.rtl_lib.credit_skid_buffer import (
            VerifiedCreditSkidBuffer,
            verify_and_synthesize_skid,
        )
        from wingnut_formal.runner import evaluate_formal_capsule

        repo_root = Path(__file__).resolve().parents[1]
        res = evaluate_formal_capsule("CAP-005", repo_root=repo_root)
        # The CAP-005 cost is read back from Yosys synth_ecp5, so the exact LUT4 /
        # TRELLIS_FF split moves with the installed Yosys version: Yosys 0.72+19 maps
        # this baseline to 57 LUT4 + 31 TRELLIS_FF (119.0), below the 126.0 recorded in
        # capsule.json. Follow the CAP-001..003 convention and gate on "does not
        # regress" rather than pinning the baseline, which would fail CI on both a
        # legitimate improvement and a Yosys upgrade.
        self.assertIn(
            res["status"], ("MATCHES_CHAMPION_BASELINE", "VERIFIED_IMPROVEMENT"), res
        )
        self.assertLessEqual(res["candidate_score"], 126.0, res)

        mutant = verify_and_synthesize_skid(
            lambda: VerifiedCreditSkidBuffer(width=8, inject_bug=True),
            bmc_depth=10,
            induction_k=6,
            run_ecp5_synth=False,
        )
        self.assertFalse(mutant["formal_passed"])


if __name__ == "__main__":
    unittest.main()
