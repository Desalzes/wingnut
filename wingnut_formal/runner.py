# SPDX-License-Identifier: Apache-2.0
"""Evaluator and seed self-test runner for Wingnut Formal Challenge Capsules (`CAP-004`, `CAP-005`)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

from .trust_gate import (
    ALLOWED_LEAN_STANDARD_AXIOMS,
    FormalTrustViolationError,
    assert_safe_amaranth_submission,
    audit_lean_submission,
    find_lean_binary,
)


def verify_seed_suite(repo_root: Path | str = ".") -> Dict[str, Any]:
    """Run full Layer 1 (Lean 4) + Layer 2 (Amaranth/Yosys/Z3 + 1-bit mutant canary) self-check."""
    root = Path(repo_root).resolve()
    lean_suite = root / "wingnut_formal" / "lean_lib" / "WingnutVerifiedSuite.lean"

    lean_res = audit_lean_submission(
        lean_file=lean_suite,
        required_theorems=[
            "WingnutFormal.subtractive_karatsuba_2lvl_fits_ecp5_dsp18",
            "WingnutFormal.subtractive_karatsuba_cross_term_ring",
            "WingnutFormal.divsteps_odd_halving_bound_256bit",
            "WingnutFormal.cap003_fused_quad_xor_lut4_equiv",
        ],
    )

    # Layer 2 (Amaranth/Yosys/Z3) is an optional dependency: import it only when a
    # Layer 2 check actually runs, so Layer 1 (Lean) works on a bare stdlib install.
    from .rtl_lib.credit_skid_buffer import VerifiedCreditSkidBuffer, verify_and_synthesize_skid

    clean_rtl = verify_and_synthesize_skid(
        lambda: VerifiedCreditSkidBuffer(width=8, inject_bug=False),
        bmc_depth=10,
        induction_k=6,
        run_ecp5_synth=True,
    )
    if not clean_rtl["formal_passed"]:
        raise RuntimeError(f"Clean VerifiedCreditSkidBuffer failed formal check: {clean_rtl}")

    # Mandatory 1-bit mutant non-vacuity gate: injected bug MUST fail BMC!
    mutant_rtl = verify_and_synthesize_skid(
        lambda: VerifiedCreditSkidBuffer(width=8, inject_bug=True),
        bmc_depth=10,
        induction_k=6,
        run_ecp5_synth=False,
    )
    if mutant_rtl["formal_passed"]:
        raise RuntimeError("Vacuous formal harness detected: 1-bit credit mutant unexpectedly passed!")

    return {
        "status": "VERIFIED_KERNEL_SEED_OK",
        "layer1_lean4": lean_res,
        "layer2_amaranth_clean": clean_rtl,
        "layer2_mutant_canary": {
            "mutant_rejected": not mutant_rtl["formal_passed"],
            "stage_caught": mutant_rtl["stage_failed"],
            "detection_ms": mutant_rtl["elapsed_ms"],
            "counterexample_table": mutant_rtl.get("counterexample_table", ""),
        },
    }


def _evaluate_cap004(cap_dir: Path, meta: Dict[str, Any]) -> Dict[str, Any]:
    sub_lean = cap_dir / "Submission.lean"
    if not sub_lean.exists():
        raise FileNotFoundError(f"Missing {sub_lean}")

    base_audit = audit_lean_submission(
        lean_file=sub_lean,
        required_theorems=[
            "CAP004.dsp18_bounds_valid",
            "CAP004.karatsuba4_cross_identity",
            "CAP004.secp256k1_pc_fold_fits_64",
        ],
        max_nonempty_lines=meta.get("max_nonempty_lines", 250),
    )

    lean_bin = find_lean_binary()
    locked_judge = """
-- Locked CAP-004 Judge Specification (Uneditable by Contributor)
theorem _judge_check_bounds :
    ∀ (a0 a1 a2 a3 : BitVec 16),
      (((a0.setWidth 20 - a1.setWidth 20) - (a2.setWidth 20 - a3.setWidth 20)).truncate 18).signExtend 20 =
        ((a0.setWidth 20 - a1.setWidth 20) - (a2.setWidth 20 - a3.setWidth 20)) :=
  CAP004.dsp18_bounds_valid

theorem _judge_check_ring :
    ∀ {w : Nat} (u0 u1 v0 v1 : BitVec w),
      (u0 * v0) + (u1 * v1) + (u0 - u1) * (v1 - v0) = u0 * v1 + u1 * v0 :=
  @CAP004.karatsuba4_cross_identity

