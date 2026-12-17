# SPDX-License-Identifier: Apache-2.0 AND SHL-2.1
"""Layer 2 Verified RTL Building Block: 1-Cycle EBR Pipeline + 2-Slot Credit Skid Buffer.

Black-box verification architecture (preserving contributor freedom to redesign internal storage):
  1. Unbounded Temporal k-Induction (`yosys-smtbmc -s z3 -i -t 6`): proves across infinite
     execution horizons that credits are strictly conserved (`credits + ref_occ == 2`),
     skid overflow never occurs (`~overflow_err`, `ref_occ <= 2`), spurious outputs never fire,
     and credit-leak deadlocks are impossible (`ref_occ < 2 -> up_ready == 1` for `II = 1`).
  2. Symbolic Two-Packet Data-Integrity BMC (`yosys-smtbmc -s z3 -t 12`): proves across all
     symbolic payloads `(pkt_a, pkt_b)` and all adversarial `up_valid`/`dn_ready` stall patterns
     that data emerges losslessly and strictly in FIFO order.
  3. 1-Bit Mutant Non-Vacuity Canary (`inject_bug=True`): ensures the harness catches a 1-bit
     in-flight credit omission in `< 0.5s` and formats a cycle-by-cycle VCD table for AI agents.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from amaranth import Assert, Assume, Elaboratable, Module, Mux, ResetSignal, Signal
from amaranth.back import rtlil


class VerifiedCreditSkidBuffer(Elaboratable):
    """Reference 1-cycle synchronous read pipeline + 2-entry skid FIFO with credit backpressure."""

    def __init__(self, width: int = 8, inject_bug: bool = False) -> None:
        self.width = width
        self.inject_bug = inject_bug

        self.up_valid = Signal()
        self.up_ready = Signal()
        self.up_data = Signal(width)

        self.dn_valid = Signal()
        self.dn_ready = Signal()
        self.dn_data = Signal(width)

        self.pipe_valid = Signal(init=0)
        self.fifo_count = Signal(range(3), init=0)
        self.credits = Signal(range(3), init=2)
        self.overflow_err = Signal(init=0)

    def elaborate(self, platform: Any) -> Module:
        m = Module()

        pipe_data = Signal(self.width)
        slot0 = Signal(self.width)
        slot1 = Signal(self.width)
        rptr = Signal(1, init=0)
        wptr = Signal(1, init=0)

        fifo_head = Signal(self.width)
        m.d.comb += fifo_head.eq(Mux(rptr, slot1, slot0))

        with m.If(self.fifo_count != 0):
            m.d.comb += [
                self.dn_valid.eq(1),
                self.dn_data.eq(fifo_head),
            ]
        with m.Else():
            m.d.comb += [
                self.dn_valid.eq(self.pipe_valid),
                self.dn_data.eq(pipe_data),
            ]

        dn_fire = Signal()
        up_fire = Signal()
        m.d.comb += dn_fire.eq(self.dn_valid & self.dn_ready)

        if self.inject_bug:
            m.d.comb += self.up_ready.eq(self.fifo_count < 2)
        else:
            m.d.comb += self.up_ready.eq(self.credits > 0)

        m.d.comb += up_fire.eq(self.up_valid & self.up_ready)

        m.d.sync += self.pipe_valid.eq(up_fire)
        with m.If(up_fire):
            m.d.sync += pipe_data.eq(self.up_data)

        bypass_direct = Signal()
        push_skid = Signal()
        pop_skid = Signal()
        m.d.comb += [
            bypass_direct.eq((self.fifo_count == 0) & self.pipe_valid & self.dn_ready),
            push_skid.eq(self.pipe_valid & ~bypass_direct),
            pop_skid.eq((self.fifo_count != 0) & self.dn_ready),
            self.overflow_err.eq(push_skid & (self.fifo_count == 2) & ~pop_skid),
        ]

        with m.If(push_skid & ~self.overflow_err):
            with m.If(wptr == 0):
                m.d.sync += slot0.eq(pipe_data)
            with m.Else():
                m.d.sync += slot1.eq(pipe_data)
            m.d.sync += wptr.eq(~wptr)

        with m.If(pop_skid):
            m.d.sync += rptr.eq(~rptr)

        with m.If(push_skid & ~pop_skid & ~self.overflow_err):
            m.d.sync += self.fifo_count.eq(self.fifo_count + 1)
        with m.Elif(~push_skid & pop_skid):
            m.d.sync += self.fifo_count.eq(self.fifo_count - 1)

        with m.If(up_fire & ~dn_fire):
            m.d.sync += self.credits.eq(self.credits - 1)
        with m.Elif(~up_fire & dn_fire):
            m.d.sync += self.credits.eq(self.credits + 1)

        return m


class SkidProtocolInductionHarness(Elaboratable):
    """Locked 1-inductive protocol observer for unbounded temporal k-induction."""

    def __init__(self, dut: Elaboratable, width: int = 8) -> None:
        self.dut = dut
        self.width = width
        self.up_valid = Signal()
        self.up_data = Signal(width)
        self.dn_ready = Signal()

    def elaborate(self, platform: Any) -> Module:
        m = Module()
        dut = self.dut
        m.submodules.dut = dut

        m.d.comb += [
            dut.up_valid.eq(self.up_valid),
            dut.up_data.eq(self.up_data),
            dut.dn_ready.eq(self.dn_ready),
        ]

        up_fire = Signal()
        dn_fire = Signal()
        m.d.comb += [
            up_fire.eq(dut.up_valid & dut.up_ready),
            dn_fire.eq(dut.dn_valid & dut.dn_ready),
        ]

        ref_occ = Signal(range(5), init=0)
        with m.If(up_fire & ~dn_fire):
            m.d.sync += ref_occ.eq(ref_occ + 1)
        with m.Elif(~up_fire & dn_fire):
            m.d.sync += ref_occ.eq(ref_occ - 1)

        rst = ResetSignal()
        with m.If(~rst):
            m.d.comb += [
                Assert(ref_occ <= 2),
                Assert(dut.fifo_count <= 2),
                Assert(dut.fifo_count + dut.pipe_valid == ref_occ),
                Assert(~dut.overflow_err),
                Assert(dut.credits + ref_occ == 2),
            ]
            with m.If(ref_occ < 2):
                m.d.comb += Assert(dut.up_ready == 1)
            with m.Else():
                m.d.comb += Assert(dut.up_ready == 0)

            with m.If(ref_occ == 0):
                m.d.comb += Assert(dut.dn_valid == 0)
            with m.Else():
                m.d.comb += Assert(dut.dn_valid == 1)

        return m


class SkidDataBmcHarness(Elaboratable):
    """Locked black-box golden shadow queue proving lossless FIFO data ordering across all stalls."""

    def __init__(self, dut: Elaboratable, width: int = 8) -> None:
        self.dut = dut
        self.width = width
        self.up_valid = Signal()
        self.up_data = Signal(width)
        self.dn_ready = Signal()

    def elaborate(self, platform: Any) -> Module:
        m = Module()
        dut = self.dut
        m.submodules.dut = dut

        m.d.comb += [
            dut.up_valid.eq(self.up_valid),
            dut.up_data.eq(self.up_data),
            dut.dn_ready.eq(self.dn_ready),
        ]

        up_fire = Signal()
        dn_fire = Signal()
        m.d.comb += [
            up_fire.eq(dut.up_valid & dut.up_ready),
            dn_fire.eq(dut.dn_valid & dut.dn_ready),
        ]

        # Golden 2-entry shift-register reference model after 1-cycle synchronous pipe stage
        g_pipe_v = Signal(init=0)
        g_pipe_d = Signal(self.width)
        g_cnt = Signal(range(4), init=0)
        g_q0 = Signal(self.width)
        g_q1 = Signal(self.width)

        m.d.sync += g_pipe_v.eq(up_fire)
        with m.If(up_fire):
            m.d.sync += g_pipe_d.eq(self.up_data)

        g_dn_valid = Signal()
        g_dn_data = Signal(self.width)
        with m.If(g_cnt != 0):
            m.d.comb += [g_dn_valid.eq(1), g_dn_data.eq(g_q0)]
        with m.Else():
            m.d.comb += [g_dn_valid.eq(g_pipe_v), g_dn_data.eq(g_pipe_d)]

        g_bypass = Signal()
        g_push = Signal()
        g_pop = Signal()
        m.d.comb += [
            g_bypass.eq((g_cnt == 0) & g_pipe_v & self.dn_ready),
            g_push.eq(g_pipe_v & ~g_bypass),
            g_pop.eq((g_cnt != 0) & self.dn_ready),
        ]

        with m.If(g_push & ~g_pop):
            with m.If(g_cnt == 0):
                m.d.sync += g_q0.eq(g_pipe_d)
            with m.Elif(g_cnt == 1):
                m.d.sync += g_q1.eq(g_pipe_d)
            m.d.sync += g_cnt.eq(g_cnt + 1)
        with m.Elif(~g_push & g_pop):
            m.d.sync += [
                g_q0.eq(g_q1),
                g_cnt.eq(g_cnt - 1),
            ]
        with m.Elif(g_push & g_pop):
            with m.If(g_cnt == 1):
                m.d.sync += g_q0.eq(g_pipe_d)
            with m.Elif(g_cnt == 2):
                m.d.sync += [g_q0.eq(g_q1), g_q1.eq(g_pipe_d)]

        rst = ResetSignal()
        with m.If(~rst):
            m.d.comb += [
                Assert(~dut.overflow_err),
                Assert(dut.dn_valid == g_dn_valid),
            ]
            with m.If(g_dn_valid):
                m.d.comb += Assert(dut.dn_data == g_dn_data)

        return m


def _tool_env() -> Dict[str, str]:
    env = os.environ.copy()
    extra_dirs: List[str] = []
    oss_bin = Path.home() / "opt" / "oss-cad-suite" / "bin"
    if oss_bin.is_dir():
        extra_dirs.append(str(oss_bin))
    venv_bin = Path(sys.executable).parent
    if venv_bin.is_dir():
        extra_dirs.append(str(venv_bin))
    cur_path = env.get("PATH", "")
    path_parts = [p for p in extra_dirs + ([cur_path] if cur_path else []) if p]
    env["PATH"] = os.pathsep.join(path_parts)
    return env


def _find_formal_yosys_tools() -> Tuple[str, str]:
    env_yosys = os.environ.get("YOSYS_BIN")
    env_smtbmc = os.environ.get("YOSYS_SMTBMC_BIN")
    if env_yosys and env_smtbmc and Path(env_yosys).exists() and Path(env_smtbmc).exists():
        return env_yosys, env_smtbmc

    oss_bin = Path.home() / "opt" / "oss-cad-suite" / "bin"
    if (oss_bin / "yosys").exists() and (oss_bin / "yosys-smtbmc").exists():
        return str(oss_bin / "yosys"), str(oss_bin / "yosys-smtbmc")

    nat_yosys = shutil.which("yosys")
    nat_smtbmc = shutil.which("yosys-smtbmc")
    if nat_yosys and nat_smtbmc:
        return nat_yosys, nat_smtbmc

    venv_bin = Path(sys.executable).parent
    if (venv_bin / "yowasp-yosys").exists() and (venv_bin / "yowasp-yosys-smtbmc").exists():
        return str(venv_bin / "yowasp-yosys"), str(venv_bin / "yowasp-yosys-smtbmc")

    yw_yosys = shutil.which("yowasp-yosys")
    yw_smtbmc = shutil.which("yowasp-yosys-smtbmc")
    if yw_yosys and yw_smtbmc:
        return yw_yosys, yw_smtbmc

    raise FileNotFoundError("Neither native yosys (>= 0.40) + yosys-smtbmc nor yowasp-yosys found.")


def _find_native_yosys_for_synth(fallback: str) -> str:
    """Locate a native Yosys for synth_ecp5, preferring the pinned oss-cad-suite.

    CAP-005's score is a cell count, so it is only meaningful alongside the
    exact binary that produced it (issue #19). scripts/install_formal_eda.sh
    installs that binary; YOSYS_BIN still overrides for a deliberate experiment.
    """
    env_yosys = os.environ.get("YOSYS_BIN")
    if env_yosys and Path(env_yosys).exists():
        return env_yosys
    pinned_root = Path(os.environ.get("WINGNUT_EDA_ROOT", str(Path.home() / ".cache" / "wingnut-eda")))
    for candidate in (
        pinned_root / "oss-cad-suite" / "bin" / "yosys",
        Path.home() / "opt" / "oss-cad-suite" / "bin" / "yosys",
    ):
        if candidate.exists():
            return str(candidate)
    return shutil.which("yosys") or fallback


def format_vcd_trace_for_agent(vcd_path: Path) -> str:
    """Format a counterexample `.vcd` into a compact cycle table readable by an AI coding agent."""
    lines = vcd_path.read_text(encoding="utf-8").splitlines()
    id_to_name: Dict[str, str] = {}
    wanted = {
        "rst", "up_valid", "up_ready", "pipe_valid",
        "dn_valid", "dn_ready", "fifo_count", "credits", "overflow_err",
    }
    for ln in lines:
        if ln.startswith("$var"):
            parts = ln.split()
            if len(parts) >= 5:
                vid, vname = parts[3], parts[4]
                if vname in wanted and vid not in id_to_name:
                    id_to_name[vid] = vname

    cur_t = None
    cur_v: Dict[str, Any] = {}
    snaps: List[Tuple[int, Dict[str, Any]]] = []
    for ln in lines:
        if ln.startswith("#"):
            if cur_t is not None:
                snaps.append((cur_t, dict(cur_v)))
            cur_t = int(ln[1:])
        elif ln.startswith("b"):
            val, vid = ln[1:].split()
            if vid in id_to_name:
                cur_v[id_to_name[vid]] = int(val, 2) if set(val) <= {"0", "1"} else val
        elif ln and ln[0] in "01xz" and len(ln) >= 2:
            val, vid = ln[0], ln[1:].strip()
            if vid in id_to_name:
                cur_v[id_to_name[vid]] = int(val) if val in "01" else val
    if cur_t is not None:
        snaps.append((cur_t, dict(cur_v)))

    cols = ["rst", "up_valid", "up_ready", "pipe_valid", "dn_valid", "dn_ready", "fifo_count", "credits", "overflow_err"]
    out = [
        "Step | " + " | ".join(f"{c:>10}" for c in cols),
        "-" * 114,
    ]
    seen_steps = set()
    for ts, vals in snaps:
        if ts % 10 == 0:
            st = ts // 10
            if st not in seen_steps:
                seen_steps.add(st)
                out.append(f"{st:>4} | " + " | ".join(f"{str(vals.get(c, '?')):>10}" for c in cols))
    return "\n".join(out)


def verify_and_synthesize_skid(
    factory: Callable[[], Elaboratable],
    bmc_depth: int = 12,
    induction_k: int = 6,
    run_ecp5_synth: bool = True,
) -> Dict[str, Any]:
    """Run unbounded protocol k-induction + 12-cycle data-equivalence BMC + Lattice ECP5 synthesis."""
    yosys_bin, smtbmc_bin = _find_formal_yosys_tools()
    nat_yosys = _find_native_yosys_for_synth(yosys_bin)
    tool_env = _tool_env()

    proto_h = SkidProtocolInductionHarness(factory(), width=8)
    proto_il = rtlil.convert(
        proto_h,
        name="skid_proto_top",
        ports=[proto_h.up_valid, proto_h.up_data, proto_h.dn_ready],
    )

    data_h = SkidDataBmcHarness(factory(), width=8)
    data_il = rtlil.convert(
        data_h,
        name="skid_data_top",
        ports=[data_h.up_valid, data_h.up_data, data_h.dn_ready],
    )

    dut_synth = factory()
    dut_ports = [
        dut_synth.up_valid, dut_synth.up_ready, dut_synth.up_data,
        dut_synth.dn_valid, dut_synth.dn_ready, dut_synth.dn_data,
        dut_synth.pipe_valid, dut_synth.fifo_count, dut_synth.credits, dut_synth.overflow_err,
    ]
    dut_il = rtlil.convert(dut_synth, name="credit_skid_buffer", ports=dut_ports)

    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="wingnut_formal_rtl_") as tmpd:
        work = Path(tmpd)
        (work / "proto.il").write_text(proto_il, encoding="utf-8")
        (work / "data.il").write_text(data_il, encoding="utf-8")
        (work / "dut.il").write_text(dut_il, encoding="utf-8")

        for stem, top in [("proto", "skid_proto_top"), ("data", "skid_data_top")]:
            prep = subprocess.run(
                [
                    yosys_bin, "-q", "-p",
                    f"read_rtlil {stem}.il; chformal -lower; prep -top {top}; write_smt2 -wires {stem}.smt2",
                ],
                cwd=str(work),
                env=tool_env,
                capture_output=True,
                text=True,
            )
            if prep.returncode != 0:
                raise RuntimeError(f"Yosys formal lowering failed on {stem}:\n{prep.stderr}")

        # 1. Protocol BMC + Unbounded Temporal k-Induction
        cex_vcd = work / "cex_proto.vcd"
        bmc_p = subprocess.run(
            [smtbmc_bin, "-s", "z3", "-t", str(bmc_depth), "--dump-vcd", str(cex_vcd), "proto.smt2"],
            cwd=str(work),
            env=tool_env,
            capture_output=True,
            text=True,
        )
        if bmc_p.returncode != 0:
            return {
                "formal_passed": False,
                "stage_failed": "PROTOCOL_BMC",
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "counterexample_table": format_vcd_trace_for_agent(cex_vcd) if cex_vcd.exists() else "",
            }

        ind_p = subprocess.run(
            [smtbmc_bin, "-s", "z3", "-i", "-t", str(induction_k), "proto.smt2"],
            cwd=str(work),
            env=tool_env,
            capture_output=True,
            text=True,
        )
        if ind_p.returncode != 0:
            return {
                "formal_passed": False,
                "stage_failed": "PROTOCOL_K_INDUCTION",
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "induction_stdout": ind_p.stdout,
            }

        # 2. Black-Box Golden Shadow Queue Data-Equivalence BMC (depth = 12 cycles, symbolic 8-bit data)
        cex_data = work / "cex_data.vcd"
        bmc_d = subprocess.run(
            [smtbmc_bin, "-s", "z3", "-t", str(bmc_depth), "--dump-vcd", str(cex_data), "data.smt2"],
            cwd=str(work),
            env=tool_env,
            capture_output=True,
            text=True,
        )
        if bmc_d.returncode != 0:
            return {
                "formal_passed": False,
                "stage_failed": "DATA_INTEGRITY_BMC",
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "counterexample_table": format_vcd_trace_for_agent(cex_data) if cex_data.exists() else "",
            }

        formal_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        ecp5_cells: Dict[str, int] = {}
        synth_ms = 0.0

        if run_ecp5_synth:
            t_syn = time.perf_counter()
            subprocess.run(
                [yosys_bin, "-q", "-p", "read_rtlil dut.il; chformal -remove; write_verilog -noattr dut_clean.v"],
                cwd=str(work),
                env=tool_env,
                check=True,
            )
            syn = subprocess.run(
                [nat_yosys, "-p", "read_verilog dut_clean.v; synth_ecp5 -top credit_skid_buffer; stat"],
                cwd=str(work),
                env=tool_env,
                capture_output=True,
                text=True,
                check=True,
            )
            synth_ms = round((time.perf_counter() - t_syn) * 1000.0, 2)
            for cell_name in ("LUT4", "TRELLIS_FF", "PFUMX", "L6MUX21", "CCU2C", "MULT18X18D", "DP16KD"):
                # Yosys 'stat' prints the count first and the cell name second
                # ("   57   LUT4"); older releases printed name-then-count. Accept both.
                m_cell = re.search(
                    rf"^\s*(\d+)\s+{cell_name}\s*$", syn.stdout, flags=re.MULTILINE
                ) or re.search(
                    rf"^\s*{cell_name}\s+(\d+)\s*$", syn.stdout, flags=re.MULTILINE
                )
                if m_cell:
                    ecp5_cells[cell_name] = int(m_cell.group(1))
            if ecp5_cells.get("LUT4", 0) <= 0:
                raise RuntimeError(
                    f"ECP5 synthesis via '{nat_yosys}' produced no LUT4 statistics (parsed {ecp5_cells}). "
                    "A native Yosys binary (such as oss-cad-suite) is required for synth_ecp5."
                )

    return {
        "formal_passed": True,
        "bmc_depth": bmc_depth,
        "k_induction_depth": induction_k,
        "formal_check_ms": formal_ms,
        "ecp5_synth_ms": synth_ms,
        "ecp5_cells": ecp5_cells,
    }
