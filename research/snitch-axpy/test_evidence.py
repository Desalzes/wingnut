"""Exercise independent consistency checks on the published AXPY observations."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest

from summarize import read
from verify import HERE, validate_banks, verify_receipt, verify_tables


class PublishedTables(unittest.TestCase):
    def test_measurement_set(self):
        folder = HERE / "evidence"
        result = verify_tables(folder)
        self.assertEqual(result["observations"], 136)
        verify_receipt(folder, result)

    def test_receipt_binds_complete_files_and_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "copy"
            shutil.copytree(HERE / "evidence", folder)
            result = verify_tables(folder)
            bad = dict(result, cycles_saved=-1)
            with self.assertRaisesRegex(ValueError, "counters"):
                verify_receipt(folder, bad)
            data = folder / "comparison.json"
            data.write_text(json.dumps(result))
            with self.assertRaisesRegex(ValueError, "Receipt mismatch"):
                verify_receipt(folder, result)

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
