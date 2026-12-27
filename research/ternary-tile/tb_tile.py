"""Cocotb bridge for the pinned EXP-068 generated Verilog."""

import json
from pathlib import Path
import subprocess
import sys

import cocotb
from cocotb.triggers import Timer
from cocotb_tools import runner

from simulation import SEED, exercise


@cocotb.test()
async def streamed_tile(dut):
    dut.clk.value = 0
    sequence = exercise()
    step = next(sequence)
    while True:
        rst, valid, word, ready = step
        dut.rst.value = rst
        dut.i_valid.value = valid
        dut.i_data.value = word
        dut.o_ready.value = ready
        await Timer(10, unit="ns")
        # Capture settled handshakes immediately before raising the clock.
        # Reading after nonblocking writes would observe the following cycle.
        output_valid = int(dut.o_valid.value)
        sample = (int(dut.i_ready.value), output_valid,
                  dut.o_data.value.to_signed() if output_valid else 0)
        dut.clk.value = 1
        await Timer(10, unit="ns")
        dut.clk.value = 0
        try:
            step = sequence.send(sample)
        except StopIteration as done:
            report = done.value
            break
    report.update(cocotb=cocotb.__version__,
                  verilator=subprocess.check_output(["verilator", "--version"], text=True).strip())
    Path("measurements.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    source, top = sys.argv[1:]
    runner.MAX_PARALLEL_BUILD_JOBS = 2
    sim = runner.get_runner("verilator")
    out = Path.cwd()
    # Preserve generated-Verilog width and one-hot case warnings in build.log.
    sim.build(sources=[source], hdl_toplevel=top, build_dir=out / "obj",
              build_args=["-Wno-fatal"], timescale=("1ns", "1ps"), log_file=out / "build.log")
    xml = sim.test(test_module="tb_tile", hdl_toplevel=top, seed=SEED,
                   test_dir=out, log_file=out / "test.log")
    if runner.get_results(xml) != (1, 0):
        raise SystemExit("expected one passing cocotb test")
