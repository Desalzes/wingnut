"""Synthetic boundary cases for the fixed observation interval."""

from pathlib import Path
import tempfile
import unittest

import hart


class Window(unittest.TestCase):
    def setUp(self):
        self.run_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logs = self.run_dir / "logs"
        self.logs.mkdir()
        self.transcript = hart.readout.BOOT + hart.readout.DASM + (
            b"WN_EXIT 0 TIME 400\nWN_DRAIN 200 TIME 600\n")
        (self.run_dir / "status").write_bytes(b"0\n")
        self.text = self.run_dir / "sim.txt"
        self.text.write_bytes(self.transcript)

        self.banks = self.logs / "wn_banks.trace"
        self.banks.write_bytes(b"RESET 1\nRESET 2\nRESET 3\nM 10 51\nM 50 52\nM 65 53\nEND 299\n")
        self.wide = self.logs / "wn_wide.trace"
        self.wide.write_bytes(b"CONFIG 512 16\n")
        self.narrow = self.logs / "wn_narrow.trace"
        self.initial = (
            b"CONFIG 64 0\nRESET 1\nRESET 2\nRESET 3\n"
            b"REQ 20 0 1 1 000081000000 00 0000000000000000 a5a5a5a500000001\n"
            b"REQ 80 1 1 1 000081000040 0f 0000000051a70001 0000000000000000\n"
            b"REQ 100 1 1 1 000080002e00 0f 0000000000000001 0000000000000000\n")
        self.narrow.write_bytes(self.initial)

    def test_transcript_and_duration(self):
        hart.termination(self.run_dir, 199, 299)
        for poll, end in [(199, 298), (199, 300), (198, 298), (99, 199),
                          (4999999, 5000099), (199.0, 299)]:
            with self.subTest(poll=poll, end=end), self.assertRaises(ValueError):
                hart.termination(self.run_dir, poll, end)
        for old, new in [(b"EXIT 0", b"EXIT 3"), (b"400", b"600"), (b"200", b"201"),
                         (b"600", b"800"), (b"WN_DRAIN 200 TIME 600\n", b""),
                         (b"600\n", b"600\nWN_DRAIN 200 TIME 800\n")]:
            self.text.write_bytes(self.transcript.replace(old, new))
            with self.subTest(new=new), self.assertRaises(ValueError):
                hart.termination(self.run_dir, 199, 299)
        self.text.write_bytes(self.transcript)
        (self.run_dir / "status").write_bytes(b"timeout\n")
        with self.assertRaises(ValueError):
            hart.termination(self.run_dir, 199, 299)

    def test_first_poll_is_anchored_to_tohost(self):
        for t in (100, 199):  # immediately after the prior poll or on this poll
            self.narrow.write_bytes(self.initial.replace(b"REQ 100", f"REQ {t}".encode()))
            self.assertEqual(hart.witnesses(self.logs, 1, 199, 299), ([10, 50, 65], 20, 80, t))
        for old, new in [(b"REQ 100", b"REQ 99"), (b"REQ 100", b"REQ 200"),
                         (b"REQ 80", b"REQ 62"), (b"81000040", b"81000044"),
                         (b"2e00 0f", b"2e00 07"), (b"51a70001", b"51a70000")]:
            self.narrow.write_bytes(self.initial.replace(old, new))
            with self.subTest(new=new), self.assertRaises(ValueError):
                hart.witnesses(self.logs, 1, 199, 299)
        self.narrow.write_bytes(self.initial + self.initial.splitlines(keepends=True)[-1].replace(b"100", b"210"))
        with self.assertRaises(ValueError):
            hart.witnesses(self.logs, 1, 199, 299)

    def test_full_footer_and_markers(self):
        original = self.banks.read_bytes()
        for old, new in [(b"END 299", b"END 199"), (b"END 299", b""), (b"52", b"53"),
                         (b"END 299", b"END 299\nEND 299"), (b"M 10", b"M 30")]:
            self.banks.write_bytes(original.replace(old, new))
            with self.subTest(new=new), self.assertRaises(ValueError):
                hart.witnesses(self.logs, 1, 199, 299)
        self.banks.write_bytes(original)
        self.wide.write_bytes(b"CONFIG 512 4\n")
        with self.assertRaises(ValueError):
            hart.witnesses(self.logs, 1, 199, 299)

    def test_both_harts_need_the_entire_epilogue(self):
        for index in (0, 1):
            path = ([*range(0x2ae8, 0x2af8, 4), *range(0x2ac4, 0x2adc, 4)] if index else
                    [*range(0x2ab4, 0x2ac4, 4), *range(0x2af8, 0x2b20, 4)])
            path.append(0x1d8)
            h = hart.issued.Hart(exit=list(zip(path, range(210-len(path), 210))), stats={"last_event": 209})
            self.assertEqual(hart.finished(h, index, 299)["wfi"], 209)
            with self.assertRaises(ValueError):
                hart.finished(h, index, 208)
            for cut in range(1, 8):
                prefix = hart.issued.Hart(exit=h.exit[:-cut], stats={"last_event": 209-cut})
                with self.subTest(index=index, cut=cut), self.assertRaisesRegex(ValueError, "WFI"):
                    hart.finished(prefix, index, 299)
