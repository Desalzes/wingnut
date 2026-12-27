"""Check positive and corrupted iDMA events using a real stock capture."""

import os
from pathlib import Path
import unittest

import dma
import harts


@unittest.skipUnless(os.getenv("AXPY_CAPTURES") and os.getenv("AXPY_MATRIX"),
                     "set AXPY_CAPTURES and AXPY_MATRIX")
class DmaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(os.environ["AXPY_CAPTURES"]) / "stock-t512-opt-b2-r1"
        timings = harts.analyze(path, Path(os.environ["AXPY_MATRIX"]) / "t512-opt-b2")
        cls.start, cls.stop = timings["start_ps"], timings["stop_ps"]
        cls.log = (path / dma.FILE).read_text()

    def test_complete(self):
        result = dma.account(self.log.splitlines(), self.start, self.stop, 512)
        self.assertEqual((result["requests"], result["payload_bytes"]), (16, 61480))
        self.assertLess(result["last_response_ps"], self.stop)

    def test_wrong_length_width_or_clock(self):
        for log in (self.log.replace("'req_length': 0x28,", "'req_length': 0x30,"),
                    self.log.replace("0x200,", "0x80,", 1),
                    self.log.replace("0xffffffffffffffff", "0x7fffffffffffffff"),
                    self.log + self.log):
            with self.assertRaises(ValueError):
                dma.account(log.splitlines(), self.start, self.stop, 512)

    def test_truncated(self):
        with self.assertRaises(ValueError):
            dma.account(self.log.splitlines()[:-1], self.start, self.stop, 512)
