"""Automated stdlib unittest suite for Wingnut registry and Tracks 1, 2, and 3 baselines."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from experiments.track1_reconfigurable.bit_adaptive_datapath import (
    run_track1_experiment,
    segmented_add_64,
    swar_add_64_reference,
)
from experiments.track2_memory_ai.moe_tier_trace_sim import (
    MoEHardwareConfig,
    ThreeTierMoESimulator,
    generate_moe_routing_trace,
    run_track2_experiment,
)
from experiments.track3_math_accel.secp256k1_pipeline_model import (
    MONT_R2_MOD_P,
    SECP256K1_GX,
    SECP256K1_GY,
    SECP256K1_P,
    affine_add,
    bernstein_yang_divsteps_inv_mod_p,
    check_jacobian_pseudorandom_walk_divergence,
    cios_montgomery_mul_256,
    fe_mul_pseudo_mersenne_limbs,
    montgomery_batch_invert,
    run_track3_experiment,
    scalar_mul_affine,
)
from wingnut_registry import ExperimentRegistry


class TestWingnutBaselines(unittest.TestCase):
    def test_track1_bit_segmented_datapath_matches_swar(self) -> None:
        for bits in (2, 4, 8, 16, 32):
            lanes = 64 // bits
            mask = (1 << bits) - 1
            a = [(mask - (i % (mask + 1))) for i in range(lanes)]
            b = [((i * 3 + 1) & mask) for i in range(lanes)]
            swar_out, _ = swar_add_64_reference(a, b, bits)
            wa = sum(a[i] << (i * bits) for i in range(lanes))
            wb = sum(b[i] << (i * bits) for i in range(lanes))
            self.assertEqual(segmented_add_64(wa, wb, bits), swar_out)

        res = run_track1_experiment()
        self.assertTrue(res["functional_verification"]["bit_exact_pass"])
        # High fan-in crossbar penalty must degrade runtime CGRA efficiency below fan-in=4
        self.assertLess(
            res["comparisons"]["cgra_fanin8_vs_swar_lut_efficiency_ratio"],
            res["comparisons"]["cgra_fanin4_vs_swar_lut_efficiency_ratio"],
        )

    def test_track2_moe_tier_invariants_and_falsification_boundary(self) -> None:
        res = run_track2_experiment(num_calib_tokens=96, num_eval_tokens=96, seed=20261216)
        for mode in ("reactive_lru", "freq_pinned_lru", "mtp_lookahead_acc80", "mtp_lookahead_acc55"):
            self.assertTrue(res["skewed_zipf_1p05"][mode]["capacity_invariant_ok"])
        for mode in ("reactive_lru", "freq_pinned_lru", "mtp_lookahead_acc80"):
            self.assertTrue(res["uniform_zipf_0p00_stress"][mode]["capacity_invariant_ok"])

        # Skewed routing improves under 80%-accurate MTP prefetch + pinning, yet NVMe tail + PCIe queue
        # contention keep stall reduction below the aggressive 30% bar, while 55% draft accuracy pollutes DMA.
        self.assertGreater(res["comparisons"]["skewed_stall_reduction_mtp80_vs_lru"], 0.12)
        self.assertLess(
            res["skewed_zipf_1p05"]["mtp_lookahead_acc80"]["avg_stall_ms_per_token"],
            res["skewed_zipf_1p05"]["mtp_lookahead_acc55"]["avg_stall_ms_per_token"],
        )
        # Uniform routing eliminates or reverses static pinning advantage
        self.assertLess(res["comparisons"]["uniform_stall_reduction_pinned_vs_lru"], 0.02)

        cfg = MoEHardwareConfig()
        trace = generate_moe_routing_trace(cfg, num_tokens=16, zipf_alpha=1.0, model_dist_seed=7, token_stream_seed=8)
        buggy = ThreeTierMoESimulator(cfg, policy="reactive_lru", inject_capacity_overflow_bug=True).run_trace(trace)
        self.assertFalse(buggy["capacity_invariant_ok"])

    def test_track3_secp256k1_bit_exact_arithmetic_and_jacobian_canary(self) -> None:
        lhs = (SECP256K1_GY * SECP256K1_GY) % SECP256K1_P
        rhs = (pow(SECP256K1_GX, 3, SECP256K1_P) + 7) % SECP256K1_P
        self.assertEqual(lhs, rhs)

        p13 = scalar_mul_affine(13)
        p29 = scalar_mul_affine(29)
        p42 = scalar_mul_affine(42)
        self.assertEqual(affine_add(p13, p29), p42)

        a = 0x123456789ABCDEF0FEDCBA9876543210112233445566778899AABBCCDDEEFF01 % SECP256K1_P
        b = 0xF0E1D2C3B4A5968778695A4B3C2D1E0F0F1E2D3C4B5A69788796A5B4C3D2E1F3 % SECP256K1_P
        pm, _ = fe_mul_pseudo_mersenne_limbs(a, b)
        self.assertEqual(pm, (a * b) % SECP256K1_P)

        am, _ = cios_montgomery_mul_256(a, MONT_R2_MOD_P)
        bm, _ = cios_montgomery_mul_256(b, MONT_R2_MOD_P)
        abm, _ = cios_montgomery_mul_256(am, bm)
        ab, _ = cios_montgomery_mul_256(abm, 1)
        self.assertEqual(ab, (a * b) % SECP256K1_P)

        inv_a, steps = bernstein_yang_divsteps_inv_mod_p(a)
        self.assertEqual(steps, 742)
        self.assertEqual((inv_a * a) % SECP256K1_P, 1)

        vals = [SECP256K1_GX + i * 97 for i in range(1, 25)]
        invs_f, _ = montgomery_batch_invert(vals, use_divsteps_root=False)
        invs_d, _ = montgomery_batch_invert(vals, use_divsteps_root=True)
        self.assertEqual(invs_f, invs_d)
        for v, inv_v in zip(vals, invs_d):
            self.assertEqual((v * inv_v) % SECP256K1_P, 1)

        canary = check_jacobian_pseudorandom_walk_divergence()
        self.assertTrue(canary["post_step_points_diverged"])

        res = run_track3_experiment()
        self.assertGreater(res["comparisons"]["fe_mul_reduction_factor_b256_vs_gpu_b8"], 4.0)

    def test_experiment_registry_enforces_negative_controls_and_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            art = root / "sample.json"
            art.write_text('{"ok": true}\n', encoding="utf-8")
            reg = ExperimentRegistry(root / "reg.sqlite")
            reg.register_hypothesis("H1.9", "track1_reconfigurable", "Test hyp", "base", "crit")

            with self.assertRaises(ValueError):
                reg.record_run(
                    experiment_id="EXP-999",
                    hypothesis_id="H1.9",
                    track="track1_reconfigurable",
                    evidence_tier="SOFTWARE_TRACE_SIM",
                    deterministic_seed=1,
                    matched_baseline={"name": "b", "workload_id": "w", "parameters": {}},
                    metrics={"baseline": {}, "candidate": {}, "comparison": {}},
                    negative_controls=[{"name": "nc", "expected_failure_detected": False, "detail": "failed"}],
                    falsification_criterion="crit",
                    outcome="SUPPORTED_IN_TIER",
                    notes="n",
                )

            reg.record_run(
                experiment_id="EXP-999",
                hypothesis_id="H1.9",
                track="track1_reconfigurable",
                evidence_tier="SOFTWARE_TRACE_SIM",
                deterministic_seed=1,
                matched_baseline={"name": "b", "workload_id": "w", "parameters": {}},
                metrics={"baseline": {}, "candidate": {}, "comparison": {}},
                negative_controls=[{"name": "nc", "expected_failure_detected": True, "detail": "caught"}],
                falsification_criterion="crit",
                outcome="SUPPORTED_IN_TIER",
                notes="n",
                artifact_paths=[art],
                repo_root=root,
            )
            self.assertEqual(reg.verify_artifacts(root), [])
            art.write_text('{"tampered": true}\n', encoding="utf-8")
            self.assertEqual(len(reg.verify_artifacts(root)), 1)


if __name__ == "__main__":
    unittest.main()
