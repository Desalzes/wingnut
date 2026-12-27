"""Offline controls only. No SNAX toolchain or RTL is invoked."""

from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from random import Random
import subprocess
from tempfile import TemporaryDirectory
import unittest

import overlay


HERE = Path(__file__).resolve().parent


def csr_map():
    names = []
    for port in ("READER_0", "WRITER_0"):
        names += [f"BASE_PTR_{port}_LOW", f"BASE_PTR_{port}_HIGH",
                  f"S_STRIDE_{port}_0", f"T_BOUND_{port}_0", f"T_STRIDE_{port}_0"]
    names += ["STREAMER_START_CSR", "STREAMER_BUSY_CSR", "STREAMER_PERFORMANCE_COUNTER_CSR"]
    return "".join(f"#define {name} {address}\n" for address, name in enumerate(names, 960))


class Software(unittest.TestCase):
    def test_install_once(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                overlay.apply(root)
            apps = root / "target/snitch_cluster/sw/apps"
            apps.mkdir(parents=True)
            (apps / "common.mk").touch()
            installed = overlay.apply(root)
            self.assertEqual(installed, apps / "wingnut-stream")
            self.assertEqual({p.name for p in installed.iterdir()},
                             {"Makefile", "wingnut-stream.c", "pack.h", "control.h"})
            for path in installed.iterdir():
                self.assertEqual(path.read_bytes(), (HERE / path.name).read_bytes())
            with self.assertRaises(FileExistsError):
                overlay.apply(root)

    def test_pack_and_controls(self):
        protocol = json.loads((HERE.parent / "protocol.json").read_text())
        rng = Random(protocol["fixture_seed"])
        x = bytes(rng.randrange(-128, 128) & 255 for _ in range(256))
        legal = [sum((v % 3) << (2*i) for i, v in enumerate(group))
                 for group in product((-1, 0, 1), repeat=4)]
        weights = bytearray(rng.choice(legal) for _ in range(16384))
        for i, byte in enumerate(legal):
            weights[64*i] = byte
        with TemporaryDirectory() as tmp:
            exe = Path(tmp) / "check"
            header = Path(tmp) / "streamer_csr_addr_map.h"
            header.write_text(csr_map())
            cc = ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O3", "-I", tmp,
                  HERE / "test_contract.c"]
            subprocess.run([*cc, "-o", exe], check=True)
            packed = subprocess.check_output([exe], input=weights + x)
            for key, data in (("weights", weights), ("x", x), ("packed", packed)):
                self.assertEqual(sha256(data).hexdigest(), protocol["layout"][key]["sha256"])
            header.write_text(csr_map().replace("START_CSR 970", "START_CSR 975"))
            rejected = subprocess.run([*cc, "-fsyntax-only"], capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn(b"wrong streamer map", rejected.stderr)


if __name__ == "__main__":
    unittest.main()
