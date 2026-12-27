"""Synthetic ELF components for offline tests, no model or toolchain required."""

from pathlib import Path
import struct
import tempfile
import unittest

import verify_elf as reader


def symbols():
    return {name: value for name, (value, _) in reader.SYMBOLS.items()}


def site_fixture():
    text = bytearray(0x2b18)
    ops = {**reader.CONTROL, **reader.DMA,
           0x370: 0x05100513, 0x510: 0x05200513, 0x664: 0x05300593,
           0x384: 0x00052883, 0x638: 0x04b62023, 0x2e0: 0x04a5a023, 0x2afc: 0x30a5a423}
    for offset, op in ops.items():
        struct.pack_into("<I", text, offset, op)
    return text


class ELF(unittest.TestCase):
    def test_runtime(self):
        layout = reader.reservation(symbols())
        self.assertEqual(layout["scratch"], [0x10000000, 0x10008b00])
        self.assertEqual(layout["cls"], [0x1001fff0, 0x10020000])
        self.assertEqual([h["tls"] for h in layout["harts"]],
                         [[0x1001ffe0, 0x1001ffe8], [0x1001fbd8, 0x1001fbe0]])
        for section in ("cbss", "tbss"):
            bad = symbols()
            bad[f"__{section}_end"] += 0x20000
            with self.assertRaisesRegex(ValueError, "overlap"):
                reader.reservation(bad)

    def test_sites(self):
        text = site_fixture()
        found = reader.sites(text)
        self.assertEqual(found["markers"], {"0x51": 0x80000374, "0x52": 0x80000514, "0x53": 0x80000668})
        self.assertEqual([csr for _, csr, fn in found["csr"] if fn in (1, 5) and csr != 1989],
                         [*range(960, 970), 973, 970])
        self.assertEqual(len(found["dma"]), 11)
        for offset in (*reader.DMA, *reader.CONTROL, 0x370, 0x510, 0x664, 0x638, 0x2afc):
            bad = text.copy()
            bad[offset+2] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                reader.sites(bad)
        text[0x400:0x404] = text[0x3cc:0x3d0]
        with self.assertRaisesRegex(ValueError, "DMA"):
            reader.sites(text)

    def test_loader_rejects_bad_layout_and_unreviewed_text(self):
        data = bytearray(0x4000)
        struct.pack_into("<16sHHIIIII6H", data, 0, b"\x7fELF\1\1\1", 2, 243, 1, reader.ENTRY,
                         52, 0, 4, 52, 32, 6, 40, 0, 0)
        phdrs = [(1, off, addr, addr, n, n, flags, 4096) for off, addr, n, flags in reader.LOADS]
        phdrs.extend([(7, 0x3e48, 0x80002e48, 0x80002e48, 0, 8, 4, 4),
                      (0x6474e551, 0, 0, 0, 0, 0, 6, 0), (0x70000003, 0, 0, 0, 0, 0, 4, 1)])
        for i, header in enumerate(phdrs):
            struct.pack_into("<8I", data, 52+32*i, *header)
        with self.assertRaisesRegex(ValueError, "content drift"):
            reader.inspect_image(data)
        for offset, value, message in [(24, 0, "entry"), (64, 0x81000040, "overlap"),
                                       (72, 0x1000004, "overlap"), (76, 7, "layout"),
                                       (168, 16, "TLS"), (180, 1, "program header")]:
            bad = data.copy()
            struct.pack_into("<I", bad, offset, value)
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, message):
                reader.inspect_image(bad)

    def test_fesvr_symbol_drift(self):
        # FESVR reads named tables even though they reside outside PT_LOAD.
        strings = bytearray(b"\0.strtab\0.symtab\0")
        records = bytearray()
        for name, (address, size) in reader.SYMBOLS.items():
            info = 0x10
            if name in ("main", "snrt_main"):
                info = 0x12
            elif name == "_cls_ptr":
                info = 0x16
            elif size:
                info = 0x11 if name == "_cls" else 1
            records += struct.pack("<IIIBBH", len(strings), address, size, info, 0, 1)
            strings += name.encode() + b"\0"

        def check(entries):
            data = strings + entries
            shoff = len(data)
            data += bytes(40)
            data += struct.pack("<10I", 1, 3, 0, 0, 0, len(strings), 0, 0, 1, 0)
            data += struct.pack("<10I", 9, 2, 0, 0, len(strings), len(entries), 1, 0, 4, 16)
            return reader.symbols(data, shoff, 3, 1)

        self.assertEqual(check(records)["tohost"], 0x80002e00)
        index = list(reader.SYMBOLS).index("tohost") * 16
        with self.assertRaisesRegex(ValueError, "tohost"):
            check(records + records[index:index+16])
        records[index+4] ^= 1
        with self.assertRaisesRegex(ValueError, "tohost"):
            check(records)

    def test_pair_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            a.write_bytes(b"a")
            b.write_bytes(b"b")
            with self.assertRaisesRegex(ValueError, "paired ELFs differ"):
                reader.verify(a, b)
            with self.assertRaisesRegex(ValueError, "ELF32"):
                reader.verify(a, a)
