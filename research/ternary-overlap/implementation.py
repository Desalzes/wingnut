"""EXP-069 physical runner. Requires the registered source and Linux x64 suite.

python3 -IB implementation.py --build BUILD --suite OSS --out NEW
Repeat with --recheck to verify the saved products without executing any tools.
Raw files stay local. physical.json omits command and installation paths.
Only compare results on success and with independent functional controls.
"""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "ternary-tile"
VARIANTS = ("tree", "pairs")
PROTOCOL_SHA = "274f1e03ed9e4211191fbadfe9657b1794413a6dcaf14f83840f4e47917dd5a3"
DESCRIPTION_SHA = "6b7830b1fa7d9b7c23c6371908881fba8d718a046198ec4ff41bf11bff1935de"
PHYSICAL_SHA = "4b129c247a2ff8e22f7e7caa967fc7895e0d558793c805c6f2e1d9b67d473171"
MAPPED_SHA = "b299c2c562341574c17cda9f332dacd6d4e30b758016d2d18ad15923e60a4158"

# The pinned nextpnr stores its initialized state in settings.seed. These are
# the retained EXP-068 states, identical across all three designs for each seed.
INTERNAL_SEEDS = {
    1: "0000100000011111110100000010000100001110101100100101111000000000",
    2: "0001000000110110101000000100001000011110110001001011110000000011",
    3: "0001100000101001011100000110001100010000011101101110001000000011",
    4: "0000000001101010000000000110010000111000010000010101111010000110",
    5: "0000100001110101110100000100010100110110111100110000000010000110",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pinned(path, digest):
    content = path.read_bytes()
    require(hashlib.sha256(content).hexdigest() == digest, f"Changed pinned input {path.name}")
    return content


def load_flow():
    # Verify the sibling code before importing it. The original flow.run would
    # use all three older variants, so only reuse the tool and per-stage helpers.
    spec = json.loads(pinned(HERE / "protocol.json", PROTOCOL_SHA))
    pinned(HERE / "PROTOCOL.md", DESCRIPTION_SHA)
    for name, key in (("tile", "rtl"), ("simulation", "vectors"), ("flow", "flow")):
        pinned(PRIOR / f"{name}.py", spec[f"reference_{key}_sha256"])
    module = importlib.util.spec_from_file_location("exp068_flow", PRIOR / "flow.py")
    flow = importlib.util.module_from_spec(module)
    module.loader.exec_module(flow)
    return spec, flow


SPEC, flow = load_flow()
REFERENCE = json.loads(pinned(PRIOR / "evidence/physical.json", PHYSICAL_SHA))
TREE_FILES = json.loads(pinned(PRIOR / "evidence/mapped.json", MAPPED_SHA))["tree"]["sha256"]


def unique(items):
    result = dict(items)
    require(len(items) == len(result), "duplicate JSON field")
    return result


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def same(actual, expected, label):
    # Status false must not compare equal to exit code 0.
    require(json.dumps(actual, sort_keys=True, allow_nan=False) ==
            json.dumps(expected, sort_keys=True, allow_nan=False), f"mismatched {label}")


def hashes(folder, names):
    return {name: flow.sha(folder / name) for name in names}


def check_sources(build):
    sources = {}
    for variant in VARIANTS:
        folder = build / variant
        record = hashes(folder, ("ternary_tile.il", "ternary_tile.v"))
        same(load(folder / "source.json"), record, variant + " source hashes")
        if variant == "tree":
            same(record, {k: TREE_FILES[k] for k in record}, "EXP-068 tree")
        sources[variant] = record
    require(all(sources["tree"][k] != sources["pairs"][k] for k in sources["tree"]), "identical arms")
    return sources


def check_tools(suite, recheck):
    expected = REFERENCE["tools"]
    if recheck:
        same((suite / "VERSION").read_text().strip(), expected["suite"], "suite version")
        for part, key in (("bin", "wrapper_sha256"), ("libexec", "libexec_sha256")):
            same(hashes(suite / part, expected[key]), expected[key], part)
    else:
        same(flow.tool_info(suite), expected, "toolchain")
    return expected


def metadata(build, suite, recheck):
    return dict(spec=SPEC, protocol_sha256=PROTOCOL_SHA, description_sha256=DESCRIPTION_SHA,
                implementation_sha256=flow.sha(Path(__file__)), flow_sha256=flow.sha(PRIOR / "flow.py"),
                variants=list(VARIANTS), pins=REFERENCE["pins"], sources=check_sources(build),
                tools=check_tools(suite, recheck), build=str(build), suite=str(suite))


def launch(build, suite, out, manifest):
    out.mkdir(parents=True)
    flow.save(out / "manifest.json", manifest)
    rows, failed, incomplete = [], [], []
    for variant in VARIANTS:
        synth = flow.synthesize(build / variant / "ternary_tile.il", out / variant, suite / "bin/yosys")
        for seed in SPEC["seeds"]:
            row = flow.route(out, variant, seed, synth, manifest["tools"], suite / "bin/nextpnr-ecp5")
            rows.append(row)
            label = f"{variant}/seed-{seed}"
            if row["errors"]:
                failed.append(label)
            if row["packed"] is None:
                incomplete.append(label)
            print(label, row["errors"] or "ok", flush=True)
    flow.save(out / "summary.json", dict(corners=rows, failed=failed, incomplete=incomplete))


def check_synthesis(folder, suite, source):
    products = hashes(folder, ("ternary_tile.il", "mapped.v", "mapped.json", "synth.log"))
    require(products["ternary_tile.il"] == source["ternary_tile.il"], "different RTLIL")
    require(flow.SYNTH in (folder / "synth.log").read_text(), "unexpected synthesis command")
    counts = flow.mapped_counts(folder)
    require(not any(counts[key] for key in flow.DSP), "mapped DSP")
    record = dict(mapped=counts, errors=[], synth_command=[str(suite / "bin/yosys"), "-p", flow.SYNTH],
                  synth_status=0, synth_sha256=products)
    same(load(folder / "synth.json"), record, "synthesis")
    return record


def check_route(folder, suite, variant, seed, synth, summary):
    command = [str(suite / "bin/nextpnr-ecp5"), "--json", "../mapped.json", "--25k",
               "--package", "CABGA381", "--speed", "6", "--freq", "50", "--seed", str(seed),
               "--report", "report.json", "--textcfg", "design.config", "--write", "routed.json"]
    result = flow.read_route(folder)
    require(not any(result["packed"][key] for key in flow.DSP), "packed DSP")
    require(result["fmax_mhz"] >= 50, "missed target clock")
    settings = load(folder / "routed.json")["modules"]["top"]["settings"]
    require(settings["seed"] == INTERNAL_SEEDS[seed], "different routed seed")
    log = (folder / "route.log").read_text()
    final = re.findall(r"^Info: Max frequency for clock '([^']+)': ([0-9.]+) MHz \(PASS at 50\.00 MHz\)$",
                       log, re.MULTILINE)
    require("Info: Routing complete." in log and "Info: Program finished normally." in log
            and len(final) == 1 and final[0][0] == result["clock"]
            and abs(float(final[0][1]) - result["fmax_mhz"]) <= 0.00501, "final clock log")
    timing = load(folder / "report.json")
    paths = [p for p in timing["critical_paths"] if p["from"] == p["to"] == "posedge " + result["clock"]]
    require(len(paths) == 1, "expected one synchronous critical path")
    delay = sum(step["delay"] for step in paths[0]["path"])
    require(delay > 0 and abs(1000 / delay - result["fmax_mhz"]) < 0.0001, "critical path delay")
    products = hashes(folder, ("report.json", "routed.json", "route.log", "design.config"))
    row = dict(synth, **result, tools=REFERENCE["tools"], variant=variant, seed=seed, route_status=0,
               route_command=command, sha256=products)
    same(load(folder / "corner.json"), row, "raw corner")
    same(summary, row, "summary corner")
    if variant == "tree":
        previous = next(x for x in REFERENCE["corners"] if x["variant"] == variant and x["seed"] == seed)
        for name in ("mapped", "packed", "comb_modes"):
            same(row[name], previous[name], "EXP-068 tree " + name)
    compact = {k: v for k, v in row.items() if k not in ("synth_command", "route_command", "tools")}
    compact["internal_seed"] = settings["seed"]
    return compact


def audit(out, suite, manifest):
    same(load(out / "manifest.json"), manifest, "manifest")
    summary = load(out / "summary.json")
    rows = summary["corners"]
    require(len(rows) == len(VARIANTS) * len(SPEC["seeds"]), "incomplete summary")
    compact = {k: v for k, v in manifest.items() if k not in ("build", "suite")}
    compact.update(corners=[], failed=[], incomplete=[])
    for variant in VARIANTS:
        folder = out / variant
        try:
            synth = check_synthesis(folder, suite, manifest["sources"][variant])
        except flow.BAD_OUTPUT as exc:
            print(variant, "synthesis check failed", exc, flush=True)
            synth = None
        for seed in SPEC["seeds"]:
            label = f"{variant}/seed-{seed}"
            row = rows[len(compact["corners"])]
            try:
                require(synth is not None, "synthesis unavailable")
                checked = check_route(out / label, suite, variant, seed, synth, row)
            except (flow.BAD_OUTPUT + (IndexError, OverflowError)) as exc:
                # Preserve all raw measurements and diagnostics in their own
                # directories. Do not publish unverified values or local paths.
                print(label, "check failed", exc, flush=True)
                checked = dict(variant=variant, seed=seed, errors=["physical check failed"])
                compact["failed"].append(label)
                if row.get("packed") is None:
                    compact["incomplete"].append(label)
            compact["corners"].append(checked)
    expected_failed = [f"{r['variant']}/seed-{r['seed']}" for r in rows if r["errors"]]
    expected_incomplete = [f"{r['variant']}/seed-{r['seed']}" for r in rows if r["packed"] is None]
    same(summary, dict(corners=rows, failed=expected_failed, incomplete=expected_incomplete), "failure lists")
    return compact


def run(build, suite, out, recheck=False):
    build, suite, out = build.resolve(), suite.resolve(), out.resolve()
    if not recheck and out.exists():
        raise FileExistsError(f"output must be fresh: {out}")
    manifest = metadata(build, suite, recheck)
    if not recheck:
        launch(build, suite, out, manifest)
        same(check_sources(build), manifest["sources"], "sources changed during implementation")
    checked = audit(out, suite, manifest)
    if recheck:
        same(load(out / "physical.json"), checked, "portable evidence")
    else:
        flow.save(out / "physical.json", checked)
    return int(bool(checked["failed"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "suite", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--recheck", action="store_true", help="read-only verification of the original run")
    try:
        status = run(**vars(parser.parse_args()))
    except flow.BAD_OUTPUT as exc:
        parser.error(str(exc))
    raise SystemExit(status)
