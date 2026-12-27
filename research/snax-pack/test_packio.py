"""Unscored register-bus controls for the fixed conversion comparison."""

from pathlib import Path
from tempfile import TemporaryDirectory
import struct
import unittest

from packio import BASE, ENTRY, EXIT, FLAGS, BAD, external, image, issued, job_flags, trace


def clear():
    return [trace.Event(8+i,1,1,FLAGS+4*i,15 << ((i%2)*4),0,0) for i in range(4)]


def flags(mode, errors):
    code = errors[0] | errors[1]
    rows = [(31,0,1,mode), (32,4,1,0), (35,0,0,mode), (36,0,0,mode),
            (3001,12,1,errors[1]), (3002,8,1,errors[0]), (3005,8,0,errors[0]),
            (3006,12,0,errors[1]), (4001,4,1,code), (4003,4,0,code), (4004,4,0,code)]
    for t, off, write, value in rows:
        lane = off & 4
        data = value << (lane*8)
        word = errors[0] | (errors[1] << 32) if off >= 8 else mode | ((code if t > 4001 else 0) << 32)
        yield trace.Event(t, write, 1, FLAGS+off, 15 << lane if write else 0,
                          data if write else 0, 0 if write else word)


def render(path, bits, gap, rows):
    text = [f"CONFIG {bits} {gap}", "RESET 1", "RESET 2", "RESET 3"]
    for t, wr, commit, addr, mask, data, reply in rows:
        text.append(f"REQ {t} {wr} {commit} {commit} {addr:012x} {mask:0{bits//32}x} "
                    f"{data:0{bits//4}x} {reply:0{bits//4}x}")
    path.write_text("\n".join(text)+"\n")


def fixture(root, mode, bad=None, gap=0):
    descriptor = image(mode, bad)
    code = 3 if bad else 0
    errors = [0,0]
    errors[int(bad == "last" and mode == 0)] = code
    owners = dict(markers=[20] if bad else [20,3100,4000], conversion=2800,
                  last_return=3000, stripe_errors=errors, stripe_last=[2996,2999])
    final = bytearray(descriptor if bad else trace.expected_image(descriptor))
    tag = 0xe0000003 if bad else trace.TAG
    struct.pack_into("<I", final, 64, tag)
    (root/"host.bin").write_bytes(descriptor)
    (root/"final.bin").write_bytes(final)
    elf = root/"fixture.elf"
    elf.write_bytes(bytes(0x1000)+bytes(range(64)))
    boot = struct.pack("<6I", *issued.BOOT)+bytes(8)+struct.pack("<I",ENTRY)
    rows = [(5,0,1,0x1020,0,0,ENTRY), (6,0,1,0x1020,0,0,ENTRY),
            *clear(), (24,0,1,BASE,0,0,int.from_bytes(descriptor[:8],"little")),
            *flags(mode, errors), (5000,1,1,BASE+64,15,tag,0), (5040,1,1,EXIT,15,2*code+1,0)]
    render(root/"logs/wn_narrow.trace", 64, 0, rows)
    wide = [(4,0,1,0x1000,0,0,int.from_bytes(boot,"little")),
            (12,0,1,ENTRY,0,0,int.from_bytes(bytes(range(64)),"little"))]
    for k in range(260):
        off = 0x1000+64*k
        data = int.from_bytes(descriptor[off:off+64],"little")
        wide.append((100+k*8,0,1,BASE+off,0,0,data))
    for k in range(0 if bad else 32):
        off = 0x6000+64*k
        data = int.from_bytes(final[off:off+64],"little")
        wide.append((4300+k*8,1,1,BASE+off,2**64-1,data,0))
    render(root/"logs/wn_wide.trace", 512, gap, wide)
    return root, elf, gap, mode, bad, owners, 5099, 5199


class TrafficTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root/"logs").mkdir()

    def test_six_paths(self):
        for mode in (0,1):
            for bad in (None, *BAD):
                with self.subTest(mode=mode, bad=bad):
                    a, b, edges = external(*fixture(self.root, mode, bad, 0 if bad else 4))
                    self.assertEqual(len(edges), 260 if bad else 292)
                    self.assertEqual(b["charged"]["payload"], a["payload"])
                    self.assertEqual(b["flags"]["joined"], [3005,3006])
                    self.assertEqual(b["charged"]["exit"]["writes"], 0)
                    self.assertEqual(b["whole"]["exit"]["writes"], 1)

    def test_fault_requires_untouched_result(self):
        args = fixture(self.root, 1, "last")
        p = self.root/"final.bin"
        p.write_bytes(p.read_bytes()[:-1]+b"\x00")
        with self.assertRaisesRegex(ValueError, "host output"):
            external(*args)

    def test_strobe_and_ownership(self):
        state = dict(conversion=2800, last_return=3000, stripe_last=[2996,2999])
        rows = list(flags(0, [0,3]))
        for index, change, reason in [(4, {"wdata":0}, "stripe"), (8, {"mask":15}, "strobe"),
                                      (9, {"rdata":0}, "rendezvous"), (1, {"addr":FLAGS+16}, "unknown")]:
            changed = rows.copy()
            changed[index] = rows[index]._replace(**change)
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, reason):
                job_flags(clear()+changed, 0, [0,3], state, 20, 5000)
        with self.assertRaisesRegex(ValueError, "flag timing"):
            job_flags(clear()+rows, 0, [0,3], dict(state,last_return=3005), 20, 5000)

    def test_full_reads_and_each_publication(self):
        state = dict(conversion=2800, last_return=3000, stripe_last=[2996,2999])
        for mode in (0,1):
            errors = [3,0]
            rows = list(flags(mode, errors))
            for pos in (2,3,6,7,9,10):
                changed = rows.copy()
                e = rows[pos]
                changed[pos] = e._replace(rdata=e.rdata ^ (1 if e.addr & 4 else 1 << 32))
                with self.subTest(pos=pos,mode=mode), self.assertRaisesRegex(ValueError, "companion"):
                    job_flags(clear()+changed, mode, errors, state, 20, 5000)
            changed = rows.copy()
            changed[4] = rows[4]._replace(edge=2900)
            if mode:
                job_flags(clear()+changed, mode, errors, state, 20, 5000)
                changed[5] = rows[5]._replace(edge=2999)
            with self.assertRaisesRegex(ValueError, "early"):
                job_flags(clear()+changed, mode, errors, state, 20, 5000)

    def test_uncharged_flag_traffic(self):
        state = dict(conversion=2800, last_return=3000, stripe_last=[2996,2999])
        rows = clear()+list(flags(0,[0,3]))
        for changed in (rows[1:], rows+[rows[0]._replace(edge=5001)],
                        [rows[0]._replace(wdata=5)]+rows[1:]):
            with self.assertRaisesRegex(ValueError, "flag"):
                job_flags(changed, 0, [0,3], state, 20, 5000)

    def test_code_and_boot_validation(self):
        args = fixture(self.root, 0)
        args[1].write_bytes(bytes(0x1040))
        with self.assertRaisesRegex(ValueError, "instruction bytes"):
            external(*args)
        p = self.root/"logs/wn_wide.trace"
        p.write_bytes(p.read_bytes().replace(b"f1402573", b"f1402572"))
        with self.assertRaisesRegex(ValueError, "boot image"):
            external(*args)

    def test_truncated_memory_evidence(self):
        args = fixture(self.root, 1)
        p = self.root/"logs/wn_wide.trace"
        p.write_bytes(b"\n".join(p.read_bytes().splitlines()[:-1])+b"\n")
        with self.assertRaisesRegex(ValueError, "payload count"):
            external(*args)

    def test_fault_descriptor_and_position(self):
        for m in (0,1):
            clean = image(m,None)
            for f, (index, mask) in BAD.items():
                alt = image(m,f)
                self.assertEqual([i for i,(a,b) in enumerate(zip(clean,alt)) if a != b], [index])
                self.assertEqual(alt[index] & mask, mask)
        with self.assertRaisesRegex(ValueError, "unknown fault"):
            image(1,"another")
