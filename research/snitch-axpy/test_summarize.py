"""Test the registered grid and failure rules using synthetic timing data."""

import copy
import hashlib
import unittest

from grid import PHASES, cases
from summarize import COUNTS, EXPECTED_OUTPUT, PORT_FIELDS, compare_replay, decision, summarize


def fixture():
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    rows = []
    for phase in PHASES:
        for c in cases(phase):
            cycles = 9000 if c.kernel == "opt" else 10000
            if c.gap == 16:
                cycles += 10000
            row = dict.fromkeys(COUNTS, 0)
            row.update(name=c.name, model=digest(c.phase), elf=digest(c.variant),
                       traces=digest(c.variant), wide="" if phase == "stock" else digest("wide"),
                       output=EXPECTED_OUTPUT, start_ps=2000, stop_ps=2000 + cycles*1000,
                       cycles=cycles, min_compute=500, max_compute=510, dma_in=1500, dma_out=1000,
                       fpu_fmas=2560, frep=(8*2560//c.tile if c.kernel == "opt" else 0),
                       dma_requests=1 + 3*(2560//c.tile), dma_payload=61480)
            row.update(dict.fromkeys(PORT_FIELDS, "") if phase == "stock" else dict(
                       vector_bytes=61440, other_bytes=128, text_reads=64,
                       job_other_bytes=64, job_text_reads=0, wide_wait=0, vector_wait=0))
            rows.append(row)
    return rows


class SummaryTests(unittest.TestCase):
    def test_compare_independent_builds(self):
        original = fixture()
        rebuilt = copy.deepcopy(original[::-1])
        for row in rebuilt:
            row["model"] = hashlib.sha256(row["model"].encode()).hexdigest()
            row["elf"] = hashlib.sha256(row["elf"].encode()).hexdigest()
        self.assertEqual(compare_replay(rebuilt, original), summarize(original))
        with self.assertRaisesRegex(ValueError, "observation"):
            compare_replay(rebuilt, original[1:])

    def test_compare_detects_drift_outside_primary(self):
        rows = fixture()
        for row in rows:
            if row["name"].startswith("g16-l1-t128-opt-b1-"):
                row["dma_write_wait"] += 1
        self.assertEqual(summarize(rows), summarize(fixture()))
        with self.assertRaisesRegex(ValueError, "g16-l1-t128-opt-b1-.*dma_write_wait"):
            compare_replay(rows, fixture())

    def test_primary_boundary(self):
        self.assertEqual(decision([100, 100], [90, 90]), "SUPPORTED_IN_TIER")
        self.assertEqual(decision([100, 100], [91, 91]), "FALSIFIED")
        for times in ([91], [90, 91], [0, 0], [0.5, 0.5], [True, True]):
            with self.assertRaises(ValueError):
                decision([100, 100], times)

    def test_wrong_point_cannot_win(self):
        rows = fixture()
        self.assertEqual(summarize(rows)["outcome"], "SUPPORTED_IN_TIER")
        for row in rows:
            if row["name"].startswith("g4-l1-t512-opt-b2-"):
                row.update(cycles=9001, stop_ps=9003000)
        report = summarize(rows)
        self.assertEqual(report["outcome"], "FALSIFIED")
        self.assertEqual(report["opt_cycles"], [9001, 9001])

    def test_inventory(self):
        rows = fixture()
        for changed in (rows[1:], rows[:-1] + [rows[0]], rows + [rows[0]]):
            with self.assertRaisesRegex(ValueError, "observation"):
                summarize(changed)

    def test_impossible_bus_timing(self):
        rows = fixture()
        for row in rows:
            if row["name"].startswith("g16-l1-t128-opt-b1-"):
                row.update(cycles=15361, stop_ps=15363000)
        with self.assertRaisesRegex(ValueError, "required transfers"):
            summarize(rows)

    def test_corruption(self):
        rows = fixture()
        for key, value in (("output", "e"*64), ("wide", "b"*64), ("model", "c"*64),
                           ("elf", "a"*64), ("stop_ps", 0), ("frep", 0),
                           ("traces", "d"*64), ("dma_requests", 100),
                           ("vector_bytes", 61441), ("vector_wait", -1)):
            with self.subTest(key=key):
                bad = copy.deepcopy(rows)
                bad[-1][key] = value
                with self.assertRaises(ValueError):
                    summarize(bad)

    def test_stock_bridge(self):
        rows = fixture()
        for row in rows:
            if row["name"].startswith("control-t512-fma-b2-"):
                row["traces"] = "0"*64
        with self.assertRaisesRegex(ValueError, "diverges"):
            summarize(rows)
