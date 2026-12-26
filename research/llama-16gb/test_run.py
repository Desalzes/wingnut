import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run


def rows(n):
    return [dict(devices="CUDA0", n_gpu_layers=n, n_threads=6, build_commit="abc123",
                 model_size=10, model_type="fixture", n_prompt=p, n_gen=g,
                 samples_ts=[10, 11, 13, 15, 20]) for p, g in [(512, 0), (0, 128)]]


class Trials(unittest.TestCase):
    def test_invalid(self):
        for change in (dict(devices="CPU"), dict(samples_ts=[0]*5), dict(n_gpu_layers=4),
                       dict(n_prompt=0, n_gen=128), dict(build_commit="other"),
                       dict(samples_ts=[float("inf")]*5), dict(samples_ts=[1])):
            data = rows(8)
            data[0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                run.parse(json.dumps(data), 8, 6)

    def test_campaign(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            smi = root / "nvidia-smi"
            smi.write_text("#!/bin/sh\necho 'GPU-mock, RTX fixture, 123, 16384, 15000'\n")
            smi.chmod(0o700)
            bench = root / "bench"
            bench.write_text("#!/usr/bin/env python3\nimport os, sys\n"
                             "assert os.environ['CUDA_VISIBLE_DEVICES']=='GPU-mock'\n"
                             f"print({{8: {json.dumps(rows(8))!r}, 99: {json.dumps(rows(99))!r}}}"
                             "[int(sys.argv[-1])])\n")
            bench.chmod(0o700)
            model = root / "test.gguf"
            model.write_bytes(b"GGUFmock")
            out = root / "result"
            argv = ["run.py", "--model", str(model), "--bench", str(bench), "--out", str(out)]
            with patch.dict(os.environ, PATH=tmp + ":" + os.environ["PATH"]), patch.object(sys, "argv", argv):
                run.main()
                summary = json.loads((out / "summary.json").read_text())
                self.assertEqual(len(summary), 4)
                self.assertEqual(summary["ngl99_tg128"]["median_tps"], 13)
                self.assertEqual(summary["ngl8_pp512"]["n"], 10)
                manifest = json.loads((out / "manifest.json").read_text())
                self.assertEqual([c[-1] for c in manifest["argv"]], ["8", "99", "99", "8"])
                with self.assertRaises(FileExistsError):
                    run.main()
