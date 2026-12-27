"""Offline controls. Set WN_RETIRE_ELF to exercise the real linked program."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest

import firmware


class InstallTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.work = Path(root.name)
        app = self.work / firmware.APP
        app.mkdir(parents=True)
        prior = Path(__file__).resolve().parents[1] / "snax-stream/sw"
        for name in ("Makefile", "wingnut-stream.c", "control.h", "pack.h"):
            shutil.copyfile(prior / name, app / name)
        self.source = app / "wingnut-stream.c"

    def test_only_the_two_waits_change(self):
        before = self.source.read_bytes().split(b"snrt_dma_wait_all();")
        self.assertEqual(firmware.install(self.work), self.source)
        after = self.source.read_bytes()
        self.assertEqual(sha256(after).hexdigest(),
                         "fd28c5a9e1f9abc47806ce37be25cdadd92f14201bfd5509a5d724d43af3e7d0")
        for span in before:
            self.assertIn(span, after)
        self.assertEqual(after.count(b'"t0", "t1", "memory"'), 2)
        with self.assertRaisesRegex(ValueError, "already installed"):
            firmware.install(self.work)
        self.assertEqual(self.source.read_bytes(), after)

    def test_drift_and_existing_build(self):
        before = self.source.read_bytes()
        self.source.write_bytes(before + b"\n")
        with self.assertRaisesRegex(ValueError, "source"):
            firmware.install(self.work)
        self.assertEqual(self.source.read_bytes(), before + b"\n")
        self.source.write_bytes(before)
        (self.source.parent / "build").mkdir()
        with self.assertRaisesRegex(ValueError, "freshly installed"):
            firmware.install(self.work)
        self.assertEqual(self.source.read_bytes(), before)

    def test_shared_source(self):
        (self.work / "other.c").hardlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "freshly installed"):
            firmware.install(self.work)


@unittest.skipUnless(os.environ.get("WN_RETIRE_ELF"), "supply WN_RETIRE_ELF for linked controls")
class LinkedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = Path(os.environ["WN_RETIRE_ELF"])
        cls.data = cls.path.read_bytes()
        cls.result = firmware.verify(cls.path)

    def test_reviewed_program(self):
        self.assertEqual(self.result["elf_sha256"], sha256(self.data).hexdigest())
        self.assertEqual(self.result["load_sha256"],
                         "77bebd85822186d25616452299b94035b1e6bd16c3623ac3396ad2c413ea4693")
        self.assertEqual(self.result["symbols"]["main"], [0x800001e0, 1176])
        self.assertEqual(self.result["sites"]["waits"], [
            dict(setup=0x800003e8, poll=0x800003ec, branch=0x800003f0, exit=0x800003f4, expected=3),
            dict(setup=0x8000060c, poll=0x80000610, branch=0x80000614, exit=0x80000618, expected=4),
        ])

    def reject_flip(self, offset, mask, reason):
        data = bytearray(self.data)
        word, = struct.unpack_from("<I", data, offset)
        struct.pack_into("<I", data, offset, word ^ mask)
        with self.assertRaisesRegex(ValueError, reason):
            firmware._inspect(data)

    def test_dependent_waits(self):
        for pc in (0x3ec, 0x610):
            for delta, bit, reason in (
                (-4, 20, "operand"), (0, 20, "selector"), (0, 7, "destination"),
                (4, 12, "dependent"), (4, 15, "dependent"), (4, 20, "dependent"),
                (4, 8, "branch target"), (4, 31, "branch target"),
                (8, 12, "fence"), (12, 20, "barrier"),
            ):
                with self.subTest(pc=hex(pc), delta=delta, bit=bit):
                    self.reject_flip(0x1000 + pc + delta, 1 << bit, reason)

    def test_load_and_instruction_drift(self):
        for offset, reason in (
            (52 + 16, "PT_LOAD layout"), (148 + 20, "TLS"), (0x1000, "content drift"),
            (0x3b20, "content drift"), (0x3e00, "content drift"),
            (0x1370, "marker immediate"), (0x1384, "host access"), (0x1640, "host access"),
            (0x1374, "DMA or CSR"),
        ):
            with self.subTest(offset=hex(offset)):
                self.reject_flip(offset, 1, reason)
        for cutoff in (10, 0x3e00, len(self.data)-1):
            with self.subTest(cutoff=cutoff), self.assertRaises(ValueError):
                firmware._inspect(self.data[:cutoff])

    def test_nonloaded_symbol_drift(self):
        shoff, = struct.unpack_from("<I", self.data, 32)
        start, size = struct.unpack_from("<II", self.data, shoff + 15*40 + 16)
        records = range(start, start + size, 16)
        main, = [i for i in records if struct.unpack_from("<II", self.data, i+4) == (0x800001e0, 1176)]
        self.reject_flip(main+4, 1, "changed or duplicate symbol main")
        self.reject_flip(main+12, 2 << 16, "changed or duplicate symbol main")
        data = bytearray(self.data)
        data[start:start+16] = data[main:main+16]
        with self.assertRaisesRegex(ValueError, "duplicate symbol main"):
            firmware._inspect(data)
        data[main:main+16] = data[start:start+16] = bytes(16)
        with self.assertRaisesRegex(ValueError, "missing reviewed symbol"):
            firmware._inspect(data)


if __name__ == "__main__":
    unittest.main()
