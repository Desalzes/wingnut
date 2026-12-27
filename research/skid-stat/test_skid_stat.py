"""Offline regression tests using only text, with no hardware tool invocation."""

import unittest

from skid_stat import FIXTURES, check_stock, final_cells

STOCK = FIXTURES[0].read_text(encoding="utf-8")
MARKER = "3. Printing statistics."
CELLS = {"L6MUX21": 10, "LUT4": 57, "PFUMX": 22, "TRELLIS_FF": 31}


class FinalStatTests(unittest.TestCase):
    def test_two_observations(self):
        for fixture in FIXTURES:
            with self.subTest(fixture=fixture.name):
                self.assertEqual(check_stock(fixture.read_text(encoding="utf-8")), {
                    "cells": CELLS, "total": 120, "cost": 119, "wiring_proxy": 32,
                })

    def test_conflicting_intermediate_counts(self):
        earlier = """2.46.12. Executing AIGMAP pass (map logic to AIG).
       41 TRELLIS_FF
2.51. Printing statistics.
=== credit_skid_buffer ===
      130 submodules
       67 LUT4
"""
        self.assertEqual(check_stock(earlier + STOCK)["cells"], CELLS)
        # A plausible early count cannot substitute for a missing final row.
        missing = STOCK.replace("31   TRELLIS_FF", "").replace("120 cells", "89 cells")
        with self.assertRaises(ValueError):
            check_stock(earlier.replace("41 ", "31 ") + missing)

    def test_missing_duplicate_and_incomplete_reports(self):
        for malformed in (
            "", STOCK.replace(MARKER, "2.51. Printing statistics."),
            STOCK.replace(MARKER, MARKER + "\n" + MARKER), STOCK + STOCK,
            STOCK.replace("credit_skid_buffer", "other_module"),
            STOCK.replace("120 cells", "120 cells\n120 cells"),
            STOCK.replace("120 cells", "- cells"),
            STOCK.replace("120 cells", "120 cells\n=== credit_skid_buffer ==="),
            STOCK.replace("120 cells", "120 submodules"),
            STOCK.replace("120 cells", "119 cells"),
            STOCK.replace("22   PFUMX", "11   PFUMX\n11   PFUMX"),
            STOCK.replace("57   LUT4", "57   LUT4 extra"),
            STOCK.replace("57   LUT4", "-57   LUT4"),
            STOCK.split("End of script.")[0],
            STOCK.replace("d7ebcc3a7", "000000000"),
            STOCK + "4. Printing statistics.\n",
        ):
            with self.subTest(tail=malformed[-50:]), self.assertRaises(ValueError):
                final_cells(malformed)

    def test_zero_is_not_missing(self):
        zero = STOCK.replace("10   L6MUX21", "0   L6MUX21").replace("120 cells", "110 cells")
        self.assertEqual(final_cells(zero)["L6MUX21"], 0)
        self.assertNotIn("L6MUX21", final_cells(zero.replace("0   L6MUX21", "")))
        with self.assertRaises(ValueError):
            check_stock(zero)

    def test_empty_inventory_needs_explicit_zero(self):
        head, tail = STOCK.split("120 cells")
        _, footer = tail.split("End of script.")
        empty = head + "0 cells\n\nEnd of script." + footer
        self.assertEqual(final_cells(empty), {})
        with self.assertRaises(ValueError):
            final_cells(empty.replace("0 cells", ""))
        with self.assertRaises(ValueError):
            check_stock(empty)

    def test_stock_requires_the_entire_histogram(self):
        for changed in (
            STOCK.replace("120 cells", "119 cells").replace("57   LUT4", "56   LUT4"),
            STOCK.replace("120 cells", "135 cells").replace("57   LUT4", "64   LUT4")
                 .replace("22   PFUMX", "26   PFUMX").replace("10   L6MUX21", "14   L6MUX21"),
            STOCK.replace("22   PFUMX", "23   PFUMX").replace("10   L6MUX21", "9   L6MUX21"),
            STOCK.replace("120 cells", "121 cells\n        1   OTHER_CELL"),
            STOCK.replace("120 cells", "120 cells\n        0   OTHER_CELL"),
        ):
            with self.subTest(cells=final_cells(changed)), self.assertRaises(ValueError):
                check_stock(changed)


if __name__ == "__main__":
    unittest.main()
