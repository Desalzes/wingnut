"""Synthetic final-edge obligations in EXP-072."""

from pathlib import Path
import tempfile
import unittest

import shutdown as sd


class Shutdown(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.logs = self.d/"logs"
        self.logs.mkdir()

    def test_clock_contract(self):
        for rc, tracing in ((0, False), (0, True), (3, False)):
            text = sd.readout.BOOT+(sd.readout.DASM if tracing else b"")
            if rc:
                text += b"*** FAILED *** (tohost = 3)\n"
            text += f"WN_EXIT {rc} TIME 800\nWN_DRAIN 200 TIME 1000\n".encode()
            (self.d/"status").write_text(f"{rc}\n")
            log = self.d/"sim.txt"
            log.write_bytes(text)
            self.assertEqual(sd.clocks(self.d, rc == 3, tracing), (399, 499))
            for mutation in (text[:-1], text.replace(b"800", b"798"), text.replace(b"1000",b"998"),
                             text.replace(b"200 TIME", b"202 TIME"), text+b"warning\n",
                             text.split(b"WN_DRAIN")[0]):
                log.write_bytes(mutation)
                with self.assertRaises(ValueError):
                    sd.clocks(self.d, rc == 3, tracing)

    def test_first_poll(self):
        for edge in (300, 396, 399):
            sd.host_exit(edge, 399, 499)
        for args in ((299, 399, 499), (400, 399, 499), (398, 400, 500), (399, 399, 498)):
            with self.assertRaises(ValueError):
                sd.host_exit(*args)

    def test_quiet_window_is_inclusive(self):
        files = {key: "END 499\n" for key in ("wn", "wn_csr", "wn_dma", "wn_banks")}
        files.update(wn_narrow="REQ 390\n", wn_wide="REQ 483\n")
        for name, text in files.items():
            (self.logs/(name+".trace")).write_text(text)
        self.assertEqual(sd.quiet(self.logs, 399, 499)["wn_wide"], 483)
        for name, text in files.items():
            path = self.logs/(name+".trace")
            path.write_text("Q 484\n"+text)
            with self.subTest(name=name), self.assertRaises(ValueError):
                sd.quiet(self.logs, 399, 499)
            path.write_text(text)
        for name in ("wn", "wn_csr", "wn_dma"):
            path = self.logs/(name+".trace")
            path.write_text("Q 400\n"+files[name])
            with self.assertRaises(ValueError):
                sd.quiet(self.logs, 399, 499)
            path.write_text(files[name])

    def test_masked_runtime_store_and_return(self):
        text = ("B 15 25 507 1 f0 12345678cccccccc\nB 16 25 507 1 0f aaaaaaaa13572468\n"
                "B 399 25 507 0 0f 0000000000000000\nD 400 25 1234567813572468\nEND 499\n")
        path = self.logs/"wn_banks.trace"
        path.write_text(text)
        result = sd.runtime(path, 395, 399)
        self.assertEqual(result, dict(reads=1, stores=2, post_poll_returns=[
            [400, 25, 0x1fbc8, 0x1234567813572468]]))
        for old, new in (("D 400", "D 401"), ("D 400 25", "D 400 24"), ("B 16 ", "B 396 "),
                         ("13572468\nEND", "00000000\nEND"), ("1 0f", "1 01"),
                         ("D 400 25 1234567813572468\n", ""), ("399 25 507", "399 25 5")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                path.write_text(text.replace(old, new))
                sd.runtime(path, 395, 399)
