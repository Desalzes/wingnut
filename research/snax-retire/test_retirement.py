"""Synthetic DMA transactions for EXP-071. No simulation or performance data."""
import tempfile
import unittest
from pathlib import Path

import retirement


def example(run, mode=0):
    logs = run/"logs"
    logs.mkdir()
    records = []

    def emit(k, t, *values):
        records.append((t, "SQRFNAWBT".index(k), k, *values))

    for row in [(4, 2, 1, 0), (16, 3, 1, 1), (23, 4, 1, 1), (284, 4, 2, 1),
                (286, 4, 2, 0), (288, 4, 3, 0), (416, 5, 3, 1), (458, 5, 3, 0),
                (460, 5, 4, 0)]:
        emit("S", *row)
    for t, src, dst, size, ident in [(14, 0x81001000, 0x10000000, 16384, 2),
                                     (21, 0x81005000, 0x10004000, 256, 3),
                                     (414, 0x10008300, 0x81006000, 2048, 4)]:
        emit("Q", t-4, 0x00d6002b, 0, src if src < 2**31 else src | 0xffffffff00000000, 0)
        emit("Q", t-2, 0x02b5002b, 0, dst if dst < 2**31 else dst | 0xffffffff00000000, 0)
        emit("Q", t, 0x0407052b, 10, size, 0)
        emit("F", t, src, dst, size)
        emit("N", t+1, src, dst, size)
        emit("R", t+1, 10, ident, 0)
    for i, size in enumerate([64, 64, 64, 64, 4, 32]):
        first = 26+i*64 if i < 5 else 426
        dest = 0x10000000+i*4096 if i < 5 else 0x81006000
        emit("A", first-2, dest, 0, size-1, 6, 1)
        for j in range(size):
            emit("W", first+j, int(j == size-1), 2**64-1)
        emit("B", first+size+1, 0, 0)
        if i >= 3:
            emit("T", first+size+1, 1, 0)
    # Deliberately sample the old counter at the two wait targets' retirement edges.
    for t, value in [(23, 1), (282, 1), (287, 2), (292, 3), (450, 3), (459, 3), (464, 4)]:
        emit("Q", t, 0x080002ab, 5, 0, 0)
        emit("R", t+1, 5, value, 0)
    reset = ["RESET 1", "RESET 2", "RESET 3"]
    rows = [f"{k} {t} " + " ".join(f"{v:x}" for v in args)
            for t, _, k, *args in sorted(records)]
    (logs/"wn_dma.trace").write_text("\n".join(["DMA1", *reset, *rows, "END 475", ""]))

    banks = [*reset, "M 5 51"]
    wide = ["CONFIG 512 1", *reset]
    for i in range(292):
        outbound = i >= 260
        beat = i-260 if outbound else i
        addr = 0x81006000 if outbound else 0x81001000
        t = (427 if outbound else 25) + beat
        mask = (2**64-1) if outbound else 0
        wide.append(f"REQ {t} {int(outbound)} 1 1 {addr+beat*64:012x} {mask:016x} {0:0128x} {0:0128x}")
        if i == 260:
            banks += ["B 300 0 64 0 0f 0000000000000000", "D 301 0 0000000000000000",
                      "B 310 0 65 1 0f 0000000000000000", "M 350 52", "M 400 53"]
        for j in range(8):
            a = (0x8300 if outbound else 0)+64*beat+8*j
            banks.append(f"B {t-2 if outbound else t+2} {a//8%32} {a//256} {int(not outbound)} ff {0:016x}")
        if outbound:
            banks.extend(f"D {t-1} {8*(beat%4)+j} {0:016x}" for j in range(8))
    # Return rows precede grants on each edge, in increasing bank order.
    def key(line):
        k, t, *parts = line.split()
        return int(t), (2*int(parts[0])+(k == "B") if k in ("B", "D") else -1)
    (logs/"wn_banks.trace").write_text("\n".join([*sorted(banks, key=key), "END 475", ""]))
    (logs/"wn_wide.trace").write_text("\n".join(wide)+"\n")
    narrow = ["CONFIG 64 0", *reset,
              f"REQ 6 0 1 1 000081000000 f0 {0:016x} a5a5a5a50000000{mode}",
              f"REQ 470 1 1 1 000081000040 0f 0000000051a70001 {0:016x}"]
    (logs/"wn_narrow.trace").write_text("\n".join(narrow)+"\n")
    for filename, size in (("host.bin", 0x6800), ("expected.bin", 2048), ("packed.bin", 16896)):
        (run/filename).write_bytes(bytes(size))
    bank = dict(markers=[(5, 81), (350, 82), (400, 83)], reset_edges=[1, 2, 3], last_edge=475,
                phases={"pack_read": {"first": 300}, "pack_write": {"first": 310}})
    ext = dict(mode=mode, gap=1, start=5, descriptor=6, first_input=25, last_input=284,
               first_output=427, last_output=458, end=470,
               wide=retirement.bus(logs/"wn_wide.trace", 512, 1),
               narrow=retirement.bus(logs/"wn_narrow.trace", 64, 0))
    return bank, ext


