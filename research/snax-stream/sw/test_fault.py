"""Small offline illegal-host control and failure-mode checks."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from external.test_trace import images, req
from rtl.test_trace import sample
from sw import fault
import host


def synthetic(run, pristine):
    initial = bytearray(pristine)
    initial[0x1000] = 0xab
    (run / "host.bin").write_bytes(initial)
    final = initial.copy()
    final[64:68] = bytes.fromhex("030000e0")
    (run / "final.bin").write_bytes(final)
    (run / "status").write_text("3\n")
    (run / "sim.txt").write_text(
        "[fesvr] Wrote 36 bytes of bootrom to 0x1000\n"
        "[fesvr] Wrote entry point 0x80000000 to bootloader slot 0x1020\n"
        "[fesvr] Wrote 72 bytes of bootdata to 0x1024\n"
        "*** FAILED *** (tohost = 3)\nWN_EXIT 3 TIME 60000\n")
    logs = run / "logs"
    logs.mkdir()
    (logs / "wn.trace").write_text("WN1\n" + sample(1, tile=1) + sample(4, ctl=16, tile=1)
                                    + "END 29999 2 00000000\n")
    (logs / "wn_csr.trace").write_text("END 29999\n")
    reset = "RESET 1\nRESET 2\nRESET 3\n"

    def store(edge, address, value):
        return req(edge, address, 64, write=1, mask=15, wdata=value)

    (logs / "wn_narrow.trace").write_text(
        "CONFIG 64 0\n" + reset + store(5, 0x80002e70, 0)
        + req(11, 0x81000000, 64, rdata=0xa5a5a5a500000000) + store(12, 0x80002e70, 0)
        + store(29901, 0x80002e70, 3) + store(29915, 0x81000040, 0xe0000003)
        + store(29950, 0x80002e00, 7))
    data = initial[0x1000:0x5100]
    with (logs / "wn_wide.trace").open("w") as wide:
        wide.write("CONFIG 512 0\n" + reset)
        for i in range(260):
            value = int.from_bytes(data[64*i:64*i+64], "little")
            wide.write(req(20+i, 0x81001000+64*i, rdata=value))
    data.extend(host.fixture()["packed"])
    data[0x4108] = 0xf1
    with (logs / "wn_banks.trace").open("w") as bank:
        bank.write(reset + "M 10 51\n")
        for addr in range(0, 0x4100, 8):
            word = int.from_bytes(data[addr:addr+8], "little")
            b, row = addr//8 % 32, addr//256
            bank.write(f"B {21+addr//64} {b} {row} 1 ff {word:016x}\n")
        edge = 300
        for addr in range(0, 0x8300, 8):
            word = int.from_bytes(data[addr:addr+8], "little")
            b, row = addr//8 % 32, addr//256
            if addr < 0x4100:
                for be in (15, 240):
                    bank.write(f"B {edge} {b} {row} 0 {be:02x} {0:016x}\nD {edge+1} {b} {word:016x}\n")
                    edge += 2
            else:
                header = (addr-0x4100) % 264 == 0
                for be in ((15, 240) if header else (1 << i for i in range(8))):
                    bank.write(f"B {edge} {b} {row} 1 {be:02x} {word:016x}\n")
                    edge += 1
        bank.write("END 29999\n")


class Fault(unittest.TestCase):
    def test_one_trit_only(self):
        pristine, final = images(0)
        job = fault.inputs(pristine)
        self.assertEqual([(i, a, b) for i, (a, b) in enumerate(zip(pristine, job, strict=True))
                          if a != b], [(4096, 0xaa, 0xab)])
        for bad in [job, final, images(1)[0], pristine[:-1], pristine + b"\0"]:
            with self.assertRaises(ValueError):
                fault.inputs(bad)

    def test_only_bad_trit_is_expected(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            pristine = images(0)[0]
            synthetic(run, pristine)
            result = fault.check(run, pristine)
            self.assertEqual((result["status"], result["tag"], result["tohost"]), (3, 0xe0000003, 7))
            for name, old, new in [
                ("status", b"3", b"124"), ("status", b"3", b"0"),
                ("sim.txt", b"WN_EXIT 3", b"WN_EXIT 0"), ("sim.txt", b"TIME", b"timeout TIME"),
                ("logs/wn_csr.trace", b"END", b"Q 998 970 1 00000001\nEND"),
                ("logs/wn.trace", b"E 4 10", b"E 4 18"),
                ("logs/wn_banks.trace", b"5162820080862aab", b"5162820080862aaa"),
                ("logs/wn_banks.trace", b"34b43830b07870f1", b"34b43830b07870f0"),
                ("logs/wn_banks.trace", b"M 10 51", b"M 10 51\nM 11 52"),
                ("logs/wn_banks.trace", b"END", b"B 29800 0 131 1 ff 0000000000000000\nEND"),
                ("logs/wn_wide.trace", b"CONFIG 512 0", b"CONFIG 512 1"),
                ("logs/wn_wide.trace", b"REQ 20", req(19, 0x81006000, write=1).encode()+b"REQ 20"),
                ("logs/wn_narrow.trace", b"e0000003", b"51a70001"),
                ("logs/wn_narrow.trace", b"0000000000000007", b"0000000000000001"),
                ("final.bin", bytes.fromhex("030000e0"), bytes.fromhex("0100a751")),
                ("host.bin", b"\xab", b"\xaa"),
            ]:
                path = run / name
                saved = path.read_bytes()
                self.assertIn(old, saved)
                path.write_bytes(saved.replace(old, new, 1))
                with self.subTest(path=name, value=new), self.assertRaises(ValueError):
                    fault.check(run, pristine)
                path.write_bytes(saved)
