"""Audit EXP-069 with pinned control, strict integer products and complete replay."""

import argparse
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import implementation as impl
from implementation import SPEC, VARIANTS, PRIOR, load, same, require, flow
import mapped
import rtl_check
import stimulus

# Use the first study's accounting and location checker without changing its code.
for file, digest in {
    "report.py": "7b6719d7b2b2b0c27e6a23b43f6b456da88a4e4ce4ea67b2413912db52d9d5d6",
    "collect.py": "8957e383d29715ee39e72ee34ad923d73f554b5b1bc2b40f4ab84b853921840a",
    "source_paths.py": "d6e72330a6ecbc2504c1f9658ef1381624949f50692ebe58775557615c1007c7",
}.items():
    impl.pinned(PRIOR / file, digest)
import report as prior
import source_paths

EVIDENCE = HERE / "evidence"
FILES = {"simulation.json": "e1203505e7cb3e119e08c177e87c02c2d9029752300ad4625f57455d0017cc78",
         "mapped.json": "d43cd64bf09cd600e54f521d8176de9eec216e124b1eb22edc252880d298097a",
         "physical.json": "e0d45ba80492aef27951f94cb267e39b8f9b1f34060a9b7e9d02d76406159aff"}


def tables():
    same(impl.hashes(EVIDENCE, FILES), FILES, "original captures")
    return tuple(load(EVIDENCE / name) for name in FILES)


def placements(physical):
    same(physical["spec"], SPEC, "protocol")
    same(physical["failed"], [], "failures")
    same(physical["incomplete"], [], "incomplete placements")
    same(physical["tools"], impl.REFERENCE["tools"], "toolchain")
    same(physical["pins"], impl.REFERENCE["pins"], "pin policy")
    same(physical["variants"], list(VARIANTS), "designs")
    same(physical["implementation_sha256"], flow.sha(HERE / "implementation.py"), "driver")
    same(physical["description_sha256"], impl.DESCRIPTION_SHA, "description")
    same(physical["flow_sha256"], SPEC["reference_flow_sha256"], "flow")
    result = {k: {} for k in VARIANTS}
    for row in physical["corners"]:
        name, seed = row["variant"], row["seed"]
        require(name in result and type(seed) is int and seed in SPEC["seeds"]
                and seed not in result[name], "invalid or repeated placement")
        same(row["internal_seed"], impl.INTERNAL_SEEDS[seed], "routed seed")
        same([row["errors"], row["synth_status"], row["route_status"]], [[], 0, 0], "failed run")
        mhz = SPEC["target"]["MHz"]
        fmax = row["fmax_mhz"]
        require(row["clock"] == "$glbnet$clk$TRELLIS_IO_IN" and row["constraint_mhz"] == mhz
                and type(fmax) in (int, float) and math.isfinite(fmax) and fmax >= mhz, "timing")
        prior.hashes(row["synth_sha256"], ["ternary_tile.il", "mapped.json", "mapped.v", "synth.log"])
        prior.hashes(row["sha256"], ["design.config", "report.json", "routed.json", "route.log"])
        if name == "tree":
            ref = next(r for r in impl.REFERENCE["corners"] if r["variant"] == name and r["seed"] == seed)
            for k in ("mapped", "packed", "comb_modes"):
                same(row[k], ref[k], "EXP-068 reference " + k)
        result[name][seed] = row
    require(all(set(v) == set(SPEC["seeds"]) for v in result.values()), "missing placement")
    return result


