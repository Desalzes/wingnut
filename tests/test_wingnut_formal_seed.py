# SPDX-License-Identifier: Apache-2.0
"""Unit & adversarial negative-control tests for `wingnut_formal` (`CAP-004`, `CAP-005`).

Static trust-gate tests run on pure Python 3.11 stdlib (zero external packages required),
while live Lean 4.37+ and Amaranth/Yosys/Z3 kernel tests execute automatically when
the formal toolchain is installed.
"""

from __future__ import annotations

import os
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


REQUIRE_TOOLCHAIN = os.environ.get("WINGNUT_REQUIRE_FORMAL_TOOLCHAIN") == "1"


def _requires(available: bool, what: str):
    """Skip when the toolchain is absent, unless CI pinned it and demands it.

    A silently skipped kernel test is indistinguishable from a passing one, so
    the formal CI job sets WINGNUT_REQUIRE_FORMAL_TOOLCHAIN=1 and gets a hard
    failure if the pinned toolchain did not install.
    """
    if available:
        return lambda fn: fn
    if REQUIRE_TOOLCHAIN:
        def _fail(fn):
            def _inner(self, *a, **kw):
                self.fail(f"{what} missing while WINGNUT_REQUIRE_FORMAL_TOOLCHAIN=1")
            _inner.__name__ = fn.__name__
            return _inner
        return _fail
    return unittest.skip(f"{what} not installed")


def _has_lean() -> bool:
    try:
        find_lean_binary()
        return True
    except FileNotFoundError:
        return False


def _has_amaranth_and_yosys() -> bool:
    try:
        import amaranth  # noqa: F401
        from wingnut_formal.rtl_lib.credit_skid_buffer import (
            _find_formal_yosys_tools,
            _find_native_yosys_for_synth,
            _tool_env,
        )
        yosys_bin, _ = _find_formal_yosys_tools()
    except (ImportError, FileNotFoundError):
        return False
    env_path = _tool_env()["PATH"]
    if not shutil.which("z3", path=env_path):
        return False
    nat_yosys = _find_native_yosys_for_synth(yosys_bin)
    has_native = bool(
        os.environ.get("YOSYS_BIN")
        or (Path.home() / "opt" / "oss-cad-suite" / "bin" / "yosys").exists()
        or shutil.which("yosys")
    )
    return bool(nat_yosys and has_native)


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

    @_requires(_has_amaranth_and_yosys(), "Amaranth + Yosys + Z3")
    def test_cap005_amaranth_k_induction_and_mutant_canary(self) -> None:
        from wingnut_formal.rtl_lib.credit_skid_buffer import (
            VerifiedCreditSkidBuffer,
            verify_and_synthesize_skid,
        )
        from wingnut_formal.runner import evaluate_formal_capsule

        repo_root = Path(__file__).resolve().parents[1]
        res = evaluate_formal_capsule("CAP-005", repo_root=repo_root)
        # The CAP-005 cost is read back from Yosys synth_ecp5, pinned in CI to
        # YosysHQ oss-cad-suite 2026-12-16 (Yosys 0.72+19 git d7ebcc3a7), where
        # this baseline maps to 57 LUT4 + 31 TRELLIS_FF (119.0).
        self.assertIn(
            res["status"], ("MATCHES_CHAMPION_BASELINE", "VERIFIED_IMPROVEMENT"), res
        )
        self.assertLessEqual(res["candidate_score"], 119.0, res)

        mutant = verify_and_synthesize_skid(
            lambda: VerifiedCreditSkidBuffer(width=8, inject_bug=True),
            bmc_depth=10,
            induction_k=6,
            run_ecp5_synth=False,
        )
        self.assertFalse(mutant["formal_passed"])

    @_requires(_has_lean() and _has_amaranth_and_yosys(), "Lean + Amaranth + Yosys + Z3")
    def test_verify_seed_suite_passes_with_live_mutant_rejection(self) -> None:
        """`wingnut_formal verify-seed`: Lean layer, k-induction, and the 1-bit canary.

        The canary is the point of the seed run: a buffer with one flipped bit
        must be *rejected*. A suite that accepts it proves nothing, however many
        green checks it prints.
        """
        from wingnut_formal.runner import verify_seed_suite

        res = verify_seed_suite(repo_root=Path(__file__).resolve().parents[1])

        # audit_lean_submission raises on a disallowed axiom, so reaching here
        # means the whitelist held. Re-check it in the test rather than trust that.
        from wingnut_formal.trust_gate import ALLOWED_LEAN_STANDARD_AXIOMS

        lean = res["layer1_lean4"]
        self.assertTrue(lean["verified_theorems"], lean)
        for theorem, axioms in lean["verified_theorems"].items():
            for ax in axioms:
                with self.subTest(theorem=theorem, axiom=ax):
                    self.assertTrue(
                        ax in ALLOWED_LEAN_STANDARD_AXIOMS or "._native.bv_decide." in ax,
                        f"theorem {theorem} depends on unexpected axiom {ax}",
                    )

        clean = res["layer2_amaranth_clean"]
        self.assertTrue(clean["formal_passed"], clean)
        self.assertGreaterEqual(clean["k_induction_depth"], 1, clean)
        self.assertEqual(clean["ecp5_cells"]["LUT4"], 57, clean)
        self.assertEqual(clean["ecp5_cells"]["TRELLIS_FF"], 31, clean)

        canary = res["layer2_mutant_canary"]
        self.assertTrue(canary["mutant_rejected"], canary)
        self.assertIn(canary["stage_caught"], ("PROTOCOL_BMC", "K_INDUCTION"), canary)

    @_requires(_has_lean() and _has_amaranth_and_yosys(), "Lean + Amaranth + Yosys + Z3")
    def test_evaluate_all_formal_capsules(self) -> None:
        from wingnut_formal.runner import evaluate_all_formal_capsules

        results = evaluate_all_formal_capsules(repo_root=Path(__file__).resolve().parents[1])
        self.assertEqual([r["capsule_id"] for r in results], ["CAP-004", "CAP-005"])
        for res in results:
            with self.subTest(capsule=res["capsule_id"]):
                self.assertIn(
                    res["status"], ("MATCHES_CHAMPION_BASELINE", "VERIFIED_IMPROVEMENT"), res
                )
                self.assertLessEqual(res["candidate_score"], res["champion_score"], res)


if __name__ == "__main__":
    unittest.main()
