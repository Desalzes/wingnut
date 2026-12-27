"""Small synthetic external observations for the early tag witness."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diagnostics import visibility
from external.test_trace import BASE, TAG, images, req


class VisibilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = root = Path(tmp.name)
        logs = root / "logs"
        logs.mkdir()
        for name in visibility.readout.LOGS:
            (logs / name).touch()
        h, f = images(0)
        for name, data in (("host.bin", h), ("final.bin", f), ("expected.bin", f[0x6000:]),
                           ("status", b"0\n"), ("sim.txt", visibility.readout.BOOT + b"WN_EXIT 0 TIME 242000\n")):
            (root / name).write_bytes(data)
        reset = "RESET 1\nRESET 2\nRESET 3\n"
        self.narrow = logs / "wn_narrow.trace"
        self.wide = logs / "wn_wide.trace"
        self.tag = req(120744, BASE+64, 64, write=1, mask=15, wdata=TAG)
        self.exit = req(120952, 0x80002e00, 64, write=1, mask=15, wdata=1)
        self.narrow.write_text("CONFIG 64 0\n" + reset + req(1211, BASE, 64,
            rdata=int.from_bytes(h[:8], "little")) + self.tag + self.exit)
        lines = ["CONFIG 512 16\n", reset]
        for i in range(260):
            off = 4096 + 64*i
            lines.append(req(1278+16*i, BASE+off, rdata=int.from_bytes(h[off:off+64], "little")))
        # A fetch at 120758 holds the first uncommitted output until 120774.
        for i, slot in enumerate([*range(25), 26, 28, 29, 31, 33, 34, 36]):
            end = 120326 + 16*slot
            if i == 26:
                lines.append(req(120758, 0x80002a80))
            off = 0x6000 + 64*i
            for t in range(120759 if i == 26 else end, end+1):
                lines.append(req(t, BASE+off, write=1, ready=int(t == end), mask=(1 << 64)-1,
                                 wdata=int.from_bytes(f[off:off+64], "little")))
        self.wide.write_text("".join(lines))

    def test_signature(self):
        report = visibility.check(self.run_dir)
        self.assertEqual((report["committed_by_tag"], report["output_beats"]), (26, 32))
        self.assertEqual(report["pending_addresses"], [0x81006680, 0x810067ff])
        self.assertEqual(report["pending_rows"], [208, 255])
        self.assertEqual(report["pending_bytes"], 384)
        self.assertEqual(report["late_commit_edges"], [120774, 120790, 120822, 120854, 120870, 120902])

    def reject(self, path, mutation):
        original = path.read_bytes()
        changed = mutation(original)
        self.assertNotEqual(changed, original)
        try:
            path.write_bytes(changed)
            with self.assertRaises(ValueError):
                visibility.check(self.run_dir)
        finally:
            path.write_bytes(original)

    def test_control(self):
        for old, new in (("120744", "120904"), ("120744", "120741"), ("120744", "120745"),
                         ("51a70001", "51a70000"), (self.tag, ""), (self.exit, ""),
                         ("120952", "120951"), (" 0f ", " ff ")):
            with self.subTest(old=old, new=new):
                self.reject(self.narrow, lambda raw: raw.replace(old.encode(), new.encode(), 1))
        self.reject(self.run_dir/"status", lambda _: b"124\n")
        self.reject(self.run_dir/"sim.txt", lambda raw: raw.replace(b"242000", b"241800"))

    def test_payload(self):
        for old, new in (("CONFIG 512 16", "CONFIG 512 1"), ("REQ 120902 ", "REQ 120903 "),
                         ("81001000", "81001040"), ("810067c0", "81006780"),
                         ("810067c0 ffffffffffffffff", "810067c0 fffffffffffffffe"),
                         ("ffffffffffffffdc", "ffffffffffffffdd")):
            with self.subTest(old=old, new=new):
                self.reject(self.wide, lambda raw: raw.replace(old.encode(), new.encode(), 1))
        # Removing the first stalled request preserves the committed bytes and edges.
        self.reject(self.wide, lambda raw: b"".join(line for line in raw.splitlines(keepends=True)
                                                    if not line.startswith(b"REQ 120759 ")))
        self.reject(self.wide, lambda raw: raw[:raw.index(b"REQ 120902 ")])
        for name in ("host.bin", "final.bin", "expected.bin"):
            self.reject(self.run_dir/name, lambda raw: raw[:-1] + bytes([raw[-1] ^ 1]))