class Retirement(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.banks, self.ext = example(self.run_dir)

    def check(self):
        return retirement.check(self.run_dir, 0, self.banks, self.ext)

    def test_both_modes(self):
        for mode in (0, 1):
            path = self.run_dir
            if mode:
                path = self.run_dir/"stream"
                path.mkdir()
                bank, ext = example(path, mode)
            else:
                bank, ext = self.banks, self.ext
            result = retirement.check(path, mode, bank, ext)
            self.assertEqual([x["retirement"] for x in result["transfers"]], [283, 287, 459])
            self.assertEqual(result["inbound"]["last_reply"], 293)
            self.assertEqual(result["outbound"]["last_reply"], 465)

    def test_minimum_poll_and_barrier_spacing(self):
        path = self.run_dir/"logs/wn_dma.trace"
        original = path.read_text()
        for old, new in [("Q 292", "Q 291"), ("R 293", "R 296"),
                         ("Q 464", "Q 463"), ("R 465", "R 466")]:
            with self.subTest(old=old):
                self.assertIn(old, original)
                path.write_text(original.replace(old, new))
                with self.assertRaises(ValueError):
                    self.check()

    def test_dma_mutations(self):
        path = self.run_dir/"logs/wn_dma.trace"
        original = path.read_text()
        for old, new in [
                ("Q 292 80002ab", "Q 292 82002ab"), ("Q 292 80002ab", "Q 292 800032b"),
                ("Q 292 80002ab 5", "Q 292 800002b 0"),
                ("Q 292 80002ab 5 0 0", "Q 292 80002ab 5 1 0"),
                ("R 288 5 2", "R 288 5 3"), ("R 465 5 4 0\n", ""),
                ("END 475", "Q 466 80002ab 5 0 0\nR 467 5 4 0\nEND 475"),
                ("ffffffff81001000", "81001000"), ("F 14 81001000", "F 14 81001040"),
                ("N 22 81005000", "N 22 81005040"), ("R 15 a 2", "R 15 a 3"),
                ("T 459 1 0\n", ""), ("S 460 5 4 0\n", ""),
                ("A 424 81006000 0 1f", "A 424 81006000 0 1e"),
                ("B 91 0 0", "B 91 0 2"), ("B 459 0 0", "B 459 1 0"),
                ("W 457 1", "W 457 0"), ("W 426 0 f", "W 426 0 0"),
                ("B 91 0 0", "B 90 0 0"), ("END 475", "END 476")]:
            with self.subTest(old=old, new=new):
                self.assertIn(old, original)
                path.write_text(original.replace(old, new))
                with self.assertRaises(ValueError):
                    self.check()

    def test_conversion_and_strobes(self):
        path = self.run_dir/"logs/wn_banks.trace"
        original = path.read_text()
        path.write_text(original.replace("B 300 ", "B 292 ").replace("D 301 ", "D 293 "))
        self.banks["phases"]["pack_read"]["first"] = 292
        with self.assertRaises(ValueError):
            self.check()
        self.banks["phases"]["pack_read"]["first"] = 300
        path.write_text(original.replace("B 27 0 0 1 ff", "B 27 0 0 1 0f"))
        with self.assertRaises(ValueError):
            self.check()
        # All eight final lanes commit after the burst B response.
        path.write_text(original.replace("B 286 ", "B 288 "))
        with self.assertRaises(ValueError):
            self.check()

    def test_tag_and_padding(self):
        path = self.run_dir/"logs/wn_narrow.trace"
        original = path.read_text()
        for tag, desc in [(458, "a5a5a5a500000000"), (459, "a5a5a5a500000000"),
                          (464, "a5a5a5a500000000"), (470, "0000000000000000"),
                          (470, "a5a5a5a500000001")]:
            with self.subTest(tag=tag, desc=desc):
                path.write_text(original.replace("REQ 470", f"REQ {tag}")
                                .replace("a5a5a5a500000000", desc))
                self.ext.update(narrow=retirement.bus(path, 64, 0), end=tag)
                with self.assertRaises(ValueError):
                    self.check()
