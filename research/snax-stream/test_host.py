from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import unittest

import host


class HostImageTests(unittest.TestCase):
    def test_encoding(self):
        self.assertEqual(len(set(host.CODES)), 81)
        for code in range(256):
            if code in host.CODES:
                mask = host.mask(code)
                self.assertFalse((mask & 15) & (mask >> 4))
                self.assertEqual(host.decode(code), tuple(((mask >> i) & 1) - ((mask >> (i+4)) & 1)
                                                          for i in range(4)))
            else:
                with self.assertRaises(ValueError):
                    host.mask(code)

    def test_signed_endpoints(self):
        for code, value in [(0x55, -32768), (0xaa, 32768), (0, 0)]:
            _, results = host.oracle(bytes([code]) * 16384, bytes([128]) * 256)
            self.assertEqual(struct.unpack("<256q", results), (value,) * 256)

    def test_recorded_image(self):
        a, b = host.image(0), host.image(1)
        self.assertEqual(len(a), 0x6800)
        self.assertEqual(a[1:], b[1:])
        self.assertEqual((a[0], b[0]), (0, 1))
        self.assertEqual(a[0x6000:], b"\xa5" * 2048)
        expected, out = host.oracle(a[0x1000:0x5000], a[0x5000:0x5100])
        self.assertEqual(expected[:16].hex(), "bfa33cbd00000000f07078b03038b434")
        self.assertEqual(struct.unpack_from("<q", out)[0], -36)
        self.assertEqual(out, host.image(0, True)[0x6000:])
        with tempfile.TemporaryDirectory() as d:
            host.stage(Path(d), 1)
            self.assertEqual((Path(d) / "host.bin").read_bytes(), b)
            with self.assertRaises(FileExistsError):
                host.stage(Path(d), 1)
        for mode in (True, -1, 2):
            with self.assertRaises(ValueError):
                host.image(mode)

    def test_flip(self):
        data = host.fixture()
        for key in ("packed", "y"):
            mutated = bytearray(data[key])
            mutated[8] ^= 1
            self.assertNotEqual(sha256(mutated).hexdigest(), host.SPEC["layout"][key]["sha256"])
