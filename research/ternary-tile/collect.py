"""Verify retained EXP-068 products and write the three portable JSON files.

python3 -IB collect.py --build BUILD --simulation SIM --flow FLOW --mapped MAPPED --out NEW
Run against the original raw directories. No EDA installation or tool invocation is needed.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import flow as physical
import mapped_check
import simulation as bench

TOOLS = dict(suite="20261216", libexec_sha256=physical.BINARIES, wrapper_sha256=physical.WRAPPERS,
             yosys="Yosys 0.72+19 (git sha1 d7ebcc3a7, Release, Clang /usr/bin/clang++ 21.1.8)",
             **{"nextpnr-ecp5": '"nextpnr-ecp5" -- Next Generation Place and Route (Version nextpnr-0.11.1-181-gd8576b42)'})
COCOTB = "2.1.0.dev0+41564633"
VERILATOR = "Verilator 5.055 devel rev v5.054-642-g84128b1b7 (mod)"
IVL_ID = "e27df4f44c02d9f478edda5cd2cb35d204a9475f213a1326c21ec829ffa251d2"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(items):
    result = dict(items)
    require(len(result) == len(items), "duplicate JSON key")
    return result


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def same(actual, expected, label):
    # Distinguish false, 0 and 0.0 in status, measurement and seed fields.
    require(json.dumps(actual, sort_keys=True, allow_nan=False) ==
            json.dumps(expected, sort_keys=True, allow_nan=False), f"inconsistent {label}")


def hashes(*files):
    return {p.name: physical.sha(p) for p in files}


def check_manifest(folder, build):
    manifest = load(folder / "manifest.json")
    require(physical.sha(physical.SPEC) == physical.PROTOCOL_SHA, "protocol changed")
    expected = dict(build=str(build), spec=load(physical.SPEC), protocol_sha256=physical.PROTOCOL_SHA,
                    flow_sha256=physical.sha(HERE / "flow.py"), tools=TOOLS, variants=list(physical.VARIANTS),
                    pins="automatic, no LPF or external I/O timing constraints")
    same(manifest, expected, "flow manifest or build")
    del manifest["build"]
    return manifest


def check_synth(folder, rtl, binaries):
    il, verilog = rtl / "ternary_tile.il", rtl / "ternary_tile.v"
    same(load(rtl / "source.json"), hashes(il, verilog), f"{rtl.name} source")
    require(physical.sha(il) == physical.sha(folder / il.name), "different RTLIL")
    command = [str(binaries / "yosys"), "-p", physical.SYNTH]
    require(physical.SYNTH in (folder / "synth.log").read_text(), "unexpected synthesis log")
    counts = physical.mapped_counts(folder)
    used = {kind for kind, count in counts.items() if count}
    required = {"LUT4", "CCU2C", "TRELLIS_FF", "TRELLIS_DPR16X4"}
    require(required <= used <= required | {"PFUMX", "L6MUX21"}, "unexpected mapped primitives")
    products = hashes(folder / il.name, folder / "mapped.v", folder / "mapped.json", folder / "synth.log")
    synth = dict(synth_status=0, errors=[], synth_command=command, mapped=counts, synth_sha256=products)
    same(load(folder / "synth.json"), synth, f"{rtl.name} synthesis")
    return synth


def check_corner(folder, variant, seed, binaries, synth, summary):
    command = [str(binaries / "nextpnr-ecp5"), "--json", "../mapped.json", "--25k",
               "--package", "CABGA381", "--speed", "6", "--freq", "50", "--seed", str(seed),
               "--report", "report.json", "--textcfg", "design.config", "--write", "routed.json"]
    route = physical.read_route(folder)
    require(route["clock"] == "$glbnet$clk$TRELLIS_IO_IN" and
            set(route["comb_modes"]) == {"LOGIC", "DPRAM", "CCU2", "RAMW_BLOCK"},
            "unexpected clock or packed mode")
    require(route["fmax_mhz"] >= 50 and not any(route["packed"][k] for k in physical.DSP),
            "failed timing or packed DSP")
    log = (folder / "route.log").read_text()
    logged = re.findall(r"^Info: Max frequency for clock '([^']+)': ([\d.]+) MHz \(PASS at 50.00 MHz\)", log, re.M)
    require("Info: Program finished normally." in log and len(logged) == 1 and
            logged[0][0] == route["clock"] and abs(float(logged[0][1])-route["fmax_mhz"]) <= 0.00501,
            f"{folder} final clock log")
    products = hashes(folder / "route.log", folder / "report.json", folder / "design.config", folder / "routed.json")
    expected = dict(synth, **route, variant=variant, seed=seed, tools=TOOLS, route_command=command,
                    route_status=0, sha256=products)
    same(load(folder / "corner.json"), expected, folder)
    same(summary, expected, f"summary {variant} seed {seed}")
    compact = {k: v for k, v in summary.items() if k not in ("tools", "route_command", "synth_command")}
    internal = load(folder / "routed.json")["modules"]["top"]["settings"]["seed"]
    require(re.fullmatch("[01]{64}", internal), "invalid internal seed")
    return compact, internal


def check_mapped(folder, variant, rtl, net, row):
    steps, frames = mapped_check.schedule(variant, smoke=False)
    offers = folder / "offers.hex"
    require(offers.read_bytes() == "".join(step.drive() for step in steps).encode(), "mapped fixture")
    direct, mapped = folder / "rtl.trace", folder / "mapped.trace"
    require(direct.read_bytes() == mapped.read_bytes(), "different RTL and mapped traces")
    samples = mapped.read_text().splitlines()
    mapped_check.verify(steps, samples)
    files = hashes(rtl / "ternary_tile.il", rtl / "ternary_tile.v", net / "mapped.v", net / "synth.json",
                   HERE / "mapped_bench.v", offers, direct, mapped)
    expected = dict(edges=len(steps), sha256=files, frames=mapped_check.measurements(frames, samples),
                    detected_error=mapped_check.fault_control(steps, samples))
    same(row, expected, f"{variant} mapped check")
    return expected["frames"][0]["cycles"]


def fixture():
    inputs, outputs = hashlib.sha256(), hashlib.sha256()
    for words, dots in bench.fixtures():
        for word in words:
            inputs.update(word.to_bytes(8, "little"))
        for value in dots:
            outputs.update(value.to_bytes(4, "little", signed=True))
    error = f"row 0: expected {dots[0]}, got {dots[0] ^ 1}"
    return dict(input_sha256=inputs.hexdigest(), result_sha256=outputs.hexdigest(), seed=bench.SEED,
                negative_controls=[dict(name="flipped output bit", expected_failure_detected=True, detail=error)])


def check_sim(folder, variant, rtl, cycles, oracle, suite):
    source = rtl / "ternary_tile.v"
    command = (folder / "obj/Vtop__verFiles.dat").read_text().splitlines()[1]
    package = suite / "lib/python3.11/site-packages" / f"cocotb-{COCOTB}-py3.11-linux-x64.egg/cocotb"
    expected = (f'C "-cc --exe -Mdir {folder}/obj --top-module ternary_tile --vpi --public-flat-rw '
                f'--prefix Vtop -o ternary_tile -LDFLAGS -Wl,-rpath,{package}/libs -L{package}/libs '
                f'-lcocotbvpi_verilator -Wno-fatal --timescale 1ns/1ps '
                f'{package}/share/lib/verilator/verilator.cpp {source}"')
    require(command == expected, "Verilator command or build")
    measurements = load(folder / "measurements.json")
    normal = dict(input_beats=2112, output_beats=256, input_wait=cycles-2370, cycles=cycles,
                  input_gaps=0, output_wait=0)
    stalled = measurements["frames"][-1]
    gaps, wait, blocked = (stalled[key] for key in ("input_gaps", "input_wait", "output_wait"))
    require(all(type(x) is int for x in (gaps, wait, blocked)) and gaps > 0 and blocked > 0 and
            0 <= wait <= normal["input_wait"], "invalid stall counters")
    frames = [dict(normal, name="canonical"), dict(normal, name="endpoints"),
              dict(normal, name="all_masks", input_gaps=gaps, input_wait=wait, output_wait=blocked,
                   cycles=2370+gaps+wait+blocked)]
    same(measurements, dict(oracle, frame_cycles=cycles, frames=frames, cocotb=COCOTB, verilator=VERILATOR),
         f"{variant} measurements")
    result = load(folder / "simulation.json")
    same(result, dict(measurements, variant=variant, top="ternary_tile", verilog_sha256=physical.sha(source)),
         f"{variant} simulation")
    xml = ET.parse(folder / "results.xml")
    cases = xml.findall(".//testcase")
    # Three resets, 37 partial transfers (two builds), and eight post-drain edges.
    edges = sum(f["cycles"] for f in frames) + 48 + 2 * (normal["input_wait"] // 64)
    require(len(cases) == 1 and cases[0].get("name") == "streamed_tile" and
            cases[0].get("classname") == "tb_tile" and len(cases[0]) == 0 and
            float(cases[0].get("sim_time_ns")) == edges * 20 and
            xml.find(f".//property[@name='random_seed'][@value='{bench.SEED}']") is not None and
            "TESTS=1 PASS=1 FAIL=0 SKIP=0" in (folder / "test.log").read_text(), "cocotb completion")
    return result


def collect(build, simulation, flow, mapped, out):
    require(not out.exists(), "output must be fresh")
    build, simulation = build.resolve(strict=True), simulation.resolve(strict=True)
    manifest = check_manifest(flow, build)
    summary = load(flow / "summary.json")
    rows = summary["corners"]
    seeds = manifest["spec"]["seeds"]
    same(summary, dict(corners=rows, failed=[], incomplete=[]), "flow completion")
    require(len(rows) == len(physical.VARIANTS)*len(seeds), "incomplete corners")
    binaries = Path(rows[0]["synth_command"][0]).parent
    require(binaries.is_absolute() and binaries.name == "bin", "suite executable directory")

    report_bytes = (mapped / "report.json").read_bytes()
    report = json.loads(report_bytes, object_pairs_hook=unique)
    identity = hashlib.sha256(json.dumps(report["toolchain"], sort_keys=True).encode()).hexdigest()
    require(identity == IVL_ID, "mapped toolchain")
    same(report, dict(smoke=False, toolchain=report["toolchain"], protocol_sha256=physical.PROTOCOL_SHA,
                      checker_sha256=physical.sha(HERE / "mapped_check.py"),
                      **{v: report[v] for v in physical.VARIANTS}), "full mapped report")

    manifest["corners"] = []
    results, oracle, states = {}, fixture(), {}
    for variant in physical.VARIANTS:
        rtl, net = build / variant, flow / variant
        synth = check_synth(net, rtl, binaries)
        cycles = check_mapped(mapped / variant, variant, rtl, net, report[variant])
        results[variant] = check_sim(simulation / variant, variant, rtl, cycles, oracle, binaries.parent)
        for seed in seeds:
            row = rows[len(manifest["corners"])]
            compact, state = check_corner(net / f"seed-{seed}", variant, seed, binaries, synth, row)
            require(states.setdefault(seed, state) == state, "unmatched routed seed")
            manifest["corners"].append(compact)
    require(len(set(states.values())) == len(seeds), "duplicate routed seeds")
    out.mkdir(parents=True)
    physical.save(out / "physical.json", manifest)
    physical.save(out / "simulation.json", results)
    (out / "mapped.json").write_bytes(report_bytes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("build", "simulation", "flow", "mapped", "out"):
        parser.add_argument("--"+option, type=Path, required=True)
    try:
        collect(**vars(parser.parse_args()))
    except (OSError, KeyError, IndexError, TypeError, ValueError, AttributeError, ET.ParseError) as exc:
        parser.error(str(exc))
