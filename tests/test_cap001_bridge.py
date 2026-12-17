# SPDX-License-Identifier: Apache-2.0
"""Tests for the Stage 1 -> Stage 3 bridge (`rtl/track3/cap001_bridge.py`).

These run on the standard library alone: the bridge's validation does not need
Amaranth. Only the metadata step imports `Mul18Pipelined` for its latency
constant, so a missing Amaranth skips those cases rather than failing them.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from rtl.track3.cap001_bridge import (
    Cap001BridgeError,
    check_numeric_equivalence,
    evaluate_dag,
    load_and_validate,
    load_cap001_dag,
    schedule_summary,
    signed_width,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CHAMPION = REPO_ROOT / "capsules" / "CAP-001" / "submission.py"


def _has_amaranth() -> bool:
    try:
        import amaranth  # noqa: F401
    except ImportError:
        return False
    return True


class TestSignedWidth(unittest.TestCase):
    def test_bounds_fit(self) -> None:
        for lo, hi in ((0, 0), (0, 65535), (-131072, 131071), (-1, 1), (0, 2**40)):
            w = signed_width(lo, hi)
            self.assertLessEqual(-(2 ** (w - 1)), lo)
            self.assertLessEqual(hi, 2 ** (w - 1) - 1)


class TestBridgeLoad(unittest.TestCase):
    def test_dag_loads_through_the_isolated_worker(self) -> None:
        nodes, outputs = load_cap001_dag(CHAMPION)
        self.assertEqual(len(outputs), 31)
        self.assertTrue(nodes)
        for op, u, v in nodes:
            self.assertIn(op, ("MUL18", "ADD_A", "SUB_A", "ADD_B", "SUB_B", "ADD_P", "SUB_P"))
            self.assertIsInstance(u, int)
            self.assertIsInstance(v, int)

    def test_dag_evaluates_to_the_reference_product(self) -> None:
        nodes, outputs = load_cap001_dag(CHAMPION)
        a_val = 0x1234_5678_9ABC_DEF0 * (1 << 128) + 0xFEED_FACE
        b_val = (1 << 255) - 19
        limbs = lambda v: [(v >> (16 * i)) & 0xFFFF for i in range(16)]
        coeffs = evaluate_dag(nodes, outputs, limbs(a_val), limbs(b_val))
        self.assertEqual(sum(c << (16 * k) for k, c in enumerate(coeffs)), a_val * b_val)

    def test_sandbox_guard_runs_before_lowering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "submission.py"
            bad.write_text("import os\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_cap001_dag(bad)


@unittest.skipUnless(_has_amaranth(), "Amaranth not installed")
class TestBridgeValidation(unittest.TestCase):
    def test_champion_schedule_validates_and_reports_costs(self) -> None:
        sched = load_and_validate(CHAMPION)
        self.assertEqual(sched.dsp18_muls, 92)
        self.assertEqual(sched.narrow_add_sub_ops + sched.wide_add_sub_ops, len(sched.nodes) - 92)
        self.assertEqual(
            sched.composite_cost,
            120 * sched.dsp18_muls + sched.narrow_add_sub_ops + sched.wide_add_sub_ops,
        )
        # Every MUL18 operand must sit inside the signed 18-bit DSP window.
        for op, u, v in sched.nodes:
            if op == "MUL18":
                for w in (u, v):
                    self.assertGreaterEqual(sched.lo[w], -131072)
                    self.assertLessEqual(sched.hi[w], 131071)
        self.assertEqual(len(sched.width), sched.num_wires)

    def test_summary_is_receipt_ready(self) -> None:
        summary = schedule_summary(load_and_validate(CHAMPION))
        self.assertEqual(summary["dsp18_muls"], 92)
        self.assertTrue(summary["algebraic_512bit_identity_proved"])
        self.assertLessEqual(summary["max_dsp_operand_magnitude"], 131071)

    def test_numeric_check_catches_a_swapped_output(self) -> None:
        """A DAG that is algebraically fine but mis-indexed must not reach hardware."""
        sched = load_and_validate(CHAMPION)
        broken = sched.__class__(
            **{
                **{f: getattr(sched, f) for f in sched.__dataclass_fields__},
                "outputs": tuple(sched.outputs[:2][::-1]) + tuple(sched.outputs[2:]),
            }
        )
        with self.assertRaises(Cap001BridgeError):
            check_numeric_equivalence(broken, num_random=2)

    def test_tampered_dag_is_refused(self) -> None:
        """Dropping a product term breaks the bilinear identity and must be caught."""
        src = CHAMPION.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "submission.py"
            bad.write_text(
                src
                + "\n\n_orig_build = build_mul16_circuit\n"
                "def build_mul16_circuit():\n"
                "    nodes, outputs = _orig_build()\n"
                "    outputs[5] = outputs[4]\n"
                "    return nodes, outputs\n",
                encoding="utf-8",
            )
            with self.assertRaises(Cap001BridgeError) as ctx:
                load_and_validate(bad)
            self.assertIn("algebraic verification", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
