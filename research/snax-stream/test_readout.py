"""Synthetic EXP-070 integration controls. No binary or simulator required."""

from contextlib import ExitStack
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import readout
from external.test_trace import req, sample


class ReadoutTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.run_dir = run = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        image, end, self.wide, self.narrow = sample(run, mode=0, gap=0)
        self.assertEqual(image, readout.host.image(0))
        logs = run / "logs"
        for name in readout.LOGS | readout.HARTS:
            (logs / name).touch()
        self.elf = run / "test.elf"
        line = bytes(range(64))
        self.elf.write_bytes(bytes(4096) + line)
        (logs / ".rtlbinary").write_text(f"{self.elf.resolve()}\n")
        (logs / "wn_banks.trace").write_text("M 10 51\n")
        (run / "status").write_text("0\n")
        (run / "sim.txt").write_bytes(readout.BOOT + readout.DASM + b"WN_EXIT 0 TIME 800\n")

        # Exercise both halves of a 64-byte fetch return on the real bus reader.
        self.boot = int.from_bytes(struct.pack("<8I", *readout.issued.BOOT, 0x10500073, 0xffdff06f)
                                   + struct.pack("<I", 0x80000000), "little")
        self.code = int.from_bytes(line, "little")
        self.wide.write_text(self.wide.read_text().replace(req(5, 0x80000000),
            "RESET 3\n" + req(4, 0x1000, rdata=self.boot) + req(7, 0x80000000, rdata=self.code)
            + req(8, 0x80000020, rdata=self.code)))
        self.exit = req(end+6, 0x80002e00, 64, write=1, mask=15, wdata=1)
        self.loader = "".join(req(t, 0x1020, 64, rdata=0x100080000000) for t in (5, 6))
        n = self.narrow.read_text().replace(req(4, 0x1000, 64), "RESET 3\n" + self.loader)
        old_exit = req(end+1, 0x80002bc0, 64, write=1, mask=15, wdata=1)
        self.narrow.write_text(n.replace(old_exit, self.exit))

        # Isolate cross-monitor checks using summaries from the other readers.
        self.bank = dict(reset_edges=[1, 2, 3], markers=[(10, 81), (310, 82), (329, 83)],
                         phases={"pack_read": {"first": 300}})
        self.issue = dict(markers=[10, 310, 329], polls=2, tag_issue=end-1, tohost_issue=end+1)
        for module, name, value in (
            (readout.verify_elf, "inspect_image", dict(load_sha256="fixture")),
            (readout.accelerator, "verify", dict(start=315, done=325, last_edge=399)),
            (readout.banks, "check", self.bank), (readout.csr, "check", dict(polls=2)),
            (readout.issued, "check", self.issue), (readout, "timing", {}),
        ):
            stack.enter_context(patch.object(module, name, return_value=value))
        for name in ("packed.bin", "expected.bin"):
            (run / name).touch()

    def check(self):
        return readout.check(self.run_dir, self.elf, 0, 0, traced=True)

    def test_reconciled_run(self):
        result = self.check()
        self.assertEqual(result["phases"], dict(ingress=290, conversion=10, configuration=5,
                                               mover=10, poll_tail=4, egress=35))
        self.assertEqual(result["traffic"]["whole"]["code"]["reads"], 2)
        self.assertEqual(result["traffic"]["charged"]["code"]["reads"], 0)
        self.assertEqual(result["traffic"]["tohost"], 370)

    def test_process(self):
        boot = readout.BOOT + readout.DASM
        for name, data in (("status", b"124\n"), ("sim.txt", boot),
                           ("sim.txt", boot + b"WN_EXIT 0 TIME 600\n"),
                           ("sim.txt", boot + b"WN_EXIT 3 TIME 800\n"),
                           ("logs/.rtlbinary", b"another.elf\n"),
                           ("logs/wn_banks.trace", b"M 10 52\n")):
            self.reject_file(self.run_dir / name, data)

    def reject_file(self, path, data):
        original = path.read_bytes()
        self.assertNotEqual(original, data)
        with self.subTest(name=path.name, size=len(data)):
            try:
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    self.check()
            finally:
                path.write_bytes(original)

    def test_chronology(self):
        # Keep both marker witnesses in agreement while violating the partition.
        for edges in ([10, 316, 329], [11, 310, 329]):
            markers = list(zip(edges, (81, 82, 83)))
            with self.subTest(edges=edges), patch.dict(self.bank, markers=markers), \
                    patch.dict(self.issue, markers=edges), self.assertRaises(ValueError):
                self.check()
        for change in (
            dict(markers=[10, 311, 329]), dict(polls=1),
            dict(tag_issue=364), dict(tohost_issue=370),
        ):
            with self.subTest(change=change), patch.dict(self.issue, change), self.assertRaises(ValueError):
                self.check()

    def test_traffic(self):
        n, w = self.narrow.read_text(), self.wide.read_text()
        for bad in ("", self.exit + self.exit.replace("REQ 370 ", "REQ 371 "),
                    req(370, 0x80002e00, 64, write=1, mask=15, wdata=7),
                    req(400, 0x80002e00, 64, write=1, mask=15, wdata=1)):
            self.reject_file(self.narrow, n.replace(self.exit, bad).encode())
        line = req(8, 0x80000020, rdata=self.code)
        for bad in (req(8, 0x80000020, rdata=self.code ^ (1 << 511)),
                    req(8, 0x80000010, rdata=self.code)):
            self.reject_file(self.wide, w.replace(line, bad).encode())

    def test_boot(self):
        n, w = self.narrow.read_text(), self.wide.read_text()
        for bad in (self.loader.splitlines(keepends=True)[0],
                    self.loader.replace("100080000000", "100080000001"),
                    self.loader.replace("REQ 6 ", "REQ 10 "),
                    self.loader + req(7, 0x1020, 64, write=1, mask=15)):
            self.reject_file(self.narrow, n.replace(self.loader, bad).encode())
        boot = req(4, 0x1000, rdata=self.boot)
        for bad in ("", req(4, 0x1000, rdata=self.boot ^ 1),
                    req(4, 0x1000, rdata=self.boot ^ (1 << 256))):
            self.reject_file(self.wide, w.replace(boot, bad).encode())
        entry = req(7, 0x80000000, rdata=self.code)
        self.reject_file(self.wide, w.replace(entry, "").encode())
        self.reject_file(self.wide, (w + req(400, 0x80000000, rdata=self.code)).encode())