def frames(name, src, net):
    for field in ("variant", "edges", "aborts", "frames", "input_sha256", "checked_output_sha256"):
        same(src[field], net[field], "mapped " + field)
    same(src["variant"], name, "arm")
    same(src["aborts"], list(stimulus.ABORTS), "abort coverage")
    for tool, expected in rtl_check.VERSIONS.items():
        same(src[tool], expected, tool)
    for key, digest in src["sha256"].items():
        same(net["sha256"][key], digest, key)
    for trace in ("rtl.trace", "mapped.trace"):
        same(net["sha256"][trace], src["sha256"]["source.trace"], trace)
    names = ["observed output bit"]
    if name == "pairs":
        names.extend(["flipped overlap read bank", "repeated stale issue word"])
    controls = src["negative_controls"]
    same([r["name"] for r in controls], names, "fault inventory")
    require(all(r["expected_failure_detected"] is True and r["detail"] for r in controls), "fault missed")
    same(net["negative_controls"], {"mapped": controls[0], "rtl": controls[0]}, "mapped controls")
    records = src["frames"]
    same([r["name"] for r in records], list(stimulus.NAMES), "frame inventory")
    cycles = records[0]["cycles"]
    for i, (r, seed) in enumerate(zip(records, (None, None, None, *SPEC["stall_seeds"]), strict=True)):
        gaps, holds = stimulus.stalls(seed)
        same([r[k] for k in ("inputs", "outputs", "gaps", "holds")],
             [2112, 256, sum(gaps), sum(holds)], "frame counts")
        require(type(r["cycles"]) is int and r["cycles"] >= 2112 + 256 + sum(gaps) + sum(holds),
                "invalid frame duration")
        if seed is None:
            same(r["cycles"], cycles, "continuous cycles")
        if name == "pairs":
            monitor = src["monitor"]
            state = monitor["frames"][i]
            same([state[k] for k in ("loads", "builds", "issues", "pushes", "outputs", "cycles",
                                     "input_gaps", "input_wait", "output_wait")],
                 [64, 512, 2048, 2048, 256, r["cycles"], r["gaps"], r["input_wait"], r["holds"]],
                 "independent monitor")
            require(0 < state["max_count"] <= SPEC["max_queued"], "unsafe occupancy")
    if name == "pairs":
        same([monitor[k] for k in ("aborts", "completed", "resets", "edges")] + [len(monitor["frames"])],
             [5, 5, 7, src["edges"], 5], "internal coverage")
    else:
        same(cycles, 2370, "EXP-068 tree cycles")
    return cycles


def analyze(sim, net, physical):
    for table in (sim, net, physical):
        same(table["protocol_sha256"], impl.PROTOCOL_SHA, "protocol hash")
    same(sim["sources"], physical["sources"], "same RTL")
    same(sim["tools"], rtl_check.TOOLS, "Verilator")
    same(sim["code"], impl.hashes(HERE, ("tb_overlap.py", "rtl_check.py", "source_check.py",
                                        "stimulus.py", "design.py", "monitor.py")), "source")
    same(net["checker_sha256"], flow.sha(HERE / "mapped.py"), "mapped checker")
    same(net["pins"], mapped.PINS, "mapped pins")
    same(net["toolchain"], load(PRIOR / "evidence/mapped.json")["toolchain"], "Icarus")
    same(SPEC["ebram_cost"], prior.SPEC["ebram_cost"], "EBR charge")
    for key in ("input_sha256", "checked_output_sha256"):
        same(sim["arms"]["tree"][key], sim["arms"]["pairs"][key], key)
    groups = placements(physical)
    designs = {}
    for name in VARIANTS:
        src = sim["arms"][name]
        raw, packed, synth = prior.resources(groups[name])
        cycles = frames(name, src, net[name])
        frozen = mapped.PAIR_FILES if name == "pairs" else impl.TREE_FILES
        for key in ("ternary_tile.il", "ternary_tile.v"):
            same(sim["sources"][name][key], frozen[key], key)
            same(net[name]["sha256"][key], frozen[key], "Icarus " + key)
        same(src["verilog_sha256"], frozen["ternary_tile.v"], "Verilator source")
        for key in ("mapped.v", "ternary_tile.il"):
            same(net[name]["sha256"][key], synth[key], "synthesized " + key)
        rates = [groups[name][seed]["fmax_mhz"] for seed in SPEC["seeds"]]
        area = [raw["LUT4"], packed["TRELLIS_COMB"], packed["DP16KD"]]
        designs[name] = dict(cycles=cycles, lut4=area[0], comb=area[1], ebr=area[2],
                             ff=packed["TRELLIS_FF"], dpr16x4=raw["TRELLIS_DPR16X4"],
                             cost=prior.costs(cycles, *area), edges=src["edges"],
                             fmax_mhz=rates, median_mhz=statistics.median(rates),
                             stress_cycles=[f["cycles"] for f in src["frames"][3:]])
    monitor = sim["arms"]["pairs"]["monitor"]
    misses = [f["schedule_misses"] for f in monitor["frames"]]
    predicted = designs["pairs"]["cycles"] == SPEC["expected_cycles"] and not any(misses)
    outcome = prior.decide(designs["tree"]["cost"], designs["pairs"]["cost"])
    return dict(outcome=outcome, designs=designs, predicted_schedule=predicted,
                schedule_misses=misses, max_queued=monitor["max_count"])


