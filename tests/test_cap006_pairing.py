"""CLI controls for EPFL registration. All scores and digests here are synthetic."""

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from wingnut_bench import holdout_gate as gate


class TestEpflPairing(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {
                "capsule_id": capsule,
                "offset": offset,
                "baseline_submission_sha256": "base",
                "candidate_submission_sha256": "trial" if capsule == "CAP-006" else "base",
                "status": "VERIFIED_IMPROVEMENT" if capsule == "CAP-006" else "MATCHES_BASELINE",
            }
            for capsule in ("CAP-002", "CAP-003", "CAP-006") for offset in (1, 77)
        ]
        self.public = {
            "containment": {"enforced": True},
            "submission_sha256": "trial",
            "status": "VERIFIED_IMPROVEMENT",
        }

    def run_cli(self, rows, offsets=(1, 77)):
        argv = ["holdout_gate", "--base-ref", "base", "--offsets", *map(str, offsets)]
        with (
            patch.object(sys, "argv", argv),
            patch.object(gate, "compare_holdouts", return_value=rows),
            patch.object(gate, "evaluate_capsule", return_value=self.public) as public,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as err,
        ):
            code = gate.main()
        return code, err.getvalue(), public.call_count

    def test_complete_win_and_unchanged_baseline(self):
        self.assertEqual(self.run_cli(self.rows), (0, "", 1))
        for row in self.rows[-2:]:
            row.update(candidate_submission_sha256="base", status="MATCHES_BASELINE")
        self.assertEqual(self.run_cli(self.rows), (0, "", 0))
        self.rows[-1]["status"] = "VERIFIED_IMPROVEMENT"
        self.assertEqual(self.run_cli(self.rows)[0], 1)

    def test_absent_duplicate_and_substituted_offsets_fail(self):
        for rows in ([], self.rows[:-1], self.rows[:-1] + [self.rows[-2]], self.rows + self.rows):
            with self.subTest(count=len(rows)):
                self.assertEqual(self.run_cli(rows)[0], 1)
        one = [row for row in self.rows if row["offset"] == 1]
        self.assertEqual(self.run_cli(one, (1,))[0], 1)
        self.assertEqual(self.run_cli(one, (1, 1))[0], 1)
        substitute = [dict(row, offset=23 if row["offset"] == 77 else 1) for row in self.rows]
        self.assertEqual(self.run_cli(substitute, (1, 23))[0], 1)

    def test_no_offset_can_tie_or_regress(self):
        for i in (-1, -2):
            for status in ("MATCHES_BASELINE", "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD", "REGRESSION_VS_BASELINE"):
                with self.subTest(row=i, status=status):
                    rows = self.rows.copy()
                    rows[i] = dict(rows[i], status=status)
                    self.assertEqual(self.run_cli(rows)[0], 1)

    def test_public_result_must_be_contained_winning_and_same_source(self):
        for field, value in (
            ("containment", {"enforced": False}),
            ("submission_sha256", "other"),
            ("status", "MATCHES_CHAMPION_BASELINE"),
            ("status", "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD"),
        ):
            with self.subTest(field=field, value=value), patch.dict(self.public, {field: value}):
                self.assertEqual(self.run_cli(self.rows)[0], 1)

    def test_paired_sources_cannot_change(self):
        for field in ("candidate_submission_sha256", "baseline_submission_sha256"):
            rows = self.rows.copy()
            rows[-1] = dict(rows[-1], **{field: "other"})
            self.assertEqual(self.run_cli(rows)[0], 1)
