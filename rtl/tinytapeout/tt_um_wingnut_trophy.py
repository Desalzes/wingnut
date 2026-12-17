# SPDX-License-Identifier: Apache-2.0 AND SHL-2.1
"""Tiny Tapeout 1x1 ASIC Silicon Trophy Wrapper (`tt_um_desalzes_wingnut_trophy`).

Wraps Wingnut's formally k-induction-verified 2-slot credit-skid controller
(`VerifiedCreditSkidBuffer`, CAP-005) around a 4-mode compact streaming datapath
(pass-through, dual 4-input LUT4 nibble S-box, carry-gated 4-bit subword lane,
and GF(2^8) CRC step) following the strict 24-pin Tiny Tapeout interface.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from amaranth import Cat, ClockDomain, Const, Elaboratable, Module, Mux, Signal
from amaranth.back import rtlil

from wingnut_formal.rtl_lib.credit_skid_buffer import (
    VerifiedCreditSkidBuffer,
    _find_formal_yosys_tools,
    _find_native_yosys_for_synth,
    _tool_env,
)


def _nibble_sbox(n: Any) -> Any:
    return Cat(
        n[0] ^ n[1],
        n[1] ^ n[2],
        n[2] ^ (n[0] & n[3]),
        n[3] ^ (n[1] & n[2]),
    )


def ref_nibble_sbox(n: int) -> int:
    """Bit-exact Python reference for the 4-input LUT4 nibble S-box."""
    b0 = (n >> 0) & 1
    b1 = (n >> 1) & 1
    b2 = (n >> 2) & 1
    b3 = (n >> 3) & 1
    return (b0 ^ b1) | ((b1 ^ b2) << 1) | ((b2 ^ (b0 & b3)) << 2) | ((b3 ^ (b1 & b2)) << 3)


def ref_trophy_transform(ui_in: int, mode: int, crc_state: int) -> Tuple[int, int]:
    """Return (transformed_byte, next_crc_state) matching WingnutTinyTapeoutTrophy."""
    ui_in &= 0xFF
    mode &= 0x3
    crc_state &= 0xFF
    if mode == 0:
        return ui_in, crc_state
    if mode == 1:
        lo = ref_nibble_sbox(ui_in & 0xF)
        hi = ref_nibble_sbox((ui_in >> 4) & 0xF)
        return (hi << 4) | lo, crc_state
    if mode == 2:
        lo = ((ui_in & 0xF) + ((ui_in >> 4) & 0xF)) & 0xF
        hi = (ui_in & 0xF) ^ ((ui_in >> 4) & 0xF)
        return (hi << 4) | lo, crc_state
    msb = (crc_state >> 7) & 1
    shifted = ((crc_state << 1) & 0xFF) | msb
    next_crc = shifted ^ (0x1D if msb else 0x00) ^ ui_in
    return next_crc & 0xFF, next_crc & 0xFF


class WingnutTinyTapeoutTrophy(Elaboratable):
    """Tiny Tapeout 1x1 ASIC top module implementing a verified credit-skid streaming ALU."""

    TOP_NAME = "tt_um_desalzes_wingnut_trophy"

    def __init__(self, fault_inject: bool = False) -> None:
        self.fault_inject = fault_inject

        self.ui_in = Signal(8)
        self.uo_out = Signal(8)
        self.uio_in = Signal(8)
        self.uio_out = Signal(8)
        self.uio_oe = Signal(8)
        self.ena = Signal(1)
        self.clk = Signal(1)
        self.rst_n = Signal(1)

    def ports(self) -> List[Signal]:
        return [
            self.ui_in,
            self.uo_out,
            self.uio_in,
            self.uio_out,
            self.uio_oe,
            self.ena,
            self.clk,
            self.rst_n,
        ]

    def elaborate(self, platform: Any) -> Module:
        m = Module()

        m.domains.sync = cd_sync = ClockDomain("sync")
        m.d.comb += [
            cd_sync.clk.eq(self.clk),
            cd_sync.rst.eq((~self.rst_n) | (~self.ena)),
        ]

        skid = m.submodules.skid = VerifiedCreditSkidBuffer(width=8)

        up_valid = self.uio_in[0]
        dn_ready = self.uio_in[1]
        mode = self.uio_in[2:4]

        crc_state = Signal(8, init=0xA5)
        next_crc = Signal(8)
        tx_byte = Signal(8)

        m.d.comb += next_crc.eq(
            Cat(crc_state[7], crc_state[0:7]) ^ Mux(crc_state[7], Const(0x1D, 8), Const(0x00, 8)) ^ self.ui_in
        )

        with m.Switch(mode):
            with m.Case(0):
                m.d.comb += tx_byte.eq(self.ui_in)
            with m.Case(1):
                m.d.comb += tx_byte.eq(
                    Cat(_nibble_sbox(self.ui_in[0:4]), _nibble_sbox(self.ui_in[4:8]))
                )
            with m.Case(2):
                m.d.comb += tx_byte.eq(
                    Cat((self.ui_in[0:4] + self.ui_in[4:8])[0:4], self.ui_in[0:4] ^ self.ui_in[4:8])
                )
            with m.Case(3):
                m.d.comb += tx_byte.eq(next_crc)

        with m.If(skid.up_valid & skid.up_ready & (mode == 3)):
            m.d.sync += crc_state.eq(next_crc)

        m.d.comb += [
            skid.up_valid.eq(up_valid),
            skid.dn_ready.eq(dn_ready),
            skid.up_data.eq(tx_byte ^ (1 if self.fault_inject else 0)),
            self.uio_oe.eq(0xF0),
            self.uio_out.eq(Cat(Const(0, 4), skid.up_ready, skid.dn_valid, skid.credits[0:2])),
            self.uo_out.eq(Mux(skid.dn_valid, skid.dn_data, 0)),
        ]

        return m


def _find_any_yosys() -> Tuple[str, bool]:
    """Return (yosys_bin, is_native_bool)."""
    env_y = os.environ.get("YOSYS_BIN")
    if env_y and Path(env_y).exists():
        return env_y, True
    oss_y = Path.home() / "opt" / "oss-cad-suite" / "bin" / "yosys"
    if oss_y.exists():
        return str(oss_y), True
    sys_y = shutil.which("yosys")
    if sys_y:
        return sys_y, True
    try:
        y_bin, _ = _find_formal_yosys_tools()
        is_nat = "yowasp" not in Path(y_bin).name
        return y_bin, is_nat
    except FileNotFoundError:
        pass
    yw = Path(sys.executable).parent / "yowasp-yosys"
    if yw.exists():
        return str(yw), False
    yw_which = shutil.which("yowasp-yosys")
    if yw_which:
        return yw_which, False
    raise FileNotFoundError("No Yosys binary found to export Tiny Tapeout Verilog.")


def _parse_stat_cells(stdout: str) -> Dict[str, int]:
    cells: Dict[str, int] = {}
    in_cells = False
    for ln in stdout.splitlines():
        if re.match(r"^\s*\d+\s+cells\s*$", ln):
            in_cells = True
            continue
        if in_cells:
            m = re.match(r"^\s*(\d+)\s+(\S+)\s*$", ln)
            if m:
                cells[m.group(2)] = int(m.group(1))
            elif ln.strip() == "" or ln.strip().startswith("==="):
                in_cells = False
    return cells


def export_tinytapeout_project(out_dir: Path | str) -> Dict[str, Any]:
    """Emit Tiny Tapeout src/ Verilog, info.yaml, docs/info.md, and check 1x1 ASIC cell budget."""
    out_path = Path(out_dir).resolve()
    src_dir = out_path / "src"
    docs_dir = out_path / "docs"
    src_dir.mkdir(parents=True, exist_ok=True)
    docs_dir.mkdir(parents=True, exist_ok=True)

    dut = WingnutTinyTapeoutTrophy(fault_inject=False)
    il_text = rtlil.convert(dut, name=dut.TOP_NAME, ports=dut.ports())

    yosys_bin, is_native = _find_any_yosys()
    nat_yosys = _find_native_yosys_for_synth(yosys_bin)
    if "yowasp" not in Path(nat_yosys).name:
        is_native = True
    tool_env = _tool_env()

    v_out = src_dir / f"{dut.TOP_NAME}.v"
    with tempfile.TemporaryDirectory(prefix="wingnut_tt_") as tmpd:
        work = Path(tmpd)
        il_file = work / "trophy.il"
        il_file.write_text(il_text, encoding="utf-8")

        yosys_emit_cmd = (
            f"read_rtlil trophy.il; "
            f"proc; "
            f"setattr -unset init */w:*; "
            f"opt_clean; "
            f"write_verilog -noattr {dut.TOP_NAME}.v"
        )
        subprocess.run(
            [yosys_bin, "-Q", "-T", "-p", yosys_emit_cmd],
            cwd=str(work),
            env=tool_env,
            capture_output=True,
            text=True,
            check=True,
        )
        v_text = (work / f"{dut.TOP_NAME}.v").read_text(encoding="utf-8")
        v_out.write_text(v_text, encoding="utf-8")

        if re.search(r"\breg\b[^;]*=", v_text):
            raise RuntimeError("Generated ASIC Verilog unexpectedly retains reg power-on initializers.")

        dff_count = 0
        latch_count = 0
        logic_cells = 0
        cells: Dict[str, int] = {}
        if is_native:
            syn_cmd = (
                f"read_rtlil trophy.il; "
                f"synth -flatten -top {dut.TOP_NAME}; "
                f"abc -g NAND; "
                f"stat"
            )
            syn = subprocess.run(
                [nat_yosys, "-Q", "-T", "-p", syn_cmd],
                cwd=str(work),
                env=tool_env,
                capture_output=True,
                text=True,
                check=True,
            )
            cells = _parse_stat_cells(syn.stdout)
            for cname, cnt in cells.items():
                if "DLATCH" in cname:
                    latch_count += cnt
                elif "DFF" in cname:
                    dff_count += cnt
                else:
                    logic_cells += cnt
            if latch_count != 0:
                raise RuntimeError(f"Tiny Tapeout ASIC check failed: inferred {latch_count} latches: {cells}")
            if not (0 < dff_count <= 160):
                raise RuntimeError(f"Tiny Tapeout 1x1 DFF budget check failed: dff_count={dff_count} ({cells})")
            if logic_cells <= 0:
                raise RuntimeError(f"Tiny Tapeout synthesis stripped combinational logic: {cells}")

    info_yaml = f"""---
