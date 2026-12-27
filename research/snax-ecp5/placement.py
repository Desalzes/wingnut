"""Run the locked seed matrix and apply the H2.12 reference condition."""

from math import isfinite
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mapping
from preflight import LABS, VARIANTS, command
from route.inspect_route import inspect_route
from source import SPEC, digest, require

SEEDS = SPEC["seeds"]
TARGET = SPEC["target"]["MHz"]


def argv(suite, seed):
    require(type(seed) is int and seed in SEEDS, "seed")
    return [str(suite / "bin/nextpnr-ecp5"), "--25k", "--package", "CABGA381",
            "--speed", "6", "--freq", "50", "--seed", str(seed), "--json", "../mapped.json",
            "--lpf", "../pins.lpf", "--report", "report.json", "--textcfg", "design.config",
            "--write", "routed.json"]


def one(folder, seed, suite, mapped, lpf, launch):
    case = folder / f"seed-{seed}"
    args = argv(suite, seed)
    if launch:
        require(digest(folder / "mapped.json") == mapped["json_sha256"]
                and digest(folder / "pins.lpf") == lpf, "route inputs")
        case.mkdir()
        command(case, "nextpnr", args, SPEC["placement_timeout_seconds"], allowed=(0, 1))
    code = mapping.record(case, "nextpnr", args, (0, 1))
    row = inspect_route(case, seed, code)
    require(row["counts"]["DP16KD"] == mapped["raw"]["DP16KD"], "packed RAM count")
    return row


def differences(ref, test):
    return {k: test.get(k, 0) - ref.get(k, 0) for k in sorted(ref.keys() | test.keys())}


def summarize(rows):
    require(len(rows) == len(SEEDS) and
            all(type(row["seed"]) is int and row["seed"] == seed
                for seed, row in zip(SEEDS, rows)), "seed coverage")
    values = []
    for row in rows:
        f = row["achieved_MHz"]
        require(type(f) in (int, float) and isfinite(f) and f > 0 and row["target_MHz"] == TARGET
                and row["pass"] is (f >= TARGET), "frequency classification")
        values.append(f)
    return dict(min_MHz=min(values), median_MHz=median(values), max_MHz=max(values),
                misses=[dict(seed=r["seed"], shortfall_MHz=TARGET - r["achieved_MHz"])
                        for r in rows if not r["pass"]])


def decision(routes):
    """Malformed or incomplete evidence raises, leaving no grade."""
    require(sorted(routes) == LABS and all(sorted(build) == VARIANTS for build in routes.values()),
            "build coverage")
    fhz = {lab: {v: summarize(routes[lab][v]) for v in VARIANTS} for lab in LABS}
    require(routes[LABS[0]] == routes[LABS[1]], "placement or timing drift")
    misses = {v: sum(len(fhz[lab][v]["misses"]) for lab in LABS) for v in VARIANTS}
    if misses["A"]:
        outcome = "INCONCLUSIVE"
    elif misses["B"]:
        outcome = "FALSIFIED"
    else:
        outcome = "SUPPORTED_IN_TIER"
    return dict(outcome=outcome, misses=misses, by_build=fhz)


def matrix(out, suite, maps, lpf, launch):
    routes = {}
    for lab in LABS:
        routes[lab] = {}
        for v in VARIANTS:
            rows = []
            for i, seed in enumerate(SEEDS):
                row = one(out / lab / v, seed, suite, maps[lab][v], lpf, launch)
                if lab != LABS[0]:
                    require(row == routes[LABS[0]][v][i], "placement or timing drift")
                rows.append(row)
                if launch:
                    print("checked route", lab, v, seed, row["achieved_MHz"], file=sys.stderr,
                          flush=True)
            routes[lab][v] = rows
    grade = decision(routes)
    ref, test = (maps[LABS[0]][v]["raw"] for v in VARIANTS)
    delta = [dict(seed=a["seed"], packed=differences(a["counts"], b["counts"]),
                  comb_modes=differences(a["comb_modes"], b["comb_modes"]))
             for a, b in zip(routes[LABS[0]]["A"], routes[LABS[0]]["B"], strict=True)]
    return dict(grade=grade, raw_delta=differences(ref, test), placement_delta=delta, routes=routes)
