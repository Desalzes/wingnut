"""Offline only. Supply WN_PACK_ELF to require checks of a linked RV32 app."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

import elf
import install


PRIOR = install.HERE.parents[1] / "snax-stream/sw"
SOURCE = "c0bea03d3b4798d1524937342a0d25c4b52e8b8fdea6d42b9f41e95e728dfdb1"


class Overlay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root / install.APP
        self.app.mkdir(parents=True)
        for name in install.ORIGINAL:
            shutil.copyfile(PRIOR / name, self.app / name)

    def test_pinned_source_once(self):
        source = install.install(self.root)
        self.assertEqual(source, self.app / "wingnut-stream.c")
        self.assertEqual({p.name: sha256(p.read_bytes()).hexdigest() for p in self.app.iterdir()},
                         install.ORIGINAL | {"wingnut-stream.c": SOURCE})
        with self.assertRaisesRegex(ValueError, "wingnut-stream.c"):
            install.install(self.root)

    def test_reject_existing_build(self):
        (self.app / "build").mkdir()
        with self.assertRaisesRegex(ValueError, "fresh"):
            install.install(self.root)

    def test_changed_header(self):
        (self.app / "pack.h").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "pack.h"):
            install.install(self.root)
        self.assertEqual((self.app / "wingnut-stream.c").read_bytes(), (PRIOR / "wingnut-stream.c").read_bytes())

    def test_aliased_source(self):
        (self.root / "old.c").hardlink_to(self.app / "wingnut-stream.c")
        with self.assertRaisesRegex(ValueError, "wingnut-stream.c"):
            install.install(self.root)

    def test_native_stripes(self):
        binary = self.root / "native"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-O3", "-I", self.app,
                        install.HERE / "test_stripe.c", "-o", binary], timeout=30, check=True)
        self.assertEqual(subprocess.check_output([binary], timeout=10),
                         b"259 native cases passed in both orders\n")


@unittest.skipUnless(os.environ.get("WN_PACK_ELF"), "set WN_PACK_ELF to check linked code")
class Linked(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(os.environ["WN_PACK_ELF"])
        cls.data = path.read_bytes()
        cls.info = elf.verify(path)

    def test_identity_and_stripes(self):
        self.assertEqual(self.info["elf_sha256"], sha256(self.data).hexdigest())
        self.assertEqual(self.info["load_sha256"], "20521eab75859846ace3ffb683b9ee65ab92c244575bf6dec9fe232f97df637b")
        self.assertEqual(self.info["symbols"]["stripe_error"], [0x80003078, 8])
        sites = self.info["sites"]
        self.assertEqual(sites["stripe"]["expected_both_harts"], dict(w=4096, x=64, header=128, mask=16384))
        self.assertEqual([(w["poll"], w["expected"]) for w in sites["waits"]],
                         [(0x8000043c, 3), (0x80000768, 4)])
        self.assertEqual([i for i in sites["csr"] if i[1] in (975, 976)],
                         [[0x800006cc, 976, 2], [0x800007a4, 975, 5], [0x800007b4, 976, 2]])

    def flip(self, pos, bit, message):
        copy = bytearray(self.data)
        copy[pos+bit//8] ^= 1 << (bit % 8)
        with self.subTest(offset=hex(pos), bit=bit), self.assertRaisesRegex(ValueError, message):
            elf.inspect(copy)

    def test_bad_installation(self):
        for pos, message in ((24, "entry"), (60, "layout"), (168, "TLS"), (0x1000, "content"),
                             (0x3d38, "content"), (0x4078, "content")):
            self.flip(pos, 0, message)
        with self.assertRaisesRegex(ValueError, "section table"):
            elf.inspect(self.data[:-1])

    def test_symbol_outside_loads(self):
        table = struct.unpack_from("<I", self.data, 32)[0]
        start, size = struct.unpack_from("<II", self.data, table+15*40+16)
        addr, = [p+4 for p in range(start, start+size, 16)
                 if struct.unpack_from("<I", self.data, p+4)[0] == 0x80003078]
        self.flip(addr, 2, "stripe_error")

    def test_width_stride_and_bounds(self):
        for pc, bit, message in ((0x4dc, 13, "X load"), (0x4f0, 9, "header"),
                                 (0x520, 20, "W or mask"), (0x59c, 12, "W or mask"),
                                 (0x68c, 8, "bounds"), (0x694, 20, "bounds"),
                                 (0x6ac, 8, "bounds"), (0x430, 20, "transfer"),
                                 (0x7f8, 20, "transfer")):
            self.flip(0x1000+pc, bit, message)

    def test_waits_and_control(self):
        for pc, bit, message in ((0x43c, 20, "DMA"), (0x764, 20, "DMSTATI"),
                                 (0x440, 8, "DMSTATI"), (0x45c, 20, "barrier"),
                                 (0x6d8, 7, "flags"), (0x7a4, 15, "CSR"),
                                 (0x7b4, 20, "CSR"), (0x7cc, 20, "status"),
                                 (0x7d8, 12, "status"), (0x830, 15, "CSR"),
                                 (0x884, 20, "marker"), (0x2d1c, 7, "host")):
            self.flip(0x1000+pc, bit, message)
