"""Failure controls for Snitch hart traces. Optional raw cases never alter a capture."""

import os
from pathlib import Path
import unittest

import harts


def event(cycle, pc, word, **values):
    names = """stall exception rs1 rs2 rd is_load is_store is_branch pc_d opa opb
               opa_select opb_select opc_select write_rd csr_addr writeback gpr_rdata_1
               ls_size ld_result_32 lsu_rd retire_load alu_result ls_amo retire_acc acc_pid
               acc_pdata_32 fpu_offload is_seq_insn"""
    data = {key: "'None'" if key.endswith('_select') else '0x0' for key in names.split()}
    data.update(pc_d=hex(pc+4))
    data.update({k: hex(v) for k, v in values.items()})
    fields = "".join(f"'{k}': {v}, " for k, v in data.items())
    return (f"{1000*(cycle+3)} {cycle} 3 0x{pc:08x} DASM({word:08x}) #; "
            f"{{'source': 'SrcSnitch', {fields}}}\n").encode()


class TraceChecks(unittest.TestCase):
    def setUp(self):
        self.rows = [event(1, 12, harts.BARRIER), event(3, 16, 0xB0002573),
                     event(4, 20, harts.BARRIER), event(6, 24, 0xB0002573)]

    def test_only_issued_events_count(self):
        # The hardware can display an invalid zero word while waiting for the frontend.
        self.rows.insert(1, event(2, 16, 0, stall=1, exception=1))
        self.assertEqual([pc for _, pc, *_ in harts.events(self.rows, 16, 24)], [12, 16, 20, 24])

    def test_missing_duplicate_invalid_and_stalled_markers(self):
        a, b, c, d = self.rows
        for case in ([a, c, d], [a, b, c], [a, b, d], [a, b, b, c, d], [a, b, c, d, d],
                     [a, event(3, 16, 0, stall=1), c, d], [a, b, c, d[:-2]],
                     [a, b, event(4, 20, 0, exception=1), d], [a, b, b"junk\n", d],
                     [a, b, c.replace(b"7000 ", b"7001 "), d]):
            with self.subTest(length=len(case)), self.assertRaises(ValueError):
                list(harts.events(case, 16, 24))

    def test_stream_placement(self):
        self.assertEqual(harts.stream_layout(0x10000180, 512, 2),
                         [0x10000180, 0x10001240, 0x10002300,
                          0x10003300, 0x100043C0, 0x10005480])
        for invalid in (0x10000008, 0x1001FF80):
            with self.assertRaises(ValueError):
                harts.stream_layout(invalid, 512, 2)

    def test_dma_schedule(self):
        i, o = "dma_in", "dma_out"
        self.assertEqual(harts.phases(5, 2, True), [i, i, i, o, i, o, i, o, o, o])
        self.assertEqual(harts.phases(5, 1, True), [i, o]*5)
        self.assertEqual(harts.phases(5, 2, False), ["compute"]*5)


@unittest.skipUnless(os.getenv("AXPY_MATRIX") and os.getenv("AXPY_CAPTURES"),
                     "set AXPY_MATRIX and AXPY_CAPTURES for real trace controls")
class CaptureChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.environ["AXPY_CAPTURES"])
        self.apps = Path(os.environ["AXPY_MATRIX"])
        self.run = self.root / "stock-t512-opt-b2-r1"

    def test_real_harts_and_whole_job(self):
        for kernel in ("fma", "opt"):
            for buffers in (1, 2):
                key = f"t512-{kernel}-b{buffers}"
                result = harts.analyze(self.root / f"stock-{key}-r1", self.apps / key)
                rows = result["harts"]
                self.assertEqual([r["hart"] for r in rows], list(range(9)))
                self.assertEqual(sum(r["fpu_fmas"] for r in rows), 2560)
                self.assertEqual(sum(r["frep"] for r in rows), 40 if kernel == "opt" else 0)
                self.assertGreater(rows[8]["dma_out_cycles"], 0)
                span = max(r["stop_ps"] for r in rows) - min(r["start_ps"] for r in rows)
                self.assertEqual(result["job_cycles"]*1000, span)

    def test_changed_events_rejected(self):
        manifest, code = harts.load_job(self.run, self.apps / "t512-opt-b2")
        path = self.run / "logs/trace_hart_00000.dasm"
        for key, before, after in [
            (b"DASM(0015008b)", b"'opa': 0x3f,", b"'opa': 0x3e,"),
            (b"SrcFpuSeq", b"'max_iter': 0x3f,", b"'max_iter': 0x0,"),
            (b"DASM(000000000a057143)", b"'op_0': 0x3ff8000000000000,", b"'op_0': 0x0,"),
            (b"DASM(3016202b)", b"'opa': 0x10001240,", b"'opa': 0x10001248,"),
            (b"DASM(7c00e073)", b"7c00e073", b"00000013"),
        ]:
            with self.subTest(key=key), path.open("rb") as lines, self.assertRaises(ValueError):
                harts.analyze_hart((s.replace(before, after) if key in s else s for s in lines),
                                   0, manifest, code)
        with path.open("rb") as lines, self.assertRaisesRegex(ValueError, "hart ID"):
            harts.analyze_hart(lines, 1, manifest, code)
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            harts.analyze(self.run, self.apps / "t512-fma-b2")


if __name__ == "__main__":
    unittest.main()
