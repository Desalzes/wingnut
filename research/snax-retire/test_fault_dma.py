"""Synthetic handshakes only. The full illegal image is checked by sw.fault."""
from pathlib import Path
import tempfile
import unittest

import fault_dma


def example(run):
    logs = run/"logs"
    logs.mkdir()
    (run/"host.bin").write_bytes(bytes(0x6800))
    reset = ["RESET 1", "RESET 2", "RESET 3"]
    rows = []

    def emit(k, t, data):
        rows.append((t, "SQRFNAWBT".index(k), f"{k} {t} {data}"))

    for t, value in [(4, "2 1 0"), (15, "2 1 1"), (16, "3 1 1"),
                     (23, "4 1 1"), (284, "4 2 1"), (286, "4 2 0"), (288, "4 3 0")]:
        n, c, b = value.split()
        emit("S", t, f"0000000{n} 0000000{c} {b}")
    for t, src, dst, size, ident in [(14, 0x81001000, 0x10000000, 16384, 2),
                                     (21, 0x81005000, 0x10004000, 256, 3)]:
        emit("Q", t-4, f"00d6002b 00 ffffffff{src:08x} {0:016x}")
        emit("Q", t-2, f"02b5002b 00 {dst:016x} {0:016x}")
        emit("Q", t, f"0407052b 0a {size:016x} {0:016x}")
        for kind in "FN":
            emit(kind, t+(kind == "N"), f"{src:012x} {dst:012x} {size:012x}")
        emit("R", t+1, f"0a {ident:016x} 0")
    for t, value in [(24, 1), (282, 1), (287, 2), (292, 3)]:
        emit("Q", t, f"080002ab 05 {0:016x} {0:016x}")
        emit("R", t+1, f"05 {value:016x} 0")
    for i, size in enumerate([64, 64, 64, 64, 4]):
        first = 26+64*i
        emit("A", first-2, f"{0x10000000+4096*i:012x} 0 {size-1:02x} 6 1")
        for j in range(size):
            emit("W", first+j, f"{int(j == size-1)} ffffffffffffffff")
        emit("B", first+size+1, "0 0")
        if i >= 3:
            emit("T", first+size+1, "1 0")
    dma = ["DMA1", *reset, *(row for t, rank, row in sorted(rows)), "END 399"]
    (logs/"wn_dma.trace").write_text("\n".join(dma)+"\n")

    narrow = ["CONFIG 64 0", *reset]
    for t, addr, w, r in [(5, 0x80002e70, 0, 0), (6, 0x81000000, None, 0),
                          (7, 0x80002e70, 0, 0), (340, 0x80002e70, 3, 0),
                          (350, 0x81000040, 0xe0000003, 0), (370, 0x80002e00, 7, 0)]:
        narrow.append(f"REQ {t} {int(w is not None)} 1 1 {addr:012x} 0f {w or 0:016x} {r:016x}")
    (logs/"wn_narrow.trace").write_text("\n".join(narrow)+"\n")
    bank = [*reset, "M 4 51"]
    wide = ["CONFIG 512 0", *reset]
    for i in range(260):
        wide.append(f"REQ {25+i} 0 1 1 {0x81001000+64*i:012x} {0:016x} {0:0128x} {0:0128x}")
        for j in range(8):
            bank.append(f"B {27+i} {(8*i+j)%32} {i//4} 1 ff {0:016x}")
    bank.extend([f"B 300 0 64 0 0f {0:016x}", f"D 301 0 {0:016x}", "END 399"])
    (logs/"wn_banks.trace").write_text("\n".join(bank)+"\n")
    (logs/"wn_wide.trace").write_text("\n".join(wide)+"\n")


class FaultDMA(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        example(self.run_dir)
        self.dma = self.run_dir/"logs/wn_dma.trace"
        self.original = self.dma.read_text()

    def check(self):
        return fault_dma.check(self.run_dir, {"error_edge": 340, "last_edge": 399})

    def test_first_match_with_retirement_edge_polls(self):
        result = self.check()
        self.assertEqual(result["retirements"], [283, 287])
        self.assertEqual((result["last_b"], result["last_reply"], result["polls"]), (287, 293, 4))

    def reject(self, changes):
        for old, new in changes:
            with self.subTest(old=old, new=new):
                self.assertIn(old, self.original)
                self.dma.write_text(self.original.replace(old, new, 1))
                with self.assertRaises(ValueError):
                    self.check()

    def test_format_and_counters(self):
        self.reject([("DMA1", "DMA2"), ("RESET 2", "RESET 3"), ("END 399\n", "END 399"),
                     ("END 399", "END 398"), ("END 399", "END 399\nR 400 05 0000000000000003 0"),
                     ("Q 10 ", "Q 010 "), ("Q 10 ", "Q 10  "), ("Q 10 ", "L 10 "),
                     ("ffffffff81001000", "FFFFFFFF81001000"), ("00000002", "2"),
                     ("Q 10", "S 6 00000002 00000001 1\nS 7 00000002 00000001 0\nQ 10"),
                     ("S 288 00000004 00000003 0\n", ""), ("S 284", "S 285"),
                     ("S 286 00000004 00000002 0", "S 286 00000004 00000003 0")])

    def test_minimum_poll_and_barrier_spacing(self):
        self.reject([("Q 292", "Q 291"), ("R 293", "R 296")])

    def test_commands_and_polls(self):
        self.reject([("ffffffff81001000", "0000000081001000"), ("Q 14 0407052b", "Q 14 040705ab"),
                     ("R 15 0a 0000000000000002", "R 15 0a 0000000000000003"),
                     ("F 14", "F 13"), ("N 22 000081005000", "N 22 000081006000"),
                     ("Q 24 080002ab", "Q 24 082002ab"), ("080002ab 05", "0800002b 00"),
                     ("R 283 05 0000000000000001", "R 283 05 0000000000000002"),
                     ("R 293 05 0000000000000003 0\n", ""),
                     ("R 293", "R 300"),
                     ("END 399", "Q 295 080002ab 05 0000000000000000 0000000000000000\n"
                                 "R 296 05 0000000000000003 0\nEND 399"),
                     ("END 399", "F 320 000010008300 000081006000 000000000800\nEND 399")])

    def test_bus_and_sram(self):
        self.reject([("A 24 000010000000 0 3f", "A 24 000010000000 0 3e"),
                     ("W 89 1", "W 89 0"), ("W 26 0 f", "W 26 0 0"),
                     ("B 91 0 0", "B 91 0 2"), ("B 287 0 0", "B 287 1 0"),
                     ("B 287 0 0\n", ""), ("T 283 1 0", "T 283 1 1"),
                     ("T 287 1 0\n", "")])
        path = self.run_dir/"logs/wn_banks.trace"
        path.write_text(path.read_text().replace("B 286 ", "B 288 "))
        with self.assertRaises(ValueError):
            self.check()
