"""Offline EXP-074 controls. Set WN_PACK_ELF to include the installed application."""

import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from image_bus import BASE, ENTRY, EXIT, EXTRA, FIRST, SECOND, ImageReads, external, loaded, packio, trace
from test_packio import clear, flags, render


def read(edge, addr, data=0, commit=1):
    return trace.Event(edge, 0, commit, addr, 0, 0, data)


class Offers(unittest.TestCase):
    def setUp(self):
        self.data = bytes(range(256))*48
        self.state = ImageReads(self.data)
        self.before = int.from_bytes(self.data[0x2d00:0x2d40], "little")
        self.after = int.from_bytes(self.data[0x2d40:0x2d80], "little")
        self.a = read(4, FIRST, self.before)
        self.b = read(8, SECOND, self.before)
        self.c = read(12, EXTRA, self.after)

    def test_optional_and_interleaved(self):
        for row in (self.a, read(5, ENTRY, int.from_bytes(self.data[:64], "little")), self.b):
            self.state.observe(row)
        self.assertEqual(self.state.report(), dict(commits=3, tail=[[4,FIRST],[8,SECOND]], lookahead=0))
        self.state.observe(self.c)
        self.assertEqual(self.state.report(), dict(commits=4, tail=[[4,FIRST],[8,SECOND],[12,EXTRA]],
                                                   lookahead=1))

    def test_missing_reversed_or_stalled_predecessor(self):
        for prefix in ([], [self.a], [self.b], [self.b, self.a._replace(edge=9)],
                       [self.a, read(8, SECOND, commit=0)]):
            with self.subTest(prefix=prefix):
                state = ImageReads(self.data)
                for row in prefix:
                    state.observe(row)
                with self.assertRaisesRegex(ValueError, "predecessors"):
                    state.observe(read(10, EXTRA, commit=0))

    def test_both_halves_and_swapped_data(self):
        half = (1 << 256)-1
        for row in (self.a, self.b, self.c):
            swapped = ((row.rdata & half) << 256) | (row.rdata >> 256)
            for wrong in (swapped, row.rdata ^ 1, row.rdata ^ (1 << 511)):
                with self.subTest(addr=row.addr), self.assertRaisesRegex(ValueError, "image bytes"):
                    self.state.observe(row._replace(rdata=wrong))
            self.state.observe(row)

    def test_address_and_direction_even_before_commit(self):
        for addr in (ENTRY-32, FIRST+1, SECOND+16, EXTRA+32, ENTRY+0x3000):
            with self.subTest(addr=addr), self.assertRaisesRegex(ValueError, "image address"):
                self.state.observe(read(4, addr, commit=0))
        for row in (self.a, self.b, self.c):
            with self.assertRaisesRegex(ValueError, "image write"):
                self.state.observe(row._replace(write=1))
            self.state.observe(row)

    def test_duplicate_commit_or_restart(self):
        for row in (self.a, self.b, self.c):
            self.state.observe(row)
        for again in (self.c._replace(edge=13), read(13, EXTRA, commit=0)):
            with self.assertRaisesRegex(ValueError, "repeated"):
                self.state.observe(again)

    def test_delayed_grant(self):
        rows = [self.a, self.b, *(read(t, EXTRA, commit=0) for t in range(9,12)), self.c]
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"wide"
            render(path, 512, 4, rows)
            stats = trace.bus(path, 512, 4, self.state.observe)
            self.assertEqual((stats["read_stalls"], stats["reads"]), (3, 3))
            self.assertEqual(self.state.report()["tail"], [[4,FIRST],[8,SECOND],[12,EXTRA]])
            for bad in (rows[:-1], rows[:3]+rows[4:], rows[:3]+[read(10, FIRST, commit=0)]+rows[4:]):
                render(path, 512, 4, bad)
                with self.assertRaisesRegex(ValueError, "unfinished|held request"):
                    trace.bus(path, 512, 4, ImageReads(self.data).observe)