theorem _judge_check_secp_fold :
    ∀ (hi16 : BitVec 16) (lo32 : BitVec 32),
      let pc64 : BitVec 64 := (1#64 <<< 32) + 977#64
      (hi16.setWidth 64) * pc64 + (lo32.setWidth 64) < (1#64 <<< 50) :=
  CAP004.secp256k1_pc_fold_fits_64

#eval IO.println s!"CAP004_COUNTS:{CAP004.dsp18Count},{CAP004.addSubCount}"
"""
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="wingnut_cap004_judge_") as tmpd:
        driver = Path(tmpd) / "_LockedJudge.lean"
        driver.write_text(sub_lean.read_text(encoding="utf-8") + "\n" + locked_judge, encoding="utf-8")
        proc = subprocess.run(
            [lean_bin, str(driver)],
            cwd=tmpd,
            capture_output=True,
            text=True,
            timeout=10.0,
        )
    judge_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    out = (proc.stdout + "\n" + proc.stderr).strip()
    if proc.returncode != 0:
        raise FormalTrustViolationError(f"CAP-004 locked specification judge rejected submission:\n{out}")

    m_cnt = re.search(r"CAP004_COUNTS:(\d+),(\d+)", out)
    if not m_cnt:
        raise FormalTrustViolationError("CAP-004 submission did not emit valid integer counts.")
    dsp18_muls = int(m_cnt.group(1))
    add_sub_ops = int(m_cnt.group(2))
    if dsp18_muls < 9 or add_sub_ops < 15:
        raise FormalTrustViolationError(
            f"Uncertified schedule counts ({dsp18_muls} DSP18, {add_sub_ops} add/sub) below 4-limb bilinear bound"
        )

    score = float(120 * dsp18_muls + add_sub_ops)
    return {
        "primary_metric_name": "verified_4limb_secp_fold_cost",
        "score": round(score, 4),
        "lower_is_better": True,
        "details": {
            "dsp18_muls": dsp18_muls,
            "add_sub_ops": add_sub_ops,
            "audited_theorems": list(base_audit["verified_theorems"].keys()),
            "std_kernel_axioms_verified": sorted(ALLOWED_LEAN_STANDARD_AXIOMS),
            "judge_wall_ms": judge_ms,
        },
    }


def _evaluate_cap005(cap_dir: Path, meta: Dict[str, Any]) -> Dict[str, Any]:
    sub_py = cap_dir / "submission_amaranth.py"
    if not sub_py.exists():
        raise FileNotFoundError(f"Missing {sub_py}")

    assert_safe_amaranth_submission(sub_py, max_nonempty_lines=meta.get("max_nonempty_lines", 250))

    spec = importlib.util.spec_from_file_location("wingnut_cap005_sub", str(sub_py))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {sub_py}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    if not hasattr(mod, "SubmissionSkidController"):
        raise ValueError("submission_amaranth.py must define class SubmissionSkidController(Elaboratable)")

    from .rtl_lib.credit_skid_buffer import verify_and_synthesize_skid

    res = verify_and_synthesize_skid(
        lambda: mod.SubmissionSkidController(width=8),
        bmc_depth=10,
        induction_k=6,
        run_ecp5_synth=True,
    )
    if not res["formal_passed"]:
        cex = res.get("counterexample_table") or res.get("induction_stdout", "")
        raise ValueError(
            f"CAP-005 formal verification FAILED at {res['stage_failed']} ({res['elapsed_ms']} ms):\n{cex}"
        )

    lut4 = int(res["ecp5_cells"].get("LUT4", 0))
    ff = int(res["ecp5_cells"].get("TRELLIS_FF", 0))
    if lut4 <= 0 or ff <= 0:
        raise RuntimeError(f"Unexpected ECP5 cell extraction: {res['ecp5_cells']}")

    score = float(lut4 + 2 * ff)
    return {
        "primary_metric_name": "ecp5_verified_skid_area_cost",
        "score": round(score, 4),
        "lower_is_better": True,
        "details": {
            "ecp5_lut4": lut4,
            "ecp5_trellis_ff": ff,
            "ecp5_all_cells": res["ecp5_cells"],
            "unbounded_k_induction_proved": True,
            "formal_check_ms": res["formal_check_ms"],
            "ecp5_synth_ms": res["ecp5_synth_ms"],
        },
    }


def evaluate_formal_capsule(capsule_id: str, repo_root: Path | str = ".") -> Dict[str, Any]:
    root = Path(repo_root).resolve()
    cap_dir = root / "formal_capsules" / capsule_id
    meta_path = cap_dir / "capsule.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"Formal capsule metadata missing: {meta_path}")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    sub_file = cap_dir / meta["submission_file"]
    sub_sha256 = hashlib.sha256(sub_file.read_bytes()).hexdigest()

    if capsule_id == "CAP-004":
        res = _evaluate_cap004(cap_dir, meta)
    elif capsule_id == "CAP-005":
        res = _evaluate_cap005(cap_dir, meta)
    else:
        raise ValueError(f"Unsupported formal capsule_id: {capsule_id}")

    champ = float(meta["champion_score"])
    score = float(res["score"])
    rel_gain = (champ - score) / champ if res["lower_is_better"] else (score - champ) / champ
    if rel_gain >= 0.02:
        status = "VERIFIED_IMPROVEMENT"
        vips = min(100, int(15 + 250 * rel_gain))
    elif abs(rel_gain) <= 1e-6:
        status = "MATCHES_CHAMPION_BASELINE"
        vips = 0
    elif rel_gain > 0:
        status = "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD"
        vips = 0
    else:
        status = "REGRESSION_VS_CHAMPION"
        vips = 0

    return {
        "capsule_id": capsule_id,
        "track": meta["track"],
        "formal_tier": meta["formal_tier"],
        "title": meta["title"],
        "submission_file": meta["submission_file"],
        "submission_sha256": sub_sha256,
        "champion_score": champ,
        "candidate_score": score,
        "relative_improvement_pct": round(rel_gain * 100.0, 3),
        "status": status,
        "estimated_vips_if_merged": vips,
        "evaluation": res,
    }


def evaluate_all_formal_capsules(repo_root: Path | str = ".") -> List[Dict[str, Any]]:
    root = Path(repo_root).resolve()
    fdir = root / "formal_capsules"
    cap_ids = sorted(p.name for p in fdir.iterdir() if p.is_dir() and (p / "capsule.json").exists())
    return [evaluate_formal_capsule(cid, repo_root=root) for cid in cap_ids]
