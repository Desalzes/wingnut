"""Offline controls for raw prefix boundaries. No captured tail is supplied."""

from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prefix


class Prefix(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logs = self.root / "logs"
        self.logs.mkdir()

    def trace(self, name, data, poll=999):
        path = self.logs / name
        path.write_bytes(data)
        return prefix._trace(path, poll, poll+100, False)

    def test_registered_labels_and_duration(self):
        self.assertEqual(len(prefix.historical()), 14)
        self.assertEqual(prefix.historical()[prefix.STOP],
                         "8aeea0950a981507fb8b58f3310629a234e0a6697412340115cda4c133a2d0b0")
        for label, poll, end in (("gap-4-1-1", 999, 1099), ("illegal", 999, 1098),
                                 ("illegal", 998, 1098), ("illegal", 999, 1099.0)):
            with self.subTest(label=label, end=end), self.assertRaisesRegex(ValueError, "prefix|duration"):
                prefix.check(self.root, label, poll, end)

    def test_original_stdout_with_exit_status(self):
        for rc in (0, 3):
            old = f"boot\nWN_EXIT {rc} TIME 2000\n".encode()
            raw = old + b"WN_DRAIN 200 TIME 2200\n"
            self.assertEqual(prefix._stdout(raw, 999, 1099, rc), old)
            for mutant in (old, raw[:-1], raw + b"\n", raw.replace(b"2000", b"1999"),
                           raw.replace(b"2200", b"2199"), raw.replace(b"DRAIN 200", b"DRAIN 199")):
                with self.assertRaises(ValueError):
                    prefix._stdout(mutant, 999, 1099, rc)

    def test_inclusive_edge_and_duration_dependent_footers(self):
        rows = b"WN1\nE 998 10 00000001\nE 999 10 00000003\n"
        old = rows + b"END 999 2 00000003\n"
        extended = rows + b"E 1000 10 0000000b\nEND 1099 3 0000000b\n"
        h, reply = self.trace("wn.trace", extended)
        self.assertIsNone(reply)
        self.assertEqual(h, sha256(old).hexdigest())
        changed = extended.replace(b"E 999 10", b"E 999 00")
        self.assertNotEqual(self.trace("wn.trace", changed)[0], h)
        for bad in (rows, extended + b"\n", extended.replace(b"1099", b"1100"),
                    extended.replace(b"1099 3", b"1099 2"), extended.replace(b"1000", b"998")):
            with self.assertRaises(ValueError):
                self.trace("wn.trace", bad)

    def test_sparse_ports_dma_and_csr(self):
        rows = b"CONFIG 64 0\nRESET 1\nREQ 999 0 1 1 000080002e00 0f 0000000000000000 0000000000000001\n"
        later = rows.splitlines(True)[-1].replace(b"999", b"1000")
        self.assertEqual(self.trace("wn_narrow.trace", rows+later)[0], sha256(rows).hexdigest())
        with self.assertRaises(ValueError):
            self.trace("wn_narrow.trace", rows + b"END 1099\n")
        for log, initial in (("wn_dma.trace", b"DMA1\nRESET 1\n"), ("wn_csr.trace", b"")):
            h, _ = self.trace(log, initial + b"END 1099\n")
            self.assertEqual(h, sha256(initial + b"END 999\n").hexdigest())
            with self.assertRaises(ValueError):
                self.trace(log, initial + b"END 999\n")

    def test_dasm_time_and_raw_whitespace(self):
        name = "trace_chip_00_hart_00000.dasm"
        old = b"    999000 996        3 0x800001d8 DASM(10500073)\n"
        suffix = b"    1000000 997        3 0x800001dc DASM(00000013)\n"
        h, _ = self.trace(name, old+suffix)
        self.assertEqual(h, sha256(old).hexdigest())
        self.assertNotEqual(self.trace(name, old[1:]+suffix)[0], h)
        for bad in (old.replace(b"996", b"997"), old.replace(b"999000", b"999001"),
                    suffix+old, old+old, old[:-1]):
            with self.assertRaises(ValueError):
                self.trace(name, bad)

    def test_new_bank_return_requires_data_and_actual_event(self):
        read = b"B 117299 25 507 0 0f 0000000000000000\n"
        stores = [b"B 330 25 507 1 f0 12345678ffffffff\n",
                  b"B 341 25 507 1 0f ffffffff87654321\n"]
        good = b"D 117300 25 1234567887654321\n"
        rows = stores + [read]
        self.assertEqual(prefix._return(rows+[good], 117299),
                         dict(bank=25, row=507, edge=117300, data="1234567887654321"))
        for bad in (rows, rows+[good, good], rows[1:]+[good], stores+[good],
                    rows+[good.replace(b"117300", b"117301")], rows+[good.replace(b"25", b"24")],
                    rows+[good.replace(b"12345678", b"00000000")]):
            with self.assertRaises(ValueError):
                prefix._return(bad, 117299)

    def test_raw_file_inventory(self):
        label = "trace-16-0"
        for name in prefix.HARTS | prefix.LOGS | {".rtlbinary"}:
            (self.logs / name).touch()
        for name in ("host.bin", "final.bin", "expected.bin", "packed.bin", "sim.txt", "status"):
            (self.root / name).touch()
        names = prefix._inventory(self.root, label)
        (self.root / "receipt.json").touch()
        self.assertEqual(prefix._inventory(self.root, label), names)
        self.assertNotIn("logs/.rtlbinary", names)
        with self.assertRaises(ValueError):
            prefix._inventory(self.root, "illegal")
        (self.logs / "extra").touch()
        with self.assertRaises(ValueError):
            prefix._inventory(self.root, label)
