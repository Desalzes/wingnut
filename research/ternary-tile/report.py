"""Recheck the compact EXP-068 measurements without invoking synthesis or simulation."""

import argparse
from functools import cache
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect
import flow
import mapped_check
import simulation

SPEC = simulation.SPEC
VARIANTS = flow.VARIANTS
FILES = ("simulation.json", "mapped.json", "physical.json")
MHZ = SPEC["target"]["MHz"]


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hashes(values, names):
    require(values.keys() == set(names) and all(
        isinstance(s, str) and re.fullmatch("[0-9a-f]{64}", s) for s in values.values()),
        "Invalid artifact inventory")


def counts(values, names):
    require(set(names) <= values.keys() and all(type(n) is int and n >= 0
                                               for n in values.values()),
            "Invalid counts")


oracle = cache(collect.fixture)


def simulation_cycles(name, data):
    require(data["top"] == "ternary_tile" and data["variant"] == name
            and data["seed"] == SPEC["fixture_seed"], "Simulation identity mismatch")
    require(data["verilator"] == collect.VERILATOR and data["cocotb"] == collect.COCOTB,
            "Simulation version mismatch")
    collect.same({k: data[k] for k in oracle()}, oracle(), "simulation vectors or failure control")
    primary = data["frame_cycles"]
    require(type(primary) is int and primary > 0, "Invalid frame cycles")
    for label, frame in zip(("canonical", "endpoints", "all_masks"), data["frames"], strict=True):
        counts({k: v for k, v in frame.items() if k != "name"},
               ("input_beats", "output_beats", "input_gaps", "input_wait", "output_wait", "cycles"))
        require(frame["name"] == label and frame["input_beats"] == simulation.BEATS
                and frame["output_beats"] == SPEC["rows"], "Wrong frame")
        require(frame["cycles"] == simulation.BEATS + SPEC["rows"] + 2
                + frame["input_gaps"] + frame["input_wait"] + frame["output_wait"],
                "Frame accounting mismatch")
        if label == "all_masks":
            require(frame["input_gaps"] and frame["output_wait"]
                    and frame["input_wait"] <= data["frames"][0]["input_wait"], "Invalid stalled transfers")
        else:
            require(frame["cycles"] == primary and not frame["input_gaps"] and not frame["output_wait"],
                    "Unmatched unstalled frames")
    return primary


@cache
def expected_mapped(name):
    steps, frames = mapped_check.schedule(name, False)
    samples = [edge.observed() for edge in steps]
    drives = digest("".join(edge.drive() for edge in steps).encode())
    trace = digest("".join(s + "\n" for s in samples).encode())
    return (len(steps), mapped_check.measurements(frames, samples),
            mapped_check.fault_control(steps, samples), drives, trace)


def check_mapped(name, data, sim, synth):
    edges, frames, error, offers, trace = expected_mapped(name)
    require(data["edges"] == edges and data["frames"] == frames
            and frames[0]["cycles"] == sim["frame_cycles"]
            and data["detected_error"] == error, "Mapped control mismatch")
    found = data["sha256"]
    hashes(found, ("mapped_bench.v", "offers.hex", "rtl.trace", "mapped.trace",
                   "ternary_tile.il", "ternary_tile.v", "mapped.v", "synth.json"))
    require(found["mapped_bench.v"] == flow.sha(HERE / "mapped_bench.v")
            and found["offers.hex"] == offers and found["rtl.trace"] == found["mapped.trace"] == trace,
            "Mapped trace differs from the expected edge sequence")
    require(found["ternary_tile.v"] == sim["verilog_sha256"]
            and all(found[k] == synth[k] for k in ("ternary_tile.il", "mapped.v")),
            "Simulated, mapped and routed sources differ")


def inventory(physical):
    tools = physical["tools"]
    require(physical["spec"] == SPEC and physical["variants"] == list(VARIANTS)
            and physical["flow_sha256"] == flow.sha(HERE / "flow.py")
            and physical["protocol_sha256"] == flow.PROTOCOL_SHA == flow.sha(HERE / "protocol.json")
            and physical["pins"] == "automatic, no LPF or external I/O timing constraints",
            "Physical flow or protocol mismatch")
    collect.same(tools, collect.TOOLS, "Toolchain identity")
    by_design = {name: {} for name in VARIANTS}
    for row in physical["corners"]:
        name, seed = row["variant"], row["seed"]
        require(name in by_design and type(seed) is int and seed in SPEC["seeds"]
                and seed not in by_design[name], "Duplicate or unregistered placement")
        require(row["errors"] == [] and type(row["route_status"]) is int
                and type(row["synth_status"]) is int and row["route_status"] == row["synth_status"] == 0,
                "Failed build or placement")
        fmax = row["fmax_mhz"]
        require(row["clock"] == "$glbnet$clk$TRELLIS_IO_IN" and row["constraint_mhz"] == MHZ
                and type(fmax) in (int, float) and math.isfinite(fmax) and fmax >= MHZ,
                "Missing timing or clock target missed")
        hashes(row["synth_sha256"], ("mapped.v", "mapped.json", "synth.log", "ternary_tile.il"))
        hashes(row["sha256"], ("design.config", "report.json", "route.log", "routed.json"))
        by_design[name][seed] = row
    for placements in by_design.values():
        require(placements.keys() == set(SPEC["seeds"]), "Missing placement")
    return by_design


