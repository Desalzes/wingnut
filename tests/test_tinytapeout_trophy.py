# SPDX-License-Identifier: Apache-2.0
"""Simulation and export tests for the Tiny Tapeout 1x1 Wingnut trophy module."""

from __future__ import annotations

import random
import re
import tempfile
import unittest
from pathlib import Path

try:
    from amaranth.sim import Simulator

    from rtl.tinytapeout.tt_um_wingnut_trophy import (
        WingnutTinyTapeoutTrophy,
        _find_any_yosys,
        export_tinytapeout_project,
        ref_trophy_transform,
    )

    AMARANTH_AVAILABLE = True
except ImportError:
    AMARANTH_AVAILABLE = False


def _has_yosys() -> bool:
    if not AMARANTH_AVAILABLE:
        return False
    try:
        _find_any_yosys()
        return True
    except FileNotFoundError:
        return False


def _simulate_trophy(fault_inject: bool, cycles: int, seed: int = 20261217) -> tuple[list[int], list[int]]:
    dut = WingnutTinyTapeoutTrophy(fault_inject=fault_inject)
    rng = random.Random(seed)
    expected_q: list[int] = []
    expected_stream: list[int] = []
    observed_stream: list[int] = []
    crc_state = 0xA5
    total_clks = cycles + 10

    sim = Simulator(dut)

    async def clk_proc(ctx) -> None:
        for _ in range(total_clks):
            ctx.set(dut.clk, 0)
            await ctx.delay(5e-9)
            ctx.set(dut.clk, 1)
            await ctx.delay(5e-9)

    async def tb(ctx) -> None:
        nonlocal crc_state
        ctx.set(dut.rst_n, 0)
        ctx.set(dut.ena, 1)
        ctx.set(dut.ui_in, 0)
        ctx.set(dut.uio_in, 0)
        for _ in range(2):
            await ctx.posedge(dut.clk)
            await ctx.delay(1e-10)
            if ctx.get(dut.uio_oe) != 0xF0:
                raise AssertionError(f"Expected uio_oe=0xF0, got 0x{ctx.get(dut.uio_oe):02x}")

        ctx.set(dut.rst_n, 1)

        for step in range(cycles + 6):
            if step < cycles:
                ui_val = rng.randrange(0, 256)
                up_valid = 1 if step == 0 else rng.randint(0, 1)
                dn_ready = rng.randint(0, 1)
                mode = step % 4 if step < 8 else rng.randint(0, 3)
            else:
                ui_val = 0
                up_valid = 0
                dn_ready = 1
                mode = 0

            ctx.set(dut.ui_in, ui_val)
            ctx.set(dut.uio_in, up_valid | (dn_ready << 1) | (mode << 2))
            await ctx.delay(1e-10)

            uio_out = ctx.get(dut.uio_out)
            up_ready = (uio_out >> 4) & 1
            dn_valid = (uio_out >> 5) & 1
            uo_out = ctx.get(dut.uo_out)

            if ctx.get(dut.uio_oe) != 0xF0:
                raise AssertionError(f"uio_oe drifted from 0xF0 to 0x{ctx.get(dut.uio_oe):02x}")

            if dn_valid:
                observed_stream.append(uo_out)
                if dn_ready and expected_q:
                    expected_q.pop(0)
            elif uo_out != 0:
                raise AssertionError(f"Expected uo_out=0 when dn_valid=0, got {uo_out}")

            if up_valid and up_ready:
                tx_b, crc_state = ref_trophy_transform(ui_val, mode, crc_state)
                expected_q.append(tx_b)
                expected_stream.append(tx_b)

            await ctx.posedge(dut.clk)

    sim.add_process(clk_proc)
    sim.add_testbench(tb)
    sim.run()
    return expected_stream, observed_stream


