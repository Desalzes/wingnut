"""The portable negative record is part of EXP-068's public result."""
import unittest

import collect
import verify


class ReceiptTests(unittest.TestCase):
    def test_record(self):
        self.assertEqual(verify.validate(collect.load(verify.RECEIPT))["outcome"], "FALSIFIED")

    def test_changed_evidence_or_decision(self):
        for edit in (lambda r: r["artifacts"].pop(),
                     lambda r: r["artifacts"][0].update(path="../file"),
                     lambda r: r["environment"]["toolchain"].update(amaranth="other"),
                     lambda r: r["matched_baseline"]["parameters"].update(seeds=[1]*5),
                     lambda r: r["negative_controls"][0].update(expected_failure_detected=False),
                     lambda r: r["metrics"]["candidate"].update(cycles=2370),
                     lambda r: r["metrics"]["comparison"]["secondary"].update(lut4=0),
                     lambda r: r["falsification_evaluation"].update(outcome="SUPPORTED_IN_TIER")):
            receipt = collect.load(verify.RECEIPT)
            edit(receipt)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                verify.validate(receipt)
