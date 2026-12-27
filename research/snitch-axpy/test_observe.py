"""Synthetic controls for the passive observer. No simulator or capture needed."""

from pathlib import Path
import tempfile
import unittest

import observe


ALL = 0xFFFFFFFF
SOC = 1 << 25


class BankChecks(unittest.TestCase):
    def test_one_winner_same_bank(self):
        self.assertEqual(observe.classify(7, 2, 0, 1, ALL, ALL, 0, 0, 0),
                         (7, 2, 5, 5, 0, 0, 0))

    def test_distinct_banks_and_soc_competition(self):
        selected = 11 | (31 << 5) | (11 << 125)
        result = observe.classify(SOC | 3, SOC | 2, selected, (1 << 11) | (1 << 31),
                                  ALL, ALL, 0, 0, 0)
        self.assertEqual(result, (3, 2, 1, 1, 0, 0, 0))

    def test_wide_ownership_and_downstream_blockage(self):
        # Two requests target bank 9 during a wide access. Another targets
        # bank 30 without downstream readiness. No narrow request wins.
        physical = ALL ^ (1 << 30)
        banks = 9 | (9 << 5) | (30 << 10)
        masks = observe.classify(7, 0, banks, (1 << 9) | (1 << 30),
                                 physical ^ 0xFF00, physical, 2, 2, 0)
        self.assertEqual(masks, (7, 0, 7, 0, 3, 4, 3))

    def test_inconsistent_edges_fail(self):
        invalid = [
            (1, 2, 0, 1, ALL, ALL, 0, 0, 0),  # no demand on winning port
            (1, 1, 1, 1, ALL, ALL, 0, 0, 0),  # incorrect routing
            (3, 3, 0, 1, ALL, ALL, 0, 0, 0),  # two wins
            (3, 0, 0, 1, ALL, ALL, 0, 0, 0),  # no win at ready bank
            (1, 1, 0, 1, ALL ^ 1, ALL ^ 1, 0, 0, 0),  # closed bank wins
            (1, 1, 0, 1, ALL, ALL, 1, 1, 0),  # DMA failed to mask eight lanes
            (1, 0, 0, 1, ALL ^ 255, ALL, 1, 0, 0),  # wide not granted
            (0, 0, 0, 0, ALL, ALL, 0, 0, 1),  # unexpected expansion
        ]
        for row in invalid:
            with self.subTest(row=row), self.assertRaises(ValueError):
                observe.classify(*row)


class WindowChecks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.lines = ["wingnut-tcdm-v1\n", "R 1000\n"]
        # Two contenders, port 0 retries under DMA, then wins. A final
        # sample outside the window checks the last included edge.
        for t, v, g, d, r, wide, prev, denied in [
            (2, 3, 2, 1, ALL, 0, 0, 0),
            (3, 1, 0, 1, ALL ^ 255, 1, 3, 1),
            (4, 1, 1, 1, ALL, 0, 1, 1),
            (5, 0, 0, 0, ALL, 0, 1, 0),
        ]:
            self.lines.append(
                f"T {t}000 {v:07x} {g:07x} {0:033x} {d:08x} {r:08x} ffffffff "
                f"{wide} {wide} 0 {prev:07x} {denied:07x} {prev.bit_count():02x} {denied.bit_count():02x}\n"
            )

    def parse(self, lines):
        (self.root / "wingnut-tcdm.log").write_text("".join(lines))
        return observe.analyze(self.root, 2000, 5000)

    def test_port_cycles_and_retry(self):
        result = self.parse(self.lines)
        self.assertEqual(result["cycles"], 3)
        self.assertEqual(result["valid_port_cycles"], 4)
        self.assertEqual(result["granted_port_cycles"], 2)
        self.assertEqual(result["denied_port_cycles"], 2)
        self.assertEqual(result["same_bank_loss_port_cycles"], 1)
        self.assertEqual(result["dma_exclusion_port_cycles"], 1)
        self.assertEqual(result["mixed_overlap_port_cycles"], 0)

    def test_reset_and_clock_origin(self):
        header, reset, *rows = self.lines
        first = (f"T 1000 0000000 0000000 {0:033x} 00000000 ffffffff ffffffff "
                 "0 0 0 0000000 0000000 00 00\n")
        with self.assertRaisesRegex(ValueError, "missing initial edge"):
            self.parse([header, *rows])
        with self.assertRaisesRegex(ValueError, "missing pre-window reset"):
            self.parse([header, first, *rows])
        self.assertEqual(self.parse([header, "R 0\n", reset, *rows]), self.parse(self.lines))

    def test_missing_duplicate_reset_corrupt_mask_or_count(self):
        a, b, c, d, e, f = self.lines
        for lines in ([b, c, d, e, f], [a, b, c, e, f], [a, b, c, d, d, e, f], [a, b, c, d, e],
                      [a, b, c, "R 3000\n", e, f], [a, b, c, d, e, f[:-1]],
                      [a, b, c, d.replace("0000003 ", "0000002 "), e, f],
                      [a, b, c, d, e, f.replace("01 00", "02 00")],
                      [a, b, c, d.replace("ffff", "xxxx"), e, f]):
            with self.subTest(rows=len(lines)), self.assertRaises(ValueError):
                self.parse(lines)


if __name__ == "__main__":
    unittest.main()
