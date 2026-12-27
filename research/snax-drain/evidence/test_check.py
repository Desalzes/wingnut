"""Mutate a decoded report so rejection cannot rely on its file digest."""

import json
import unittest

from check import HERE, check


class PortableEvidence(unittest.TestCase):
    def setUp(self):
        self.report = json.loads((HERE/"verified.json").read_bytes())

    def test_decision_and_minimum_quiet(self):
        result = check(self.report)
        self.assertEqual(result["quiet_edges"], 85)
        self.assertEqual(result["outcome"], "FALSIFIED")
        self.assertEqual([(p["demand"],p["stream"]) for p in result["primary"]],
                         [(116128,116062), (116128,116062)])

    def test_missing_trace(self):
        del self.report["jobs"]["trace-16-1"]
        with self.assertRaisesRegex(ValueError, "job set"):
            check(self.report)

    def test_deleted_prefix(self):
        del self.report["historical"]["gap-4-0-1"]
        with self.assertRaisesRegex(ValueError, "historical digests"):
            check(self.report)

    def test_wrong_bank(self):
        self.report["shutdown"]["gap-4-0-1"]["runtime"]["post_poll_returns"][0][1] = 26
        with self.assertRaisesRegex(ValueError, "bank 25"):
            check(self.report)

    def test_unobserved_tail(self):
        row = self.report["shutdown"]["illegal"]
        row["last"]["wn_banks"] = row["end"] - 15
        with self.assertRaisesRegex(ValueError, "late activity"):
            check(self.report)

    def test_short_interval(self):
        self.report["shutdown"]["trace-0-1"]["end"] -= 1
        with self.assertRaisesRegex(ValueError, "observation interval"):
            check(self.report)

    def test_early_tag(self):
        out = self.report["observations"][7]["outbound"]
        out["tag"] = out["last_commit"]
        with self.assertRaisesRegex(ValueError, "retirement"):
            check(self.report)

    def test_uncharged_work(self):
        self.report["observations"][5]["phases"]["conversion"] -= 1
        with self.assertRaisesRegex(ValueError, "phase sum"):
            check(self.report)

    def test_repeated_first_result(self):
        self.report["cycles"][5]["rep"] = 1
        with self.assertRaisesRegex(ValueError, "pairing"):
            check(self.report)

    def test_wrong_decision(self):
        self.report["outcome"] = "SUPPORTED_IN_TIER"
        with self.assertRaisesRegex(ValueError, "decision"):
            check(self.report)