@unittest.skipUnless(os.environ.get("WN_PACK_ELF"), "set WN_PACK_ELF to check the full bus reader")
class Linked(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Path(tmp.name)
        (self.run/"logs").mkdir()
        self.elf = Path(os.environ["WN_PACK_ELF"])
        self.raw = self.elf.read_bytes()

    def test_elf_pin_covers_loaded_and_unloaded_bytes(self):
        self.assertEqual(loaded(self.elf), self.raw[0x1000:0x3fe4])
        for offset in (0x3d7f, 0xfff):
            changed = bytearray(self.raw)
            changed[offset] ^= 1
            path = self.run/"changed.elf"
            path.write_bytes(changed)
            with self.assertRaisesRegex(ValueError, "PT_LOAD content drift|wrong application ELF"):
                loaded(path)

    def fixture(self, mode, fault):
        gap = 0 if fault else 4
        code = 3 if fault else 0
        errors = [0, 0]
        errors[int(fault == "last" and not mode)] = code
        owners = dict(markers=[20] if fault else [20,3100,4000], conversion=2800, last_return=3000,
                      stripe_errors=errors, stripe_last=[2996,2999])
        host = packio.image(mode, fault)
        tag = 0xe0000003 if fault else trace.TAG
        final = host[:64]+struct.pack("<I", tag)+host[68:] if fault else trace.expected_image(host)
        (self.run/"host.bin").write_bytes(host)
        (self.run/"final.bin").write_bytes(final)
        narrow = [read(5,0x1020,ENTRY), read(6,0x1020,ENTRY), *clear(),
                  read(24,BASE,int.from_bytes(host[:8],"little")), *flags(mode, errors),
                  (5000,1,1,BASE+64,15,tag,0), (5040,1,1,EXIT,15,2*code+1,0)]
        render(self.run/"logs/wn_narrow.trace", 64, 0, narrow)
        boot = struct.pack("<6I8xI", *packio.issued.BOOT, ENTRY)
        wide = [read(4,0x1000,int.from_bytes(boot,"little")),
                read(12,ENTRY,int.from_bytes(self.raw[0x1000:0x1040],"little"))]
        for k in range(260):
            off = 0x1000+64*k
            wide.append(read(100+k*8,BASE+off,int.from_bytes(host[off:off+64],"little")))
        if not fault:
            for k in range(32):
                off = 0x6000+64*k
                wide.append((4300+8*k,1,1,BASE+off,2**64-1,int.from_bytes(final[off:off+64],"little"),0))
        return (self.run, self.elf, gap, mode, fault, owners, 5099, 5199), wide

    def test_preserve_parent_and_allow_late_image(self):
        path = self.run/"logs/wn_wide.trace"
        previous = int.from_bytes(self.raw[0x3d00:0x3d40],"little")
        extra = int.from_bytes(self.raw[0x3d40:0x3d80],"little")
        for mode in (0, 1):
            for fault in (None, "first", "last"):
                with self.subTest(mode=mode, fault=fault):
                    args, rows = self.fixture(mode, fault)
                    rows.extend([read(4800,FIRST,previous), read(4900,SECOND,previous)])
                    render(path, 512, args[2], rows)
                    timing, detail, edges = external(*args)
                    self.assertEqual(detail.pop("image")["lookahead"], 0)
                    self.assertEqual((timing,detail,edges), packio.external(*args))
                    render(path, 512, args[2], rows+[read(5183,EXTRA,extra)])
                    _, new, beats = external(*args)
                    self.assertEqual((new["charged"],beats), (detail["charged"],edges))
                    self.assertEqual(new["image"], dict(commits=4, lookahead=1,
                                      tail=[[4800,FIRST],[4900,SECOND],[5183,EXTRA]]))
                    render(path, 512, args[2], rows+[read(5184,EXTRA,extra)])
                    with self.assertRaisesRegex(ValueError, "late traffic"):
                        external(*args)

    def test_reject_changed_raw_rows(self):
        args, rows = self.fixture(0, "first")
        previous = int.from_bytes(self.raw[0x3d00:0x3d40], "little")
        extra = int.from_bytes(self.raw[0x3d40:0x3d80], "little")
        rows.extend([read(4800,FIRST,previous), read(4900,SECOND,previous), read(4950,EXTRA,extra)])
        path = self.run/"logs/wn_wide.trace"
        render(path, 512, 0, rows)
        self.assertEqual(external(*args)[1]["charged"]["code"]["reads"], 3)
        for index, reason in ((0,"boot image"), (1,"image bytes"), (2,"payload bytes"),
                              (-2,"image bytes"), (-1,"image bytes")):
            changed = rows.copy()
            # Alter a byte that the cache would not select for either tail request.
            changed[index] = rows[index]._replace(rdata=rows[index].rdata ^ (1 << (511 if index == -1 else 0)))
            render(path, 512, 0, changed)
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, reason):
                external(*args)
        render(path, 512, 0, rows)
        path.write_text(path.read_text().replace("RESET 3\n", ""))
        with self.assertRaisesRegex(ValueError, "reset"):
            external(*args)