def locations(physical, folder, suite):
    """Check every raw hash before normalizing just the suite path in source locations."""
    cells = placements(physical)
    products = {}
    for name, group in cells.items():
        _, _, synth = prior.resources(group)
        products[name + "/mapped.json"] = synth["mapped.json"]
        for seed, row in group.items():
            for filename in ("routed.json", "report.json"):
                products[f"{name}/seed-{seed}/{filename}"] = row["sha256"][filename]
    result = {}
    for relative, digest in sorted(products.items()):
        data = (folder / relative).read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, f"raw hash mismatch in {relative}")
        result[relative] = source_paths.fingerprint(data, suite)
    return result


def comparable(captures):
    """Use only after checking the original hashes and source locations."""
    sim, net, physical = deepcopy(captures)
    for name in VARIANTS:
        # Contains the full local command and log hashes, checked at the original path.
        del net[name]["sha256"]["synth.json"]
    for row in physical["corners"]:
        del row["sha256"]["route.log"], row["synth_sha256"]["synth.log"]
        # Compared independently by locations(). Keep configurations and netlists.
        del row["sha256"]["report.json"], row["sha256"]["routed.json"]
        del row["synth_sha256"]["mapped.json"]
    return sim, net, physical


def recheck(build, source, simulation, physical, ic, suite):
    """Inspect retained raw artifacts without launching EDA executables."""
    rtl_check.run(build, source, simulation, suite, recheck=True)
    require(impl.run(build, suite, physical, recheck=True) == 0, "inconclusive implementation")
    mapped.run(build, physical, source, suite, ic, recheck=True)
    return load(simulation / "simulation.json"), load(ic / "mapped.json"), load(physical / "physical.json")


def verify(raw=None):
    expected = tables()
    decision = analyze(*expected)
    same(load(EVIDENCE / "comparison.json"), decision, "published result")
    path_file = EVIDENCE / "source-paths.json"
    impl.pinned(path_file, "fdaefa432669f4f80e085ac1aba81de3e7fca0cf43a4c458fff95b96e0b47dd0")
    if raw is not None:
        observed = recheck(**raw)
        same(analyze(*observed), decision, "replayed result")
        observed_locations = locations(observed[2], raw["physical"], raw["suite"])
        same(observed_locations, load(path_file), "replayed products with source locations")
        same(comparable(observed), comparable(expected), "portable fields")
    return decision


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("suite", "build", "source", "simulation", "physical", "ic"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve())
    args = {k: v for k, v in vars(parser.parse_args()).items() if v is not None}
    if args and len(args) != 6:
        parser.error("supply all six paths to check a raw replay, or none for the compact report")
    try:
        print(json.dumps(verify(args or None), sort_keys=True, indent=2))
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
        parser.error(f"cannot verify EXP-069: {exc}")