project:
  title: "Wingnut Credit-Skid Streaming ALU Trophy"
  author: "Desalzes (Project Wingnut)"
  discord: ""
  description: "Formally k-induction-verified 2-slot credit-skid streaming controller and 4-mode LUT4/subword/GF(2^8) datapath."
  language: "Amaranth HDL -> Verilog"
  clock_hz: 50000000
  tiles: "1x1"
  top_module: "{dut.TOP_NAME}"
  source_files:
    - "{dut.TOP_NAME}.v"

pinout:
  ui[0]: "in_byte[0]"
  ui[1]: "in_byte[1]"
  ui[2]: "in_byte[2]"
  ui[3]: "in_byte[3]"
  ui[4]: "in_byte[4]"
  ui[5]: "in_byte[5]"
  ui[6]: "in_byte[6]"
  ui[7]: "in_byte[7]"

  uo[0]: "out_byte[0]"
  uo[1]: "out_byte[1]"
  uo[2]: "out_byte[2]"
  uo[3]: "out_byte[3]"
  uo[4]: "out_byte[4]"
  uo[5]: "out_byte[5]"
  uo[6]: "out_byte[6]"
  uo[7]: "out_byte[7]"

  uio[0]: "up_valid (input)"
  uio[1]: "dn_ready (input)"
  uio[2]: "mode[0] (input)"
  uio[3]: "mode[1] (input)"
  uio[4]: "up_ready (output)"
  uio[5]: "dn_valid (output)"
  uio[6]: "credits[0] (output)"
  uio[7]: "credits[1] (output)"

