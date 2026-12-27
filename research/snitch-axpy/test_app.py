"""Source-only checks plus optional reinspection of the twelve generated ELFs."""

import hashlib
import itertools
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest

import app


class BuildTests(unittest.TestCase):
    def test_distinct_exact_fixture(self):
        self.assertEqual(len(app.X), 2560)
        self.assertEqual(len(set(app.Z)), 2560)
        self.assertNotIn(0, app.Z)
        for x, y, z in zip(app.X, app.Y, app.Z, strict=True):
            self.assertEqual(1.5*x + y, z)
            self.assertNotEqual(1.5*y + x, z)
        expected = "e76e6953dbebef7e8de159d3070fdc711ffa0baea1b912426a436fd9c3c70bf7"
        self.assertEqual(hashlib.sha256(struct.pack("<2560d", *app.Z)).hexdigest(), expected)

    def test_only_switch_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)
            header = src / app.SRC / "axpy.h"
            header.parent.mkdir(parents=True)
            header.write_text("#define DOUBLE_BUFFER 1\n// kernel unchanged\n")
            for buffers in (1, 2):
                out = src / f"case{buffers}"
                out.mkdir()
                app.overlay(src, out, 128, "opt", buffers)
                self.assertEqual((out / "axpy.h").read_text(),
                                 f"#define DOUBLE_BUFFER {buffers-1}\n// kernel unchanged\n")
            header.write_text("#define DOUBLE_BUFFER 0\n")
            with self.assertRaisesRegex(ValueError, "switch"):
                app.overlay(src, src, 128, "opt", 1)

    def test_invalid_variants(self):
        for case in ((0, "fma", 1), (129, "fma", 1), (256, "naive", 1), (512, "opt", 3)):
            with self.subTest(case=case), self.assertRaises(ValueError):
                app.overlay(None, None, *case)

    def test_reject_fallback_or_streaming_baseline(self):
        app.check_kernel("fmadd.d", "fma")
        for body, name in [("fmadd.d", "opt"), ("frep.o fmadd.d", "fma"), ("", "fma")]:
            with self.subTest(name=name, body=body), self.assertRaises(ValueError):
                app.check_kernel(body, name)

    @unittest.skipUnless(os.getenv("AXPY_MATRIX"), "set AXPY_MATRIX to audit built ELFs")
    def test_built_matrix(self):
        root = Path(os.environ["AXPY_MATRIX"])
        placements = set()
        for tile, kernel, buffers in itertools.product((128, 256, 512), ("fma", "opt"), (1, 2)):
            out = root / f"t{tile}-{kernel}-b{buffers}"
            manifest = json.loads((out / "manifest.json").read_text())
            for name, digest in manifest["sha256"].items():
                self.assertEqual(app.digest(out / name), digest)
            symbols = app.inspect_elf(out, tile, kernel, buffers)
            self.assertEqual(symbols, manifest["symbols"])
            placements.add(tuple(symbols[k] for k in ("x", "y", "z", "args")))
        self.assertEqual(len(placements), 1)
        for wrong in ((256, "fma", 1), (128, "fma", 2), (128, "opt", 1)):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                app.inspect_elf(root / "t128-fma-b1", *wrong)


if __name__ == "__main__":
    unittest.main()
