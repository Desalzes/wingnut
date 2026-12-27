"""Boundary checks for the CAP-006 binary AIGER reader."""

import tempfile
import unittest
from pathlib import Path

from wingnut_bench.epfl_aiger import eval_aig_truth_tables, load_binary_aig


class TestBinaryAiger(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "graph.aig"

    def parse(self, data):
        self.path.write_bytes(data)
        return load_binary_aig(self.path)

    def test_negative_header_counts_rejected(self):
        for counts in ("-1 -1 0 0 0", "0 -1 0 0 1", "0 0 -1 0 0", "0 0 0 -1 0", "0 1 0 0 -1"):
            with self.subTest(counts=counts), self.assertRaisesRegex(ValueError, "negative"):
                self.parse(f"aig {counts}\n".encode())

    def test_output_literal_outside_declared_graph_rejected(self):
        for literal in (-2, -1, 4, 5):
            with self.subTest(literal=literal), self.assertRaisesRegex(ValueError, "output literal"):
                self.parse(f"aig 1 1 0 1 0\n{literal}\n".encode())

    def test_truncated_delta_rejected(self):
        for data in (b"", b"\x80", b"\x02", b"\x02\x80"):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "Truncated"):
                self.parse(b"aig 2 1 0 1 1\n4\n" + data)

    def test_constant_outputs_without_inputs(self):
        graph = self.parse(b"aig 0 0 0 2 0\n0\n1\n")
        self.assertEqual(graph, (0, [], [0, 1]))
        self.assertEqual(eval_aig_truth_tables(*graph), [0, 1])

    def test_inverted_last_gate_is_valid_maximum_literal(self):
        graph = self.parse(b"aig 3 2 0 1 1\n7\n\x02\x02")
        self.assertEqual(graph, (2, [(4, 2)], [7]))
        self.assertEqual(eval_aig_truth_tables(*graph), [0b0111])