@unittest.skipUnless(AMARANTH_AVAILABLE, "amaranth not installed")
class TestTinyTapeoutTrophy(unittest.TestCase):
    def test_streaming_all_modes_with_backpressure_matches_python_reference(self) -> None:
        # Compare per-pop outputs cleanly across 40 randomized cycles
        dut = WingnutTinyTapeoutTrophy(fault_inject=False)
        rng = random.Random(20261217)
        expected_q: list[int] = []
        crc_state = 0xA5
        popped_actual: list[int] = []
        popped_expected: list[int] = []

        sim = Simulator(dut)

        async def clk_proc(ctx) -> None:
            for _ in range(52):
                ctx.set(dut.clk, 0)
                await ctx.delay(5e-9)
                ctx.set(dut.clk, 1)
                await ctx.delay(5e-9)

        async def tb(ctx) -> None:
            nonlocal crc_state
            ctx.set(dut.rst_n, 0)
            ctx.set(dut.ena, 1)
            ctx.set(dut.ui_in, 0)
            ctx.set(dut.uio_in, 0)
            for _ in range(2):
                await ctx.posedge(dut.clk)
                await ctx.delay(1e-10)
                self.assertEqual(ctx.get(dut.uio_oe), 0xF0)
                self.assertEqual((ctx.get(dut.uio_out) >> 4) & 1, 1)
                self.assertEqual((ctx.get(dut.uio_out) >> 5) & 1, 0)

            ctx.set(dut.rst_n, 1)
            for step in range(46):
                if step < 40:
                    ui_val = rng.randrange(0, 256)
                    up_valid = 1 if (step < 8 or rng.random() < 0.75) else 0
                    dn_ready = rng.randint(0, 1)
                    mode = step % 4 if step < 8 else rng.randint(0, 3)
                else:
                    ui_val = 0
                    up_valid = 0
                    dn_ready = 1
                    mode = 0

                ctx.set(dut.ui_in, ui_val)
                ctx.set(dut.uio_in, up_valid | (dn_ready << 1) | (mode << 2))
                await ctx.delay(1e-10)

                uio_out = ctx.get(dut.uio_out)
                up_ready = (uio_out >> 4) & 1
                dn_valid = (uio_out >> 5) & 1
                uo_out = ctx.get(dut.uo_out)
                self.assertEqual(ctx.get(dut.uio_oe), 0xF0)

                if dn_valid:
                    self.assertGreater(len(expected_q), 0)
                    self.assertEqual(uo_out, expected_q[0])
                    if dn_ready:
                        popped_actual.append(uo_out)
                        popped_expected.append(expected_q.pop(0))
                else:
                    self.assertEqual(uo_out, 0)

                if up_valid and up_ready:
                    tx_b, crc_state = ref_trophy_transform(ui_val, mode, crc_state)
                    expected_q.append(tx_b)

                await ctx.posedge(dut.clk)

        sim.add_process(clk_proc)
        sim.add_testbench(tb)
        sim.run()
        self.assertEqual(expected_q, [])
        self.assertGreaterEqual(len(popped_actual), 15)
        self.assertEqual(popped_actual, popped_expected)

    def test_fault_injection_negative_control_is_caught(self) -> None:
        expected_stream, observed_stream = _simulate_trophy(fault_inject=True, cycles=12, seed=99)
        self.assertTrue(expected_stream and observed_stream)
        self.assertNotEqual(observed_stream[0], expected_stream[0])

    @unittest.skipUnless(_has_yosys(), "Yosys binary not installed")
    def test_export_tinytapeout_1x1_bundle_and_asic_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            summary = export_tinytapeout_project(Path(tmpd))
            self.assertEqual(summary["status"], "TINY_TAPEOUT_BUNDLE_READY")
            v_text = Path(summary["verilog_file"]).read_text(encoding="utf-8")
            self.assertIn("module tt_um_desalzes_wingnut_trophy", v_text)
            for port_name in ("ui_in", "uo_out", "uio_in", "uio_out", "uio_oe", "ena", "clk", "rst_n"):
                self.assertIn(port_name, v_text)
            self.assertIsNone(re.search(r"\breg\b[^;]*=", v_text))

            info_yaml = (Path(tmpd) / "info.yaml").read_text(encoding="utf-8")
            self.assertIn("yaml_version: 6", info_yaml)
            self.assertIn('tiles: "1x1"', info_yaml)
            self.assertIn('top_module: "tt_um_desalzes_wingnut_trophy"', info_yaml)

            info_md = (Path(tmpd) / "docs" / "info.md").read_text(encoding="utf-8")
            self.assertIn("## How it works", info_md)
            self.assertIn("## How to test", info_md)

            if summary["native_synth_checked"]:
                self.assertEqual(summary["latch_count"], 0)
                self.assertGreater(summary["dff_count"], 0)
                self.assertLessEqual(summary["dff_count"], 160)
                self.assertGreater(summary["logic_cells"], 0)


if __name__ == "__main__":
    unittest.main()
