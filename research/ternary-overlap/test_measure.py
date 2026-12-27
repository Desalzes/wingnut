"""Compact evidence and replay controls. Does not invoke EDA tools."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import measure as m


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.data = m.tables()
        self.sim, self.net, self.physical = self.data

    def test_compact_result(self):
        computed = m.verify()
        self.assertEqual(computed["outcome"], "FALSIFIED")
        self.assertTrue(computed["predicted_schedule"])
        self.assertEqual(computed["max_queued"], 8)
        self.assertEqual(computed["designs"]["tree"]["cost"],
                         {"raw": 2370 * 722, "packed": 2370 * 1818})
        self.assertEqual(computed["designs"]["pairs"]["cost"],
                         {"raw": 2378 * 910, "packed": 2378 * 2298})
        self.assertEqual(sum(r["edges"] for r in computed["designs"].values()), 40811)

    def test_both_products_strict(self):
        ref = m.prior.costs(5, 400, 500, 1)
        self.assertEqual(ref, {"raw": 2600, "packed": 3100})
        for raw, packed in ((2600, 3099), (2599, 3100), (1, 3101), (2601, 1)):
            self.assertEqual(m.prior.decide(ref, m.prior.costs(1, raw, packed, 0)), "FALSIFIED")
        self.assertEqual(m.prior.decide(ref, m.prior.costs(1, 2599, 3099, 0)), "SUPPORTED_IN_TIER")

    def corruptions(self, cases):
        for path, value in cases:
            with self.subTest(path=path):
                mutated = deepcopy(self.data)
                item = mutated
                for key in path[:-1]:
                    item = item[key]
                item[path[-1]] = value
                with self.assertRaises(ValueError):
                    m.analyze(*mutated)

    def test_simulation_and_mapped_controls(self):
        self.corruptions([
            ((0, "arms", "tree", "aborts"), []),
            ((0, "arms", "pairs", "negative_controls", 2, "expected_failure_detected"), False),
            ((0, "arms", "pairs", "monitor", "frames", 3, "max_count"), 9),
            ((0, "arms", "pairs", "monitor", "frames", 4, "builds"), 511),
            ((1, "pairs", "negative_controls"), {}),
            ((1, "pairs", "frames", 3, "holds"), 0),
            ((1, "pairs", "checked_output_sha256"), "1" * 64),
            ((1, "tree", "sha256", "mapped.trace"), "0" * 64),
            ((1, "pairs", "sha256", "mapped.v"), "0" * 64),
            ((1, "pairs", "sha256", "ternary_tile.il"), "0" * 64),
        ])

    def test_failure_is_not_a_loss(self):
        rows = self.physical["corners"]
        self.corruptions([
            ((2, "corners"), rows[:-1]),
            ((2, "corners", 7), rows[5]),
            ((2, "corners", 5, "internal_seed"), rows[6]["internal_seed"]),
            ((2, "corners", 5, "fmax_mhz"), 49.999),
            ((2, "corners", 5, "fmax_mhz"), float("nan")),
            ((2, "corners", 5, "route_status"), False),
            ((2, "corners", 7, "mapped", "MULT18X18D"), 1),
            ((2, "corners", 0, "packed", "TRELLIS_COMB"), 1700),
            ((2, "incomplete"), ["tree/seed-4"]),
        ])

    def test_cost_is_independent_of_schedule_prediction(self):
        self.sim["arms"]["pairs"]["monitor"]["frames"][0]["schedule_misses"] = 1
        measured = m.analyze(*self.data)
        self.assertFalse(measured["predicted_schedule"])
        self.assertEqual(measured["outcome"], "FALSIFIED")

    def test_seed_permutation_detected(self):
        rows = self.physical["corners"]
        rows[7]["fmax_mhz"], rows[8]["fmax_mhz"] = rows[8]["fmax_mhz"], rows[7]["fmax_mhz"]
        with patch.object(m, "recheck", return_value=self.data):
            with self.assertRaisesRegex(ValueError, "replayed result"):
                m.verify(dict(physical=None, suite=None))

    def test_locations_and_non_path_fields(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "pairs/mapped.json"
            path.parent.mkdir()
            path.write_text("{}")
            with self.assertRaisesRegex(ValueError, "raw hash mismatch"):
                m.locations(self.physical, Path(root), Path(root))
        canonical = m.load(m.EVIDENCE / "source-paths.json")
        self.assertEqual(len(canonical), 22)
        with patch.object(m, "recheck", return_value=self.data), patch.object(
                m, "locations", return_value=canonical):
            self.net["pairs"]["sha256"]["synth.json"] = "c" * 64
            self.physical["corners"][6]["sha256"]["route.log"] = "d" * 64
            self.assertEqual(m.verify(dict(physical=None, suite=None)), m.verify())
            self.physical["corners"][6]["sha256"]["design.config"] = "e" * 64
            with self.assertRaisesRegex(ValueError, "portable fields"):
                m.verify(dict(physical=None, suite=None))
            canonical.pop("tree/mapped.json")
            with self.assertRaisesRegex(ValueError, "source locations"):
                m.verify(dict(physical=None, suite=None))
