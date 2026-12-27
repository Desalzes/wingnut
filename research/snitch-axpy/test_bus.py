"""Synthetic full-vector traces and negative controls for EXP-067."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bus


SYMS = {"x": 0x80005000, "y": 0x8000A000, "z": 0x80010000, "args": 0x8000F000}
TEXT = (0x80000000, 0x80004200)
ELF_INFO = " [ 1] .text PROGBITS 80000000 001000 004200 00 AX 0 0 4\n" + "".join(
    f"    {i}: {addr:08x} {40 if name == 'args' else 20480} OBJECT  GLOBAL DEFAULT   11 {name}\n"
    for i, (name, addr) in enumerate(SYMS.items(), 1))


def records(gap=4, latency=8, depth=32):
    # Include an instruction-region read and a partial nonvector write.
    beats = [(TEXT[0], "R", 0), (0x80004600, "W", 5), (SYMS["args"], "R", 0)]
    for key in "xyz":
        for i in range(320):
            beats.append((SYMS[key]+64*i, "W" if key == "z" else "R", (1 << 64)-1))
    rows = []
    for i, (addr, rw, mask) in enumerate(beats):
        c = 10 + gap*i
        rows.append((c, 0, f"WINGNUT_ACCEPT cycle={c} time={c+4} rw={rw} addr={addr:012x} "
                     f"strb={mask:016x} gap={gap} latency={latency} stalls={gap-1 if i else 0}"))
        rows.append((c+latency, 1, f"WINGNUT_RESPONSE cycle={c+latency} time={c+latency+4}"))
    return [f"WINGNUT_CONFIG depth={depth} gap={gap} latency={latency}"] + [
        row for c, kind, row in sorted(rows)]


class TestBus(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = tmp / "app"
        self.app.mkdir()
        (self.app / "axpy.elf").write_bytes(b"fixture")
        digest = hashlib.sha256(b"fixture").hexdigest()
        self.meta = {"tile": 512, "kernel": "opt", "buffers": 2, "n": 2560,
                     "symbols": SYMS.copy(), "sha256": {"axpy.elf": digest}}
        self.run_dir = tmp / "g4-l8-t512-opt-b2-r1"
        self.run_dir.mkdir()
        self.req = {"stock": False, "gap": 4, "latency": 8, "elf_sha256": digest}

    def replay(self, lines):
        (self.app / "manifest.json").write_text(json.dumps(self.meta))
        (self.run_dir / "request.json").write_text(json.dumps(self.req))
        (self.run_dir / "sim.log").write_text("[IPC] begin\n" + "\n".join(lines) + "\n")
        with patch.object(bus.subprocess, "check_output", return_value=ELF_INFO):
            return bus.analyze(self.run_dir, self.app)

    def test_counts_and_intervals(self):
        for gap, latency, depth in [(1, 1, 1), (1, 1, 32), (4, 1, 32),
                                    (16, 1, 32), (4, 8, 32), (4, 32, 32)]:
            with self.subTest(gap=gap, latency=latency, depth=depth):
                result = bus._events(records(gap, latency, depth), depth, gap, latency, SYMS, TEXT)
                self.assertEqual(result["accepted_beats"], 963)
                self.assertEqual(result["response_beats"], 963)
                self.assertEqual(result["active_cycles"], 1+962*gap)
                self.assertEqual(result["stall_cycles"], 962*(gap-1))
                self.assertEqual(result["vector_stall_cycles"], 960*(gap-1))
                self.assertEqual(result["vector_bytes"], 61440)
                self.assertEqual(result["other_bytes"], 130)
                self.assertEqual(result["remaining_write_bytes"], 2)
                self.assertEqual(result["first_vector_ps"], (14+3*gap)*1000)
                self.assertEqual(result["last_vector_response_ps"], (14+962*gap+latency)*1000)
        self.assertEqual(self.replay(records())["text_read_bytes"], 64)

    def test_grants_in_job_window(self):
        args = (records(), 32, 4, 8, SYMS, TEXT)
        result = bus._events(*args, window=(22000, 3900000))
        self.assertEqual(result["job_vector_bytes"], 61440)
        self.assertEqual(result["other_bytes"], 130)
        self.assertEqual(result["job_other_bytes"], 64)
        self.assertEqual(result["job_text_reads"], 0)
        for window in [(23000, 3900000), (14000, 3870000)]:
            with self.assertRaisesRegex(ValueError, "window"):
                bus._events(*args, window=window)

    def test_stock_has_no_overlay(self):
        self.req["stock"] = True
        self.assertEqual(self.replay([]), {"stock": True})
        with self.assertRaises(ValueError):
            self.replay(records())

    def test_elf_and_request_binding(self):
        self.meta["symbols"]["x"] += 64
        with self.assertRaisesRegex(ValueError, "ELF symbol"):
            self.replay(records())
        self.meta["symbols"] = SYMS
        self.req["elf_sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError, "ELF identity"):
            self.replay(records())
        self.req["gap"] = 1
        with self.assertRaisesRegex(ValueError, "Run name"):
            self.replay(records())

    def test_missing_duplicate_and_early_records(self):
        rows = records()
        for name, changed in [
            ("no config", rows[1:]), ("duplicate config", [rows[0]] + rows),
            ("bad depth", [rows[0].replace("32", "1")] + rows[1:]),
            ("missing response", rows[:-1]), ("duplicate response", rows + rows[-1:]),
            ("early response", rows[:-1] + ["WINGNUT_RESPONSE cycle=3865 time=3869"]),
            ("missing vector pair", records(4, 1)[:-2]),
        ]:
            latency = 1 if name == "missing vector pair" else 8
            with self.subTest(name=name), self.assertRaises(ValueError):
                bus._events(changed, 32, 4, latency, SYMS, TEXT)

    def test_corrupt_beats(self):
        rows = records()
        for target, before, after in [
            ("cycle=10 ", "time=14", "time=13"),
            ("cycle=14 ", "cycle=14 time=18", "cycle=13 time=17"),
            ("cycle=14 ", "stalls=3", "stalls=4"),
            ("cycle=14 ", "latency=8", "latency=1"),
            ("cycle=14 ", "gap=4", "gap=1"),
            ("8000f000", "8000f000", "80004700"),
            ("80005000", "80005000", "80005001"),
            ("80005000", "80005000", "80005040"),
            ("80005000", "rw=R", "rw=W"),
            ("80010000", "rw=W", "rw=R"),
            ("80010000", "strb=f", "strb=7"),
            ("80010000", "strb=f", "strb=x"),
        ]:
            with self.subTest(before=before, after=after):
                idx = next(i for i, row in enumerate(rows) if target in row)
                changed = rows.copy()
                changed[idx] = rows[idx].replace(before, after)
                self.assertNotEqual(changed[idx], rows[idx])
                with self.assertRaises(ValueError):
                    self.replay(changed)
