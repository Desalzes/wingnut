"""Run with python3 -IB rtl/test_elaboration.py /path/to/built/snax_cluster.

Replay a small subset of files in a fresh temporary location. Never change
the actual build. A missing lab is an error, not a passing structural test.
"""

import argparse
import importlib.util
import json
from pathlib import Path
import re
import tempfile

spec = importlib.util.spec_from_file_location("wn_elaboration", Path(__file__).with_name("elaboration.py"))
elab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(elab)


# Prefer the specific structural diagnostic before the final full-file pins.
CASES = (
    (elab.CFG, "sparse_interconnect: false", "sparse_interconnect: true", "equation"),
    (elab.GEN + "bender_targets.tmp", "-t snax_alu_cluster", "-t sparse_interconnect", "targets"),
    (elab.CLUSTER, "TCDMDepth = 512;", "TCDMDepth = 256;", "geometry"),
    (elab.CLUSTER, ".Xdma (2'b10)", ".Xdma (2'b01)", "equation"),
    (elab.CLUSTER, ".RegisterTCDMCuts (0)", ".RegisterTCDMCuts (1)", "equation"),
    (elab.CLUSTER, "LogarithmicInterconnect", "SparseInterconnect", "equation"),
    (elab.HW+"snitch_tcdm_interconnect.sv", "LockIn      ( 1'b1", "LockIn      ( 1'b0", "equation"),
    (elab.MODEL, "io_enq_valid | ~empty;", "~empty;", "equation"),
    (elab.MODEL, "io_enq_ready = io_deq_ready |", "io_enq_ready =", "equation"),
    (elab.MODEL, "io_enq_ready = ~full;", "io_enq_ready = ~full | io_deq_ready;", "equation"),
    (elab.MODEL, ".io_tickDown (io_out_dataFifoPopped)", ".io_tickDown (1'b0)", "equation"),
    (elab.MODEL, "value == 4'h8;", "value == 4'h7;", "equation"),
    (elab.MODEL, "req_1_bits_priority = 1'h0;", "req_1_bits_priority = 1'h1;", "equation"),
    (elab.MODEL, "_bits_8[16:0]", "_bits_9[16:0]", "equation"),
    (elab.MODEL, "assign wn_fire_o = streamer_config_fire;", "assign wn_fire_o = 1;", "equation"),
    (elab.HEADER, "STREAMER_START_CSR 970", "STREAMER_START_CSR 971", "CSR mismatch"),
    (elab.TOP, "snax_req_addr_i == 13;", "snax_req_addr_i == 14;", "equation"),
    (elab.TOP, "mover_rsp[0].q_ready", "mover_rsp[1].q_ready", "equation"),
    (elab.BRIDGE, "tcdm_rsp_q_ready[0]", "tcdm_rsp_q_ready[1]", "equation"),
    (elab.TOP, "wn_attachment i_wn", "snax_alu_shell_wrapper i_wn", "hierarchy"),
    (elab.TOP, "module ternary_tile(", "module ternary_tile (", "embedded tile"),
    (elab.TOP, "logs/wn.trace", "logs/lost.trace", "embedded source"),
    (elab.TOP, "assign snax_barrier_o = 0;", "assign snax_barrier_o = 1;", "digest"),
    (elab.FILES, "TARGET_SNAX_ALU_CLUSTER", "TARGET_OTHER_CLUSTER", "file list"),
    (elab.DEPS, "+define+SYNTHESIS", "+define+SYNTHESIS +define+OTHER", "command"),
    (elab.DEPS, "--top-module testharness", "--top-module other", "command"),
    (elab.DEPS, "snax_alu_Streamer.sv", "snax_alu_Streamer.bk", "source binding"),
    (elab.ROOT, "gen_banks__BRA__29__", "gen_banks__BRA__30__", "equation"),
    (elab.ROOT, "i_tile__DOT__state;", "i_tile__DOT__wrong;", "equation"),
    (elab.ROOT, "VlUnpacked<IData/*16:0*/, 8> testharness__DOT__i_snax_alu_cluster__DOT__i_snax_core_0",
     "VlUnpacked<IData/*16:0*/, 4> testharness__DOT__i_snax_alu_cluster__DOT__i_snax_core_0", "equation"),
    (elab.SRAM, "63:0*/, 512>", "63:0*/, 256>", "equation"),
)


def exercise(cluster):
    original = elab.check(cluster)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        old = (cluster / elab.STAMP).read_bytes().partition(elab.CFG.encode())[0]
        for name in (*elab.PINS, *elab.POST):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = (cluster / name).read_bytes()
            if name in (elab.STAMP, elab.FILES, elab.DEPS):
                raw = raw.replace(old, b"/relocated/lab/")
            if name == elab.HEADER:
                raw = re.sub(rb"// Generated at [^\n]+", b"// Generated at 2026-12-01T00:00:00Z", raw)
            path.write_bytes(raw)
        if original != elab.check(root):
            raise AssertionError("relocation changed result")
        for name, before, after, why in CASES:
            target = root / name
            raw = target.read_bytes()
            if before.encode() not in raw:
                raise AssertionError(f"no mutation site {before}")
            target.write_bytes(raw.replace(before.encode(), after.encode(), 1))
            try:
                elab.check(root)
            except ValueError as exc:
                if why not in str(exc):
                    raise AssertionError(f"{before}: unexpected diagnostic {exc}") from exc
            else:
                raise AssertionError("accepted " + before)
            finally:
                target.write_bytes(raw)
        if original != elab.check(root):
            raise AssertionError("mutation leaked across tests")
    return {"relocated": True, "rejected": len(CASES)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cluster", type=Path)
    print(json.dumps(exercise(parser.parse_args().cluster), sort_keys=True))
