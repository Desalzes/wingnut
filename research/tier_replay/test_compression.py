import json
import random
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from compression import encode, trial
from timing import paired


class CacheTests(unittest.TestCase):
    def test_roundtrip_under_budget(self):
        rng = random.Random(2)
        blocks = [bytes(4096), bytes(3900) + rng.randbytes(196), bytes(4096)]
        checks = list(map(zlib.crc32, blocks))
        with tempfile.TemporaryFile() as f:
            f.write(b"".join(blocks))
            f.flush()
            for codec in ("zero", "zlib"):
                for adaptive in (False, True):
                    r = trial(f.fileno(), [0, 1, 2] * 3, 4096, 4096, adaptive, checks, codec)
                    self.assertLessEqual(r["peak_payload"], 4096)
                    self.assertEqual(r["file_bytes"], (3 if adaptive else 9) * 4096)
                    self.assertEqual(r["decodes"], 6 if adaptive else 0)
                with self.assertRaises(IOError):
                    trial(f.fileno(), [0], 4096, 4096, True, [0], codec)

    def test_reject_dense(self):
        data = random.Random(42).randbytes(16384)
        for codec in ("zero", "zlib"):
            self.assertIs(encode(data, codec), data)

    def test_file_is_unchanged_and_path_omitted(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sample.bin"
            original = bytes(16384)
            path.write_bytes(original)
            cmd = [sys.executable, str(Path(__file__).with_name("compression.py")),
                   "--file", str(path), "--blocks", "4", "--slots", "1", "--kib", "4",
                   "--codec", "zero", "--trials", "2"]
            out = subprocess.check_output(cmd, text=True)
            self.assertNotIn(str(path), out)
            self.assertGreater(json.loads(out)["local"]["saved_bytes_per_trial"], 0)
            self.assertEqual(path.read_bytes(), original)
            path.write_bytes(b"short")
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_pair_flags(self):
        result = paired([(1, 2), (2, 1)], False)
        self.assertEqual(result["paired_median"], 1.25)
        self.assertEqual(result["wins"], 1)
        self.assertEqual(set(result["flags"]), {"few_pairs", "mixed_or_tied",
                                                "no_policy_activity", "wide_spread"})