def resources(placements):
    first = placements[SPEC["seeds"][0]]
    for row in placements.values():
        for key in ("mapped", "packed", "comb_modes", "synth_sha256"):
            require(row[key] == first[key], f"Inconsistent {key} across placements")
    raw, packed, modes = (first[k] for k in ("mapped", "packed", "comb_modes"))
    counts(raw, flow.MAPPED)
    counts(packed, flow.PACKED)
    counts(modes, ("DPRAM", "RAMW_BLOCK", "CCU2", "LOGIC"))
    require(not any(raw[k] or packed[k] for k in flow.DSP), "DSP usage")
    require(raw["DP16KD"] + raw["PDPW16KD"] == packed["DP16KD"]
            and raw["TRELLIS_DPR16X4"] == packed["TRELLIS_RAMW"]
            and raw["TRELLIS_FF"] == packed["TRELLIS_FF"], "Memory or register inventory mismatch")
    require(modes["LOGIC"] == raw["LUT4"] > 0
            and modes["DPRAM"] == 4 * packed["TRELLIS_RAMW"]
            and modes["RAMW_BLOCK"] == 2 * packed["TRELLIS_RAMW"]
            and sum(modes.values()) == packed["TRELLIS_COMB"], "Packed site accounting mismatch")
    return raw, packed, first["synth_sha256"]


def costs(cycles, lut4, comb, ebr):
    require(all(type(n) is int and n > 0 for n in (cycles, lut4, comb))
            and type(ebr) is int and ebr >= 0, "Invalid area or cycle count")
    charge = SPEC["ebram_cost"] * ebr
    return {"raw": cycles * (lut4 + charge), "packed": cycles * (comb + charge)}


def decide(tree, table):
    wins = all(table[k] < tree[k] for k in ("raw", "packed"))
    return "SUPPORTED_IN_TIER" if wins else "FALSIFIED"


def summarize(sim, mapped, physical):
    require(sim.keys() == set(VARIANTS) and mapped["smoke"] is False
            and mapped["protocol_sha256"] == flow.PROTOCOL_SHA
            and mapped["checker_sha256"] == flow.sha(HERE / "mapped_check.py"),
            "Missing simulations or mapped checks")
    require(digest(json.dumps(mapped["toolchain"], sort_keys=True).encode()) == collect.IVL_ID,
            "Unexpected Icarus toolchain")
    placements = inventory(physical)
    metrics = {}
    for name in VARIANTS:
        cycles = simulation_cycles(name, sim[name])
        raw, packed, synth = resources(placements[name])
        check_mapped(name, mapped[name], sim[name], synth)
        fmax = [r["fmax_mhz"] for r in placements[name].values()]
        lut4, comb, ebr = raw["LUT4"], packed["TRELLIS_COMB"], packed["DP16KD"]
        metrics[name] = dict(cycles=cycles, lut4=lut4, comb=comb, ebr=ebr,
                             cost=costs(cycles, lut4, comb, ebr),
                             gops=round(2 * SPEC["rows"] * SPEC["columns"] * MHZ / (1000 * cycles), 6),
                             mhz_min_median_max=[round(v, 6) for v in (min(fmax), median(fmax), max(fmax))])
    tree = metrics["tree"]["cost"]
    for values in metrics.values():
        values["relative_efficiency"] = {k: round(tree[k] / v, 6) for k, v in values["cost"].items()}
    return dict(outcome=decide(tree, metrics[SPEC["primary"]]["cost"]), designs=metrics)


def read_tables(directory):
    return [collect.load(directory / file) for file in FILES]


def compare_replay(tables, reference):
    """Compare every seed and counter. Build-path-sensitive file digests can differ."""
    results = []
    for sim, mapped, physical in (tables, reference):
        metrics = summarize(sim, mapped, physical)
        counters = {name: sim[name]["frames"] for name in VARIANTS}
        rows = {f"{r['variant']}-{r['seed']}": {k: v for k, v in r.items()
                                             if k not in ("synth_sha256", "sha256")}
                for r in physical["corners"]}
        results.append((metrics, counters, rows))
    collect.same(*results, "per-seed or functional replay")
    return results[0][0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=HERE / "evidence")
    parser.add_argument("--compare", type=Path, help="Require agreement with this second measurement bundle")
    args = parser.parse_args()
    try:
        tables = read_tables(args.directory)
        report = compare_replay(tables, read_tables(args.compare)) if args.compare else summarize(*tables)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError) as exc:
        parser.error(f"INCONCLUSIVE: {exc}")
    print(json.dumps(report, indent=2, sort_keys=True))
