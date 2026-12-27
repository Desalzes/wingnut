"""Lightweight grid, vector and IPC checks without a hardware toolchain."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from grid import cases, check_model, PHASES, PROTOCOL, reference, verify_vectors
from simulate import run


class GridTests(unittest.TestCase):
    def test_diagnostic_build_excluded_from_registered_grid(self):
        with tempfile.TemporaryDirectory() as path:
            folder = Path(path)
            binary = folder / "model"
            binary.write_bytes(b"test")
            (folder / "tb_memory_axi.sv").write_bytes(b"overlay")
            model = dict(depth=32, revision=PROTOCOL["source"],
                         binary_sha256=hashlib.sha256(b"test").hexdigest(),
                         overlay_sha256=hashlib.sha256(b"overlay").hexdigest())
            record = folder / "model.json"
            record.write_text(json.dumps(model))
            self.assertEqual(check_model(binary, "matrix"), model["binary_sha256"])
            with self.assertRaises(ValueError):
                check_model(binary, "control")
            record.write_text(json.dumps(dict(model, observer_sha256="diagnostic")))
            with self.assertRaises(ValueError):
                check_model(binary, "matrix")

    def test_registered_grid(self):
        groups = [list(cases(key)) for key in PHASES]
        self.assertEqual([len(group) for group in groups], [8, 8, 120])
        self.assertEqual(len({case.name for group in groups for case in group}), 136)
        self.assertEqual({(case.gap, case.latency) for case in groups[2]},
                         {(1, 1), (4, 1), (16, 1), (4, 8), (4, 32)})
        self.assertEqual({case.depth for case in groups[2]}, {32})
        self.assertEqual({case.depth for case in groups[1]}, {1})
        with self.assertRaises(ValueError):
            list(cases("unknown"))

    def test_bit_error_swapped_inputs_and_truncation(self):
        vectors = reference()
        self.assertEqual(hashlib.sha256(vectors["z"]).hexdigest(),
                         "e76e6953dbebef7e8de159d3070fdc711ffa0baea1b912426a436fd9c3c70bf7")
        z = vectors["z"]
        with tempfile.TemporaryDirectory() as path:
            folder = Path(path)
            for key, data in vectors.items():
                (folder / f"{key}.bin").write_bytes(data)
            hashes = {k: hashlib.sha256(v).hexdigest() for k, v in vectors.items()}
            (folder / "completed.json").write_text(json.dumps(hashes))
            self.assertEqual(verify_vectors(folder), hashes)
            for key, changed in [("z", z[:-1] + bytes([z[-1] ^ 1])),
                                 ("z", z[:-1]), ("x", vectors["y"])]:
                with self.subTest(key=key, size=len(changed)):
                    (folder / f"{key}.bin").write_bytes(changed)
                    with self.assertRaisesRegex(ValueError, "Incorrect " + key):
                        verify_vectors(folder)
                    (folder / f"{key}.bin").write_bytes(vectors[key])
            (folder / "completed.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "completion"):
                verify_vectors(folder)

    def test_ipc_short_read_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as path:
            folder = Path(path)
            (folder / "axpy.elf").write_bytes(b"test")
            manifest = {"n": 2560, "symbols": {"x": 128},
                        "sha256": {"axpy.elf": hashlib.sha256(b"test").hexdigest()}}
            (folder / "manifest.json").write_text(json.dumps(manifest))
            fake = folder / "simulator"
            fake.write_text("""#!/usr/bin/env python3
import struct
import sys
_, tx, rx = sys.argv[2].split(",")
with open(tx, "rb") as receive, open(rx, "wb", buffering=0) as send:
    assert struct.unpack("<QQQ", receive.read(24)) == (2, 0, 0)
    send.write(bytes(4))
    assert struct.unpack("<QQQ", receive.read(24)) == (0, 128, 20480)
    send.write(bytes(20479))
""")
            fake.chmod(0o700)
            out = folder / "out"
            with self.assertRaisesRegex(RuntimeError, "Truncated x"):
                run(fake, folder, out, stock=True)
            self.assertFalse((out / "completed.json").exists())
            with self.assertRaises(FileExistsError):
                run(fake, folder, out, stock=True)
            with self.assertRaises(ValueError):
                run(fake, folder, folder / "bad", gap=4, stock=True)
