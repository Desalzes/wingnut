"""CPU-only regression for the documented per-access switch penalty.

Run from the MoE-Infinity root with python -m unittest discover -s <test-dir>
-p 'regression_costfit.py'. No model, GPU or recorded traces required.
"""

import unittest
from types import SimpleNamespace

from benchmarks.cache_simulator.policies import build_policy


class TestSwitchDecay(unittest.TestCase):
    def switched_policy(self, name):
        policy = build_policy(name, 24, num_layers=4, prior=2 / 32)
        # Exercise the real access path and the normal arbitration boundary.
        # Only S3-FIFO hits on the first segment. All policies miss thereafter.
        for key in policy._inners:
            policy._inners[key] = SimpleNamespace(
                on_access=lambda access, k=key: k == "s3fifo" and access == (0, 1)
            )
        for _ in range(policy.RESEGMENT):
            policy.on_access((0, 1))
        self.assertEqual(policy.choice, "s3fifo")
        self.assertEqual(policy.switches, 1)
        self.assertEqual(policy._sw_mass, 1.0)
        return policy

    def test_switch_count_halves_with_accesses(self):
        for name in ("costfit", "costfit3"):
            with self.subTest(policy=name):
                policy = self.switched_policy(name)
                for expected in (0.5, 0.25):
                    for _ in range(policy.HALF_LIFE):
                        policy.on_access((0, 0))
                    self.assertEqual(policy.switches, 1)
                    self.assertAlmostEqual(policy._sw_mass, expected, places=9)

    def test_return_switch_after_two_half_lives(self):
        for name in ("costfit", "costfit3"):
            for periods in (0, 2):
                with self.subTest(policy=name, periods=periods):
                    policy = self.switched_policy(name)
                    for _ in range(periods * policy.HALF_LIFE):
                        policy.on_access((0, 0))
                    # Isolate the penalty by imposing the same 0.6 pp lead.
                    for key in policy._mass:
                        policy._mass[key] = [506.0 if key == "lcnu" else 500.0, 1000.0]
                    policy._re_arbitrate()
                    self.assertEqual(policy.choice, "lcnu" if periods else "s3fifo")
                    self.assertEqual(policy.switches, 2 if periods else 1)
                    self.assertAlmostEqual(
                        policy._sw_mass, 1.25 if periods else 1.0, places=9
                    )
