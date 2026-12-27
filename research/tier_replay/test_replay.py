import json
import subprocess
import sys
import tempfile
import unittest
from collections import OrderedDict
from pathlib import Path

from replay import read_block, replay, routes


class FakeDevice:
    def __init__(self):
        self.cache = OrderedDict()

    def stage(self, key, buf):
        assert buf[:] == bytes([key]) * 4096
        self.cache.clear()
        self.cache[key] = True


class ReplayTests(unittest.TestCase):
    def run_trace(self, trace, predict=True, device=None):
        with tempfile.TemporaryFile() as f:
            for i in range(8):
                f.write(bytes([i]) * 4096)
            f.flush()
            r = replay(f.fileno(), trace, 4096, 2, predict, 0, device)
        self.assertEqual(r["speculative_reads"], r["useful"] + r["wasted"])
        self.assertEqual(len(trace), sum(r[k] for k in
                         ("gpu_hits", "ram_hits", "demand_reads", "useful")))
        self.assertEqual(r["file_bytes"], 4096 * (r["demand_reads"] + r["speculative_reads"]))
        return r

    def test_eviction(self):
        r = self.run_trace([0, 1, 0, 2, 1], False)
        self.assertEqual(r["demand_reads"], 4)
        self.assertEqual(r["ram_hits"], 1)

    def test_learn_and_drain(self):
        r = self.run_trace([0, 1, 2] * 4)
        self.assertEqual(r["useful"], 5)
        self.assertEqual(r["wasted"], 1)

    def test_wrong_prediction(self):
        r = self.run_trace([0, 1, 2, 0, 1, 2, 0, 3])
        self.assertEqual(r["wasted"], 1)
        self.assertEqual(r["demand_reads"], 8)

    def test_device_bytes(self):
        r = self.run_trace([0, 0, 1, 0, 2, 1, 3, 0], device=FakeDevice())
        self.assertEqual(r["gpu_hits"], 1)
        self.assertEqual(r["h2d_bytes"], 7 * 4096)

    def test_regimes(self):
        for name in ("cycle", "shift", "hot", "uniform"):
            trace = list(routes(name, 8, 120, 42))
            self.assertEqual(trace, list(routes(name, 8, 120, 42)))
            self.run_trace(trace, device=FakeDevice())

    def test_short_read(self):
        with tempfile.TemporaryFile() as f:
            with self.assertRaises(IOError):
                read_block(f.fileno(), 0, 4096)

    def test_local_trace_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ids.json"
            path.write_text("[0,1,2,0,1]")
            cmd = [sys.executable, str(Path(__file__).with_name("replay.py")),
                   "--trace", str(path), "--dir", d, "--blocks", "4",
                   "--ram-slots", "2", "--trials", "2", "--delay-us", "0"]
            result = json.loads(subprocess.check_output(cmd))
            self.assertEqual([r["policy"] for r in result["runs"]],
                             ["lru", "predict", "predict", "lru"])
            self.assertEqual(list(Path(d).iterdir()), [path])
            path.write_text("[-1]")
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
