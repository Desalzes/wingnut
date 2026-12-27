"""Exercise independent consistency checks on the published AXPY observations."""

import unittest

from summarize import read
from verify import HERE, validate_banks, verify_tables


class PublishedTables(unittest.TestCase):
    def test_measurement_set(self):
        self.assertEqual(verify_tables(HERE / "evidence")["observations"], 136)

    def test_bank_mismatch(self):
        rows = read(HERE / "evidence/banks-primary.csv")
        expected = {row["name"]: int(row["cycles"]) for row in rows}
        for key in ("cycles", "denied_port_cycles", "valid_port_cycles", "same_bank_loss_port_cycles"):
            bad = [dict(row) for row in rows]
            bad[0][key] = str(int(bad[0][key]) + 1)
            with self.assertRaises(ValueError):
                validate_banks(bad, expected)
        with self.assertRaises(ValueError):
            validate_banks(rows[:-1], expected)
