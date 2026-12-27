"""Verify the published EXP-076 records and recompute the timing decision offline."""

from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parents[1] / "snax-ecp5/route")]
from collect import canonical, require
import stage
from inspect_route import CAPACITY, CLOCK

LABS = ("01", "02")
ARMS = ("A", "B")
SEEDS = (1, 2, 3, 4, 5)
PINS = {
    "preflight": "b807888ff6c98bb00f8a00c0b6831fc9f4ba820d2ee5c165c6d4385ffaa1125d",
    "maps": "98ebbfb3a542146325e8a51042223e33affe373d4d0a892c2d2db69923f08f81",
    "sealed": "6d045bb27972807e2fddbd10820e434d89ce44cf67f2852734a9c9e64cee0f50",
    "results": "4eec1b2f3c18b5296cd8981ee600dc9ef8d19535be7857c3b7e170061c54c75e",
    "paths": "1643500028eac86f2c660f36dbadb59f9e95970ce419d120d1cfb940bb4d2f4b",
}


def load():
    return {k: json.loads(stage.pinned(HERE / (k + ".json"), h)) for k, h in PINS.items()}


def digest(obj):
    return sha256(canonical(obj)).hexdigest()


def expand(entries, row):
    edge = "posedge " + CLOCK
    require([(a, b) for a, b, _, _ in entries] ==
            [(edge, edge), ("<async>", edge), (edge, "<async>")], "clock domains")
    paths = []
    for start, end, point, steps in entries:
        chain = []
        for kind, delay, cell, port, x, y, *net in steps:
            require(kind in ("clk-to-q", "logic", "routing", "source", "setup") and
                    type(delay) in (int, float) and math.isfinite(delay) and
                    len(net) == int(kind == "routing"), "timing arc")
            endpoint = dict(cell=cell, port=port, loc=[x, y])
            item = {"from": point, "to": endpoint, "type": kind, "delay": delay}
            if net:
                item["net"] = net[0]
            point = endpoint
            chain.append(item)
        require(chain and chain[0]["type"] == ("clk-to-q" if start == edge else "source") and
                chain[-1]["type"] == ("setup" if end == edge else "routing"), "path direction")
        paths.append({"from": start, "to": end, "path": chain})
    require(digest(paths) == row["paths_sha256"], "timing path digest")
    internal = paths[0]["path"]
    total = math.fsum(s["delay"] for s in internal)
    wires = math.fsum(s["delay"] for s in internal if s["type"] == "routing")
    critical = {"from": internal[0]["from"], "to": internal[-1]["to"], "delay_ns": total,
                "routing_ns": wires, "logic_ns": total - wires, "segments": len(internal),
                "sha256": digest(internal)}
    mhz = row["achieved_MHz"]
    require(critical == row["critical_path"] and type(mhz) is float and mhz > 0 and
            math.isclose(total, 1000 / mhz, rel_tol=1e-6), "frequency or critical path")


def check_map(lab, arm, record, old, controls, seal):
    prefix = f"{lab}/{arm}/"
    test = controls["builds"][arm]
    require(test["observations"] == old["builds"][arm]["observations"] and
            record["host"] == test["observations"]["host"], "RTL or mapped host mismatch")
    for key in ("host", "internal"):
        require(controls["files"][prefix + key + ".log"] == test["observations"][key]["log"],
                "RTL log digest")
    require(test["inputs"]["variant"] == arm and test["inputs"]["protocol"] == stage.PROTOCOL,
            "design binding")
    expected = test["inputs"]["sha256"] | {
        "program.txt": test["program"], "host.log": record["host"]["log"],
        "mapped.json": record["json_sha256"], "mapped.v": record["verilog_sha256"],
        "cells.v": record["cells_sha256"]}
    expected.update({name + ".exit": sha256(b"0\n").hexdigest()
                     for name in ("synth", "dump", "build", "replay")})
    require(all(seal[prefix + k] == h for k, h in expected.items()), "mapping input or output")
    raw = record["raw"]
    require(all(type(v) is int and v >= 0 for v in raw.values()) and
            raw["DP16KD"] == 18 and raw["PDPW16KD"] == raw["MULT18X18D"] == raw["ALU54B"] == 0
            and record["memory"] == dict(clock_bit=2, dp16kd=18, widths={"36": 18}), "RAM inference")


