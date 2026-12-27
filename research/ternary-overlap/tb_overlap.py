"""Run the pinned Verilator environment and log every settled pre-edge handshake."""

import json
import os
from pathlib import Path
import subprocess
import sys

import cocotb
from cocotb.triggers import Timer
from cocotb_tools import runner

import stimulus


@cocotb.test()
async def overlap_frames(dut):
    sequence = stimulus.run(os.environ["WINGNUT_DESIGN"])
    command = next(sequence)
    dut.clk.value = 0
    with Path("offers.hex").open("x") as inputs, Path("rtl.trace").open("x") as outputs:
        while True:
            rst, valid, data, ready = command
            dut.rst.value = rst
            dut.i_valid.value = valid
            dut.i_data.value = data
            dut.o_ready.value = ready
            await Timer(10, unit="ns")
            active = int(dut.o_valid.value)
            reply = (int(dut.i_ready.value), active, dut.o_data.value.to_signed() if active else 0)
            drive, read = stimulus.vectors(command, reply)
            inputs.write(drive)
            outputs.write(read)
            dut.clk.value = 1
            await Timer(10, unit="ns")
            dut.clk.value = 0
            try:
                command = sequence.send(reply)
            except StopIteration as done:
                result = done.value
                break
    result.update(cocotb=cocotb.__version__,
                  verilator=subprocess.check_output(["verilator", "--version"], text=True).strip())
    with Path("result.json").open("x") as f:
        json.dump(result, f, sort_keys=True, indent=2)
        f.write("\n")


if __name__ == "__main__":
    source, name = sys.argv[1:]
    os.environ["WINGNUT_DESIGN"] = name
    runner.MAX_PARALLEL_BUILD_JOBS = 2
    sim = runner.get_runner("verilator")
    out = Path.cwd()
    sim.build(sources=[source], hdl_toplevel="ternary_tile", build_dir=out / "obj",
              build_args=["-Wno-fatal"], timescale=("1ns", "1ps"), log_file=out / "build.log")
    xml = sim.test(test_module="tb_overlap", hdl_toplevel="ternary_tile",
                   seed=stimulus.SPEC["fixture_seed"], test_dir=out, log_file=out / "test.log")
    if runner.get_results(xml) != (1, 0):
        raise SystemExit("Expected one successful test")
