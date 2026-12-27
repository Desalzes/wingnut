"""Synthetic EXP-070 wire observations. Never invokes the simulator."""

from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from external.trace import bus, check


BASE = 0x81000000
TAG = 0x51A70001


def images(mode):
    rng = random.Random(20261227)
    x = [rng.randrange(-128, 128) for _ in range(256)]
    rows = [[rng.randrange(81) for _ in range(64)] for _ in range(256)]
    for r in range(81):
        rows[r][0] = r
    host = bytearray([0xa5]*0x6800)
    host[:4] = mode.to_bytes(4, "little")
    host[0x5000:0x5100] = bytes(v % 256 for v in x)
    y = []
    for r, row in enumerate(rows):
        dot = 0
        for group, rank in enumerate(row):
            digits = [(rank//p)%3 - 1 for p in (27, 9, 3, 1)]
            host[0x1000+64*r+group] = sum((d if d >= 0 else 2) << (j*2)
                                           for j, d in enumerate(digits))
            dot += sum(a*b for a, b in zip(digits, x[4*group:4*group+4]))
        y.append(dot)
    final = host.copy()
    final[64:68] = TAG.to_bytes(4, "little")
    final[0x6000:] = b"".join(n.to_bytes(8, "little", signed=True) for n in y)
    return bytes(host), bytes(final)


def req(t, addr, bits=512, *, write=0, ready=1, mask=0, wdata=0, rdata=0):
    return (f"REQ {t} {write} {ready} {ready} {addr:012x} {mask:0{bits//32}x} "
            f"{wdata:0{bits//4}x} {rdata:0{bits//4}x}\n")


def sample(folder, mode=1, gap=4):
    host, final = images(mode)
    (folder / "host.bin").write_bytes(host)
    (folder / "final.bin").write_bytes(final)
    log = folder / "logs"
    log.mkdir()
    wide = log / "wn_wide.trace"
    narrow = log / "wn_narrow.trace"
    w = [f"CONFIG 512 {gap}\n", "RESET 1\n", "RESET 2\n", req(5, 0x80000000)]
    n = ["CONFIG 64 0\n", "RESET 1\n", "RESET 2\n", req(4, 0x1000, 64),
         req(11, BASE, 64, rdata=int.from_bytes(host[:8], "little"))]
    t = 40
    for offset in [*range(0x1000, 0x5100, 64), *range(0x6000, 0x6800, 64)]:
        write = int(offset >= 0x6000)
        value = int.from_bytes(final[offset:offset+64], "little")
        # First request after an idle period must be accepted immediately.
        distance = max(1, gap)
        first = distance-1 if offset in (0x1000, 0x6000) else 0
        for j in range(first, distance):
            take = int(j == distance-1)
            w.append(req(t, BASE+offset, write=write, ready=take, mask=(2**64-1 if write else j),
                         wdata=value if write else j, rdata=value if take and not write else 0))
            t += 1
        if offset == 0x50c0:
            t += 32
    n += [req(t, BASE+64, 64, write=1, mask=15, wdata=TAG),
          req(t+1, 0x80002bc0, 64, write=1, mask=15, wdata=1)]
    wide.write_text("".join(w))
    narrow.write_text("".join(n))
    return host, t, wide, narrow


class Traces(unittest.TestCase):
    def test_both_modes_and_parity(self):
        for mode in (0, 1):
            hashes = []
            for gap in (0, 1, 4, 16):
                with tempfile.TemporaryDirectory() as lab:
                    base = Path(lab)
                    host, end, _, _ = sample(base, mode, gap)
                    report = check(base, gap, host, 10)
                    self.assertEqual((report["start"], report["end"], report["elapsed"], report["mode"]),
                                     (10, end, end-10, mode))
                    self.assertEqual(report["wide"]["reads"], 261)
                    self.assertEqual(report["wide"]["writes"], 32)
                    self.assertEqual(report["wide"]["stalls"], 290*max(0, gap-1))
                    self.assertEqual(report["outside"]["narrow"]["writes"], 1)
                    self.assertEqual(report["payload"]["write_bytes"], 2048)
                    self.assertEqual(report["payload"]["reads"], 260)
                    self.assertEqual(report["window"]["wide"], report["payload"])
                    self.assertEqual(report["window"]["narrow"]["writes"], 1)
                    self.assertEqual(report["window"]["narrow"]["reads"], 1)
                    hashes.append(report["trace_sha256"])
            self.assertEqual(hashes[0], hashes[1])
            self.assertEqual(len(set(hashes)), 3)

    def test_bus_faults_and_pending_reset(self):
        with tempfile.TemporaryDirectory() as lab:
            path = Path(lab)/"trace"
            rows = ["CONFIG 512 4\n", "RESET 1\n", req(2, 0),
                    req(3, 64, write=1, ready=0, mask=15, wdata=12), "RESET 4\n", req(5, 0)]
            path.write_text("".join(rows))
            self.assertEqual(bus(path, 512, 4)["stalls"], 1)
            for index, bad in enumerate([
                    rows[:-1] + [req(4, 0)], rows[:-2], rows[:3] + [req(3, 64)],
                    rows[:3] + [req(7, 64, ready=0)], rows[:4] + [req(5, 64, ready=0)],
                    rows[:4] + [req(4, 64, write=1, ready=0, mask=15, wdata=13), "RESET 5\n"],
                    rows[:4] + [req(4, 64, write=1, ready=0, mask=7, wdata=12), "RESET 5\n"],
                    rows[:3] + [rows[3].replace("1 0 0 ", "1 0 1 ")] + rows[4:],
                    rows + [req(5_000_001, 0)], rows + [req(9, 0, write=1, rdata=1)],
                    rows[:4] + [req(4, 128, write=1, ready=0, mask=15, wdata=12), "RESET 5\n"],
                    rows + ["REQ 6\n"], rows[:-1] + [rows[-1][:-1]], rows[1:],
                    rows[:-1] + [req(5, 0).replace("0000", "00xx", 1)]]):
                path.write_text("".join(bad))
                with self.subTest(index=index), self.assertRaises(ValueError):
                    bus(path, 512, 4)

    def test_digest_and_stalled_write(self):
        with tempfile.TemporaryDirectory() as lab:
            base = Path(lab)
            host, _, wide, _ = sample(base)
            original = check(base, 4, host, 10)
            lines = wide.read_text().splitlines(True)
            # A held read may have different write-only fields. The parity hash must bind them.
            fields = lines[5].split()
            self.assertEqual(fields[2:5], ["0", "0", "0"])
            fields[6] = "f"*16
            lines[5] = " ".join(fields) + "\n"
            wide.write_text("".join(lines))
            adjusted = check(base, 4, host, 10)
            self.assertNotEqual(original["trace_sha256"], adjusted["trace_sha256"])
            stalled = next(i for i, line in enumerate(lines) if line.split()[2:5] == ["1", "0", "0"])
            # Simulate a write that reaches the backing memory despite a stalled adapter.
            lines[stalled] = lines[stalled].replace(" 1 0 0 ", " 1 0 1 ")
            wide.write_text("".join(lines))
            with self.assertRaisesRegex(ValueError, "incorrect 512-bit grant"):
                check(base, 4, host, 10)

    def test_job_faults(self):
        with tempfile.TemporaryDirectory() as lab:
            base = Path(lab)
            host, end, wide, narrow = sample(base, gap=1)
            check(base, 1, host, 10)
            w, n = wide.read_text().splitlines(True), narrow.read_text().splitlines(True)
            changes = [(wide, w[:-1]), (wide, w[:5] + w[6:]),
                       (wide, w[:5] + [w[5].replace("81001040", "81001000")] + w[6:]),
                       (wide, w[:4] + [req(40, BASE+0x1000)] + w[5:]),
                       (wide, w[:-1] + [w[-1].replace("ffffffffffffffff", "fffffffffffffffe", 1)]),
                       (wide, w[:-1] + [req(end-1, BASE+0x67c0, write=1, mask=2**64-1)]),
                       (wide, w + [req(end, BASE)]),
                       (narrow, n[:4] + n[5:]), (narrow, n[:-2]),
                       (narrow, n[:-2] + [req(end, BASE+64, 64, write=1, mask=255, wdata=TAG)]),
                       (narrow, n[:-2] + [req(end-1, BASE+64, 64, write=1, mask=15, wdata=TAG)]),
                       (narrow, n + [req(end+2, BASE+64, 64, write=1, mask=15, wdata=TAG)]),
                       (narrow, n[:4] + [req(11, BASE, 64, rdata=0)] + n[5:]),
                       (narrow, n[:3] + ["RESET 3\n"] + n[3:])]
            for i, (path, lines) in enumerate(changes):
                saved = path.read_bytes()
                path.write_text("".join(lines))
                self.assertNotEqual(saved, path.read_bytes())
                with self.subTest(i=i), self.assertRaises(ValueError):
                    check(base, 1, host, 10)
                path.write_bytes(saved)
            for gap, start in [(1, 11), (1, 2), (4, 10)]:
                with self.assertRaises(ValueError):
                    check(base, gap, host, start)
            for name in ("host.bin", "final.bin"):
                path = base / name
                saved = path.read_bytes()
                for index in (0, 64, 512, 0x1000, 0x5000, 0x67ff):
                    changed = bytearray(saved)
                    changed[index] ^= 1
                    path.write_bytes(changed)
                    with self.subTest(file=name, offset=index), self.assertRaises(ValueError):
                        check(base, 1, bytes(changed) if name == "host.bin" else host, 10)
                path.write_bytes(saved)