yaml_version: 6
"""
    (out_path / "info.yaml").write_text(info_yaml, encoding="utf-8")

    info_md = """## How it works

This Tiny Tapeout `1x1` tile wraps Project Wingnut's formally verified
2-slot credit-skid buffer (`CAP-005`, proved by unbounded Z3 k-induction)
around a 4-mode 8-bit streaming ALU (`uio_in[3:2]`):

- `00`: pass-through
- `01`: dual 4-input LUT4 nibble S-box transform
- `10`: carry-gated 4-bit subword add and nibble XOR
- `11`: GF(2^8) running polynomial feedback step (reset seed `0xA5`)

All registers share `clk` and synchronous active-low reset (`~rst_n | ~ena`).

## How to test

1. Hold `rst_n = 0` with `ena = 1` for at least 2 clock cycles, then drive `rst_n = 1`.
2. Observe `uio_out[4]` (`up_ready = 1`) and `uio_out[7:6]` (`credits = 2`).
3. Present input bytes on `ui_in[7:0]` with `uio_in[0] = 1` (`up_valid`) and select mode on `uio_in[3:2]`.
4. Assert or toggle `uio_in[1]` (`dn_ready`) to verify stall-safe lossless delivery on `uo_out[7:0]` when `uio_out[5]` (`dn_valid`) is high.
"""
    (docs_dir / "info.md").write_text(info_md, encoding="utf-8")

    return {
        "status": "TINY_TAPEOUT_BUNDLE_READY",
        "top_module": dut.TOP_NAME,
        "out_dir": str(out_path),
        "verilog_file": str(v_out),
        "tiles": "1x1",
        "clock_hz": 50000000,
        "native_synth_checked": is_native,
        "dff_count": dff_count,
        "latch_count": latch_count,
        "logic_cells": logic_cells,
        "cells": cells,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Export Tiny Tapeout 1x1 ASIC bundle for Wingnut.")
    parser.add_argument("--out-dir", default="build/tinytapeout", help="Output Tiny Tapeout bundle directory.")
    args = parser.parse_args(argv)
    summary = export_tinytapeout_project(Path(args.out_dir))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
