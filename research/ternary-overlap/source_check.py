"""Exercise EXP-069 internal state with the Amaranth simulator, independently of netlist runs."""

import argparse
import hashlib
import json
from pathlib import Path

from amaranth import ClockDomain, Module, ResetSignal, Signal
from amaranth.sim import Simulator

from design import PairTile, reference_tree
from monitor import Monitor, check_faults
import stimulus


def run(name, directory):
    if name not in ("tree", "pairs"):
        raise ValueError("Unknown arm")
    directory.mkdir()
    top = Module()
    top.domains.sync = ClockDomain()
    rst = Signal()
    top.d.comb += ResetSignal().eq(rst)
    top.submodules.dut = dut = PairTile() if name == "pairs" else reference_tree()
    monitor = Monitor() if name == "pairs" else None
    probes = [getattr(dut, k) for k in dut.probes] if monitor else []
    sim = Simulator(top)
    sim.add_clock(20e-9)
    offers, replies, samples = [], [], []
    result = {}

    async def bench(ctx):
        driver = stimulus.run(name)
        cmd = next(driver)
        while True:
            reset, valid, word, ready = cmd
            for signal, value in zip([rst, dut.i_valid, dut.i_data, dut.o_ready], cmd, strict=True):
                ctx.set(signal, value)
            _, _, take, active, value, *observed = await ctx.tick().sample(
                dut.i_ready, dut.o_valid, dut.o_data, *probes)
            if monitor:
                row = dict(rst=reset, i_valid=valid, i_data=word, o_ready=ready,
                           i_ready=take, o_valid=active, o_data=value,
                           **dict(zip(dut.probes, observed, strict=True)))
                monitor.step(**row)
                samples.append(row)
            resp = (take, active, value)
            drive, read = stimulus.vectors(cmd, resp)
            offers.append(drive)
            replies.append(read)
            try:
                cmd = driver.send(resp)
            except StopIteration as done:
                result.update(done.value)
                return

    sim.add_testbench(bench)
    sim.run()
    if result != stimulus.validate_trace(name, offers, replies):
        raise ValueError("Source replay drift")
    (directory / "offers.hex").write_text("".join(offers))
    (directory / "source.trace").write_text("".join(replies))
    controls = [stimulus.fault(name, offers, replies)]
    if monitor:
        stats = monitor.finish()
        if stats["aborts"] != 5 or stats["completed"] != len(result["frames"]):
            raise ValueError("Lost abort or frame")
        for record, trace in zip(result["frames"], stats["frames"], strict=True):
            for a, b in (("cycles", "cycles"), ("gaps", "input_gaps"), ("holds", "output_wait"),
                         ("input_wait", "input_wait"), ("inputs", "inputs"), ("outputs", "outputs")):
                if record[a] != trace[b]:
                    raise ValueError(f"Monitor disagrees in {a}")
        (directory / "internal.jsonl").write_text(
            "".join(json.dumps(d, sort_keys=True, separators=(",", ":")) + "\n" for d in samples))
        result["monitor"] = stats
        controls.extend(check_faults(samples))
    result.update(edges=len(offers), negative_controls=controls, sha256={
        item.name: hashlib.sha256(item.read_bytes()).hexdigest() for item in sorted(directory.iterdir())})
    (directory / "result.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    out.mkdir(parents=True)
    for name in ("tree", "pairs"):
        result = run(name, out / name)
        print(name, [f["cycles"] for f in result["frames"]], result["checked_output_sha256"], flush=True)
