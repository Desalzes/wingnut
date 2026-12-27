"""Validate source traces and cross-check both full Verilator replays."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import implementation as p
from monitor import Monitor, check_faults
import stimulus

TOOLS = {"libexec/verilator_bin": "1f99525a4e7bd1770871787de38772b0b27b28f2ced860ddd664538a778dda79",
         "bin/verilator": "40857ad61d850ea2306b8060f2cb4ea69b4b7db681f111ed0a6ec3f8ee56215d",
         "bin/tabbypy3": "76e89d5ea37ccf68a852116ed48c364e28cc69e193b769faa431bec7f7883684"}
VERSIONS = dict(verilator="Verilator 5.055 devel rev v5.054-642-g84128b1b7 (mod)",
                cocotb="2.1.0.dev0+41564633")


def check_internal(path, offers, replies):
    samples = []
    monitor = Monitor()
    for line, drive, reply in zip(path.read_text().splitlines(), offers, replies, strict=True):
        s = json.loads(line, object_pairs_hook=p.unique)
        monitor.step(**s)
        io = stimulus.vectors((s["rst"], s["i_valid"], s["i_data"], s["o_ready"]),
                              (s["i_ready"], s["o_valid"], s["o_data"]))
        if io != (drive, reply):
            raise ValueError("Internal samples from a different capture")
        samples.append(s)
    summary = monitor.finish()
    if summary["completed"] != 5 or summary["aborts"] != 5:
        raise ValueError("Incomplete monitor coverage")
    return summary, check_faults(samples)


def check_completion(folder, edges):
    root = ElementTree.parse(folder / "results.xml")
    tests = root.findall(".//testcase")
    seeds = root.findall(".//property[@name='random_seed']")
    if (len(seeds) != 1 or seeds[0].get("value") != str(p.SPEC["fixture_seed"]) or len(tests) != 1
            or tests[0].get("name") != "overlap_frames" or tests[0].get("classname") != "tb_overlap"
            or len(tests[0]) or float(tests[0].get("sim_time_ns")) != 20 * edges
            or (folder / "test.log").read_text().count("TESTS=1 PASS=1 FAIL=0 SKIP=0") != 1):
        raise ValueError("Bad simulation completion")


def check_arm(name, build, source, folder):
    offers = (folder / "offers.hex").read_text().splitlines(keepends=True)
    replies = (folder / "rtl.trace").read_text().splitlines(keepends=True)
    result = stimulus.validate_trace(name, offers, replies)
    p.same(p.load(folder / "result.json"), dict(result, **VERSIONS), "cocotb counters")
    check_completion(folder, len(replies))
    command = (folder / "obj/Vtop__verFiles.dat").read_text().splitlines()[1]
    verilog = build / name / "ternary_tile.v"
    if not (command.endswith(f' {verilog}"') and "--top-module ternary_tile " in command
            and "-Wno-fatal --timescale 1ns/1ps " in command):
        raise ValueError("Unexpected Verilator command")
    for a, b in (("offers.hex", "offers.hex"), ("source.trace", "rtl.trace")):
        if (source / a).read_bytes() != (folder / b).read_bytes():
            raise ValueError(f"Source and Verilator disagree on {b}")
    files = ["offers.hex", "source.trace"]
    controls = [stimulus.fault(name, offers, replies)]
    if name == "pairs":
        files.append("internal.jsonl")
        result["monitor"], extra = check_internal(source / "internal.jsonl", offers, replies)
        controls.extend(extra)
    result.update(edges=len(offers), negative_controls=controls, sha256=p.hashes(source, files))
    p.same(p.load(source / "result.json"), result, "source and Verilator evidence")
    return dict(result, verilog_sha256=p.flow.sha(verilog), **VERSIONS)


def run(build, source, out, suite, recheck):
    p.same(p.hashes(suite, TOOLS), TOOLS, "simulation tools")
    sources = p.check_sources(build)
    if not recheck:
        out.mkdir(parents=True)
    results = {}
    for name in p.VARIANTS:
        folder = out / name
        if not recheck:
            folder.mkdir()
            with (folder / "runner.log").open("x") as log:
                subprocess.run([suite / "bin/tabbypy3", HERE / "tb_overlap.py",
                                build / name / "ternary_tile.v", name],
                               env={**os.environ, "PATH": str(suite / "bin") + os.pathsep + os.environ["PATH"]},
                               cwd=folder, stdout=log, stderr=subprocess.STDOUT, timeout=600, check=True)
        result = check_arm(name, build, source / name, folder)
        results[name] = result
        print(name, result["edges"], [f["cycles"] for f in result["frames"]], flush=True)
    p.same(p.check_sources(build), sources, "sources during simulation")
    for k in ("input_sha256", "checked_output_sha256"):
        p.same(results["tree"][k], results["pairs"][k], k)
    bundle = dict(arms=results, sources=sources, protocol_sha256=p.PROTOCOL_SHA, tools=TOOLS,
                  code=p.hashes(HERE, ("tb_overlap.py", "rtl_check.py", "source_check.py",
                                       "stimulus.py", "design.py", "monitor.py")))
    if recheck:
        p.same(p.load(out / "simulation.json"), bundle, "simulation evidence")
    else:
        p.flow.save(out / "simulation.json", bundle)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("build", "source", "suite", "out"):
        parser.add_argument("--" + option, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--recheck", action="store_true")
    run(**vars(parser.parse_args()))