def resources(row, raw):
    counts, modes = row["counts"], row["comb_modes"]
    require(set(counts) == set(CAPACITY) and
            all(type(n) is int and 0 <= n <= CAPACITY[k] for k, n in counts.items()) and
            row["utilization"] == {k: dict(used=counts[k], available=v) for k, v in CAPACITY.items()},
            "device capacity")
    require(set(modes) == {"LOGIC", "CCU2", "DPRAM", "RAMW_BLOCK"} and
            all(type(n) is int and n >= 0 for n in modes.values()) and
            sum(modes.values()) == counts["TRELLIS_COMB"] and
            modes["LOGIC"] == raw["LUT4"] and modes["DPRAM"] == raw["TRELLIS_DPR16X4"] * 4 and
            modes["RAMW_BLOCK"] == counts["TRELLIS_RAMW"] * 2 and
            counts["TRELLIS_RAMW"] == raw["TRELLIS_DPR16X4"] and counts["TRELLIS_IO"] == 137 and
            counts["DCCA"] == 1 and all(counts[k] == raw[k] for k in
                 ("TRELLIS_FF", "DP16KD", "MULT18X18D", "ALU54B")), "packed inventory")


def summary(rows):
    require(len(rows) == 5 and all(type(row["seed"]) is int and row["seed"] == i and
            row["clock"] == CLOCK and row["target_MHz"] == 50 and
            row["pass"] is (row["achieved_MHz"] >= 50) for i, row in zip(SEEDS, rows)), "timing rows")
    numbers = [r["achieved_MHz"] for r in rows]
    return dict(min_MHz=min(numbers), median_MHz=median(numbers), max_MHz=max(numbers),
                misses=[dict(seed=i, shortfall_MHz=50-n) for i, n in enumerate(numbers, 1) if n < 50])


def decision(routes):
    require(set(routes) == set(LABS) and all(set(build) == set(ARMS) for build in routes.values()) and
            routes["01"] == routes["02"], "missing builds or placement drift")
    stats = {i: {a: summary(routes[i][a]) for a in ARMS} for i in LABS}
    misses = {a: sum(len(v[a]["misses"]) for v in stats.values()) for a in ARMS}
    status = "INCONCLUSIVE" if misses["A"] else ("FALSIFIED" if misses["B"] else "SUPPORTED_IN_TIER")
    return dict(outcome=status, misses=misses, by_build=stats)


def delta(a, b):
    require(set(a) == set(b), "count keys")
    return {k: b[k] - v for k, v in a.items()}


def check(preflight, maps, sealed, results, paths):
    old = json.loads(stage.pinned(stage.OLD / "evidence/record.json", stage.PARENT))["preflight"]
    kit = {k: sha256(b).hexdigest() for k, b in stage.expected().items()}
    require(kit == preflight["kit"] and all(preflight[k] == old[k] for k in
            ("guard", "warnings", "suite", "recovery")), "staged kit or control mismatch")
    require(len(sealed) == 264 and len(maps["files"]) == 121 and
            sealed["maps.json"] == PINS["maps"] and sealed["results.json"] == PINS["results"]
            and all(sealed[k] == h for k, h in maps["files"].items()), "raw manifest")
    builds = maps["records"]
    require(set(builds) == set(LABS) and set(builds["01"]) == set(ARMS) and
            builds["01"] == builds["02"], "mapped designs differ")
    routes = results["routes"]
    grade = decision(routes)
    require(grade == results["grade"], "decision drift")
    require(set(paths) == {a + str(i) for a in ARMS for i in SEEDS}, "path coverage")
    pins = routes["01"]["A"][0]["pads_sha256"]
    for lab in LABS:
        for arm in ARMS:
            mapped = builds[lab][arm]
            check_map(lab, arm, mapped, old, preflight, sealed)
            for row in routes[lab][arm]:
                n = row["seed"]
                root = f"{lab}/{arm}/seed-{n}/"
                rc = b"0\n" if row["pass"] else b"1\n"
                require(sealed[root + "nextpnr.exit"] == sha256(rc).hexdigest() and
                        sealed[root + "design.config"] == row["config_sha256"] and
                        row["pads_sha256"] == pins, "routing status, configuration or pin drift")
                for key in ("report.json", "routed.json", "design.config"):
                    require(sealed[root + key] == sealed[f"01/{arm}/seed-{n}/{key}"], "raw route drift")
                expand(paths[arm + str(n)], row)
                resources(row, mapped["raw"])
    raw = delta(*(builds["01"][a]["raw"] for a in ARMS))
    packed = [dict(seed=a["seed"], packed=delta(a["counts"], b["counts"]),
                   comb_modes=delta(a["comb_modes"], b["comb_modes"]))
              for a, b in zip(routes["01"]["A"], routes["01"]["B"], strict=True)]
    require(results["raw_delta"] == raw and results["placement_delta"] == packed, "resource deltas")
    return dict(outcome=grade["outcome"], misses=grade["misses"], raw_delta=raw,
                routed_designs=20, checked_paths=60, maps=4, original_files=len(sealed))


if __name__ == "__main__":
    print(json.dumps(check(**load()), sort_keys=True, indent=2))
