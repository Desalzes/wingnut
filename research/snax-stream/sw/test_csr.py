"""Offline accepted CSR streams with independent synthetic edge schedules."""

from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

import csr


def fixture(mode, done=75):
    acc = dict(mode=mode, mode_we=36, start=37, done=done, last_edge=120)
    rows = ["Q 9 974 0 00000000", "R 10 00000000", "Q 14 971 0 00000000", "R 14 00000000",
            "Q 20 960 1 10004100", "Q 23 961 1 00000000", "Q 24 962 1 00000008",
            "Q 25 963 1 00000840", "Q 28 964 1 00000008", "Q 29 965 1 10008300",
            "Q 31 966 1 00000000", "Q 32 967 1 00000008", "Q 33 968 1 00000100",
            "Q 35 969 1 00000008", f"Q 36 973 1 {mode:08x}", "Q 37 970 1 00000001"]
    for edge in (50, 62, 74, 86):
        value = (9 if mode else 1) + 2*(edge >= done)
        rows += [f"Q {edge} 974 0 00000000", f"R {edge+1} {value:08x}"]
        if edge >= done:
            break
    rows += ["Q 96 971 0 00000000", "R 96 00000000", "END 120"]
    return rows, acc, [5, 8, 104]


class CSR(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "wn_csr.trace"

    def read(self, rows, acc, markers, mode=0, ending="\n"):
        self.path.write_bytes(("\n".join(rows) + ending).encode())
        return csr.check(self.path, mode, acc, markers)

    def test_request_time_not_response_time(self):
        for mode in (0, 1):
            for done, count, last in [(50, 1, 50), (74, 3, 74), (75, 4, 86)]:
                result = self.read(*fixture(mode, done), mode)
                self.assertEqual(result["polls"], count)
                self.assertEqual(result["done_poll"], last)
                self.assertEqual(result["responses"], count+3)
                self.assertEqual(result["requests"], count+15)
                self.assertEqual(result["sha256"], sha256(self.path.read_bytes()).hexdigest())

    def test_missing_or_duplicate_events(self):
        rows, acc, markers = fixture(0)
        for i in range(len(rows)):
            for n in (0, 2):
                with self.subTest(i=i, n=n), self.assertRaises(ValueError):
                    self.read(rows[:i] + [rows[i]]*n + rows[i+1:], acc, markers)
        for ending in ["", "\r\n", "\n\n", "\nQ 122 970 1 00000001\n"]:
            with self.subTest(ending=ending), self.assertRaises(ValueError):
                self.read(rows, acc, markers, ending=ending)

    def test_bad_values_edges_and_order(self):
        rows, acc, markers = fixture(0)
        changes = [
            (0, "Q 10 974 0 00000000"), (1, "R 11 00000000"), (1, "R 10 00000002"),
            (2, "Q 14 971 0 00000001"), (3, "R 17 00000000"), (3, "R 14 00000001"),
            (4, "Q 20 960 1 10004108"), (5, "Q 23 961 1 00000001"), (6, rows[8]),
            (7, "Q 25 963 1 0000083f"), (9, "Q 29 965 0 10008300"),
            (11, "Q 32 967 1 00000001"), (12, "Q 33 968 1 00000101"),
            (14, "Q 36 973 1 00000001"), (15, "Q 37 970 1 00000000"),
            (16, "Q 38 974 0 00000000"), (17, "R 51 00000000"), (17, "R 51 00000009"),
            (18, "Q 062 974 0 00000000"), (19, "R 63 00000005"), (19, "R 63 00000011"),
            (21, "R 75 00000003"), (23, "R 87 00000001"), (23, "R 87 0000000x"),
            (23, "R 87 3"), (24, "Q 96 974 0 00000000"), (25, "R 96 00000001"),
            (26, "END 119"),
        ]
        for i, row in changes:
            self.assertNotEqual(rows[i], row)
            with self.subTest(change=row), self.assertRaises(ValueError):
                self.read(rows[:i] + [row] + rows[i+1:], acc, markers)
        for gap in (8, 9, 10):
            short = [f"Q {50+gap} 974 0 00000000", f"R {51+gap} 00000001"]
            with self.subTest(gap=gap), self.assertRaises(ValueError):
                self.read(rows[:18] + short + rows[20:], acc, markers)
        for extra in [["Q 56 974 0 00000000", "R 57 00000001"],
                      ["Q 59 971 0 00000000", "R 59 00000000"]]:
            with self.assertRaises(ValueError):
                self.read(rows[:18] + extra + rows[18:], acc, markers)

    def test_cross_trace_disagreement(self):
        rows, acc, markers = fixture(1)
        for edit in [dict(mode=0), dict(mode=True), dict(mode_we=35), dict(start=38),
                     dict(done=74), dict(done=87), dict(last_edge=121), dict(last_edge=5000001)]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.read(rows, dict(acc, **edit), markers, 1)
        for bad in [[5, 10], [10, 10, 104], [5, 11, 104], [5, 8, 101], [5, 8, 120], [True, 8, 104]]:
            with self.subTest(markers=bad), self.assertRaises(ValueError):
                self.read(rows, acc, bad, 1)
        for bad in [True, 0, 2, 1.0]:
            with self.subTest(mode=bad), self.assertRaises(ValueError):
                self.read(rows, acc, markers, bad)
