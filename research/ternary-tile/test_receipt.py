"""The portable negative record is part of EXP-068's public result."""
from copy import deepcopy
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

    def test_provenance_and_other_controls(self):
        for edit in (lambda r: r.pop("receipt_id"),
                     lambda r: r.pop("timestamp_utc"), lambda r: r.pop("git_commit"),
                     lambda r: r["matched_baseline"].pop("workload_id"),
                     lambda r: r["environment"].pop("platform"),
                     lambda r: r["environment"]["toolchain"].pop("iverilog"),
                     lambda r: r["negative_controls"].pop(),
                     lambda r: r["negative_controls"][2].update(name=r["negative_controls"][1]["name"])):
            receipt = collect.load(verify.RECEIPT)
            edit(receipt)
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, "receipt changed"):
                verify.validate(receipt)

    def test_only_local_logs_and_derived_record_may_differ(self):
        reference = verify.report.read_tables(verify.EVIDENCE)
        replay = deepcopy(reference)
        replay[1]["tree"]["sha256"]["synth.json"] = "b"*64
        for row in replay[2]["corners"]:
            row["sha256"]["route.log"] = "a"*64
            row["synth_sha256"]["synth.log"] = "c"*64
        replay[2]["corners"].reverse()
        self.assertEqual(verify.verify_replay(replay, reference)["outcome"], "FALSIFIED")
        for section, filename in (("sha256", "report.json"), ("sha256", "routed.json"),
                                  ("synth_sha256", "mapped.json"), ("sha256", "design.config")):
            bad = deepcopy(replay)
            for row in bad[2]["corners"]:
                row[section][filename] = "d"*64
            with self.subTest(filename=filename), self.assertRaisesRegex(ValueError, "placement products"):
                verify.verify_replay(bad, reference)

    def test_inconsistent_counts(self):
        reference = verify.report.read_tables(verify.EVIDENCE)
        for edit in (lambda t: t[2]["corners"][1]["packed"].update(DP16KD=False),
                     lambda t: [r["mapped"].update(CCU2C=0) for r in t[2]["corners"]],
                     lambda t: t[0]["table"]["frames"][2].update(input_wait=0, cycles=3198)):
            bad = deepcopy(reference)
            edit(bad)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                verify.verify_replay(bad, reference)
