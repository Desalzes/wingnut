import json
import unittest

import record_check


class RecordTests(unittest.TestCase):
    def test_exact_published_record(self):
        self.assertEqual(record_check.validate(record_check.RECEIPT.read_bytes())["outcome"], "FALSIFIED")

    def test_reject_record_mutations(self):
        for mutate in (
            lambda r: r["artifacts"].pop(),
            lambda r: r["artifacts"][0].update(path="../payload"),
            lambda r: r["environment"]["toolchain"].pop("iverilog"),
            lambda r: r["negative_controls"][0].update(expected_failure_detected=False),
            lambda r: r["matched_baseline"]["parameters"].update(builds=1),
            lambda r: r["metrics"]["candidate"].update(comb=1000),
            lambda r: r["falsification_evaluation"].update(outcome="SUPPORTED_IN_TIER"),
        ):
            record = json.loads(record_check.RECEIPT.read_bytes())
            mutate(record)
            with self.subTest(mutate=mutate), self.assertRaisesRegex(ValueError, "receipt"):
                record_check.validate((json.dumps(record, sort_keys=True, indent=2) + "\n").encode())
