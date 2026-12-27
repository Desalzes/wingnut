import random
import tempfile
import unittest
import zlib

from controller import run


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.file = tempfile.TemporaryFile()
        self.addCleanup(self.file.close)
        rng = random.Random(3)
        self.checks = []
        for i in range(64):
            n = 1024 if i < 32 else 4096
            block = bytes(4096 - n) + rng.randbytes(n)
            self.checks.append(zlib.crc32(block))
            self.file.write(block)
        self.file.flush()

    def replay(self, trace, slots=12, delay=0, auto=True):
        r = run(self.file.fileno(), self.checks, iter(trace), 4096, slots, delay, auto)
        self.assertLessEqual(r["peak_payload"], slots * 4096)
        self.assertEqual(r["reads"] + r["hits"], len(trace) + r["wasted"])
        return r

    def test_transition_and_backoff(self):
        trace = list(range(32)) * 6 + list(range(32, 64)) * 6 + [63] * 32
        row = self.replay(trace, delay=1)
        self.assertEqual([m for _, m in row["changes"]], ["zero", "raw", "predict", "raw"])
        self.assertEqual(row["changes"][-1][0], 385)
        self.assertEqual(row["wasted"], 1)
        self.assertGreater(row["useful"], 0)
        self.assertLess(row["reads"], self.replay(trace, auto=False)["reads"])

    def test_no_overlap_or_already_fits(self):
        self.assertEqual(self.replay(list(range(32, 64)) * 4)["changes"], [])
        self.assertEqual(self.replay(list(range(8)) * 10, delay=1)["changes"], [])

    def test_no_reuse_no_compression(self):
        self.assertEqual(self.replay(range(64))["changes"], [])

    def test_prefix_independence(self):
        prefix = list(range(32, 64)) * 4
        short = self.replay(prefix, delay=1)
        long = self.replay(prefix + [41] * 25, delay=1)
        self.assertEqual(short["changes"], [c for c in long["changes"] if c[0] <= len(prefix)])
        self.assertEqual(short["wasted"], 1)

    def test_randomized_capacity_and_integrity(self):
        for seed in range(20):
            rng = random.Random(seed)
            self.replay(rng.choices(range(64), k=160), slots=rng.randint(1, 64))
        self.checks[0] ^= 1
        with self.assertRaises(IOError):
            self.replay([0])
