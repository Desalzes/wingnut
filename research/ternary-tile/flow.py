"""Route EXP-068 from research/ternary-tile with Python 3.11.

python3 flow.py --build /path/to/build --out /fresh/path --suite /path/to/oss-cad-suite

Supply {tree,table,parallel}/ternary_tile.il and the extracted Linux x64 suite.
Runs serially, retaining all attempts. Exit 1 flags incomplete or failed corners.
An absent summary.json indicates an interrupted run. Never resume into an old
directory. Generic automatic pins establish no board timing guarantee.
Inspect summary.json for all corners and <variant>/seed-<n>/ for raw reports.
The failed list includes incomplete corners with missing or invalid results.
Timing misses with usable reports retain the measured clock and utilization.
"""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import subprocess

SPEC = Path(__file__).with_name("protocol.json")
PROTOCOL_SHA = "776945f187d20689e2947a45b4eadfde20d5c5326d32d3f84a49121b86a5bf3e"
BINARIES = {
    "yosys": "495eae6e14478e1bba84b34104758284e16c3aa8c282bf03aa09fbc1d41d9a1b",
    "yosys-abc": "f5a96577cf2a76d93a87f371ced16d2da31aa3b0489974ba0fd6c62bcc9b3630",
    "nextpnr-ecp5": "2486a4c405d23b9c0bddd405d6c907ebd3f3f823815f98dac92d79b38f2be6cb",
}
WRAPPERS = {
    "yosys": "7c3e3396b38c129dd7485be5a0a0f0da8e495a94c8fd486059e3bea043a588d6",
    "yosys-abc": "9a47b87ed0f705246d61b289669c5540a42f31203da2c7971e35baed9fdfb4cf",
    "nextpnr-ecp5": "ca7e27ea434997fd00996f80354e2e16f166070692c292678fe305761915d836",
}
VARIANTS = ("tree", "table", "parallel")
PORTS = {
    "clk": ("input", 1), "rst": ("input", 1), "i_valid": ("input", 1),
    "i_data": ("input", 64), "o_ready": ("input", 1), "i_ready": ("output", 1),
    "o_valid": ("output", 1), "o_data": ("output", 18),
}
DSP = ("MULT18X18D", "ALU54B")
MAPPED = ("LUT4", "DP16KD", "PDPW16KD", "CCU2C", "TRELLIS_FF", "TRELLIS_DPR16X4",
          "DPR16X4C", "TRELLIS_RAM16X2", *DSP)
PACKED = ("TRELLIS_COMB", "TRELLIS_FF", "TRELLIS_RAMW", "DP16KD", *DSP)
SYNTH = ("read_rtlil ternary_tile.il; synth_ecp5 -top ternary_tile -nodsp; "
         "write_json mapped.json; write_verilog -noattr -noexpr mapped.v")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


def tool_info(suite):
    release = (suite / "VERSION").read_text().strip()
    hashes = {name: sha(suite / "libexec" / name) for name in BINARIES}
    wrappers = {name: sha(suite / "bin" / name) for name in WRAPPERS}
    if release != "20261216" or hashes != BINARIES or wrappers != WRAPPERS:
        raise ValueError("expected pinned OSS CAD Suite 20261216 Linux x64 binaries")
    tools = {"suite": release, "libexec_sha256": hashes, "wrapper_sha256": wrappers}
    for name, flag in (("yosys", "-V"), ("nextpnr-ecp5", "--version")):
        tools[name] = subprocess.check_output(
            [suite / "bin" / name, flag], stderr=subprocess.STDOUT, text=True).strip()
    return tools


def mapped_counts(folder):
    top = json.loads((folder / "mapped.json").read_text())["modules"]["ternary_tile"]
    ports = {k: (v["direction"], len(v["bits"])) for k, v in top["ports"].items()}
    if ports != PORTS:
        raise ValueError("unexpected mapped top interface")
    counts = Counter(cell["type"] for cell in top["cells"].values())
    if not counts or not (folder / "mapped.v").stat().st_size:
        raise ValueError("empty mapped netlist")
    return dict.fromkeys(MAPPED, 0) | dict(counts)


def read_route(folder):
    """Use the final JSON report, never a rounded or pre-route log frequency."""
    report = json.loads((folder / "report.json").read_text())
    if len(report["fmax"]) != 1:
        raise ValueError("expected exactly one timed clock")
    ((clock, timing),) = report["fmax"].items()
    mhz, target = timing["achieved"], timing["constraint"]
    if not clock or target != 50 or type(mhz) not in (int, float) or not 0 < mhz < math.inf:
        raise ValueError("invalid single-clock timing or constraint")
    routed = json.loads((folder / "routed.json").read_text())["modules"]["top"]
    settings = routed["settings"]
    if (settings["arch.type"] != "lfe5u_25f" or settings["arch.package"] != "CABGA381"
            or settings["arch.speed"] != "6" or float(settings["target_freq"]) != 50e6
            or any(int(settings[k], 2) != 1 for k in ("pack", "place", "route"))
            or not (folder / "design.config").stat().st_size):
        raise ValueError("unexpected target or incomplete route")
    cells = routed["cells"].values()
    actual = Counter(cell["type"] for cell in cells)
    modes = Counter(c["parameters"].get("MODE", "LOGIC") for c in cells
                    if c["type"] == "TRELLIS_COMB")
    if not set(PACKED) <= report["utilization"].keys():
        raise ValueError("incomplete utilization report")
    packed = {}
    for kind in PACKED:
        usage = report["utilization"][kind]
        used = usage["used"]
        if type(used) is not int or not 0 <= used <= usage["available"] or actual[kind] != used:
            raise ValueError(f"invalid or inconsistent {kind} count")
        packed[kind] = used
    if not packed["TRELLIS_COMB"]:
        raise ValueError("empty packed logic")
    return {"packed": packed, "comb_modes": dict(modes), "clock": clock,
            "fmax_mhz": mhz, "constraint_mhz": target}


def invoke(folder, command, log):
    with (folder / log).open("x") as stream:
        proc = subprocess.run(command, cwd=folder, stdout=stream, stderr=subprocess.STDOUT)
    return proc.returncode


def hashes(folder):
    return {f.name: sha(f) for f in folder.iterdir() if f.is_file()}


# Missing inputs and malformed tool products are local failures. Preserve other seeds.
BAD_OUTPUT = (OSError, ValueError, KeyError, TypeError, AttributeError)


def synthesize(source, folder, executable):
    folder.mkdir()
    command = [str(executable), "-p", SYNTH]
    record = {"synth_status": None, "mapped": None, "errors": [], "synth_command": command}
    try:
        (folder / "ternary_tile.il").write_bytes(source.read_bytes())
        record["synth_status"] = invoke(folder, command, "synth.log")
        if record["synth_status"]:
            record["errors"].append(f"yosys exited {record['synth_status']}")
        record["mapped"] = mapped_counts(folder)
        if any(record["mapped"][k] for k in DSP):
            record["errors"].append("mapped DSP")
    except BAD_OUTPUT as exc:
        record["errors"].append(f"synthesis: {exc}")
    record["synth_sha256"] = hashes(folder)
    save(folder / "synth.json", record)
    return record


def route(root, variant, seed, synth, tools, executable):
    folder = root / variant / f"seed-{seed}"
    folder.mkdir()
    command = [str(executable), "--json", "../mapped.json", "--25k", "--package", "CABGA381",
               "--speed", "6", "--freq", "50", "--seed", str(seed), "--report", "report.json",
               "--textcfg", "design.config", "--write", "routed.json"]
    errors = list(synth["errors"])
    result = {**synth, "variant": variant, "seed": seed, "tools": tools, "errors": errors,
              "route_command": command, "route_status": None, "packed": None,
              "clock": None, "constraint_mhz": None, "fmax_mhz": None}
    if not errors:
        try:
            result["route_status"] = invoke(folder, command, "route.log")
            if result["route_status"]:
                errors.append(f"nextpnr exited {result['route_status']}")
            result.update(read_route(folder))
            if result["fmax_mhz"] < result["constraint_mhz"]:
                errors.append("target clock missed")
            if any(result["packed"][k] for k in DSP):
                errors.append("packed DSP")
        except BAD_OUTPUT as exc:
            errors.append(f"route: {exc}")
    result["sha256"] = hashes(folder)
    save(folder / "corner.json", result)
    return result


def run(build, out, suite):
    if sha(SPEC) != PROTOCOL_SHA:
        raise ValueError("EXP-068 protocol changed")
    spec = json.loads(SPEC.read_text())
    suite = suite.resolve()
    tools = tool_info(suite)
    out.mkdir(parents=True, exist_ok=False)
    save(out / "manifest.json", {
        "spec": spec, "protocol_sha256": PROTOCOL_SHA, "flow_sha256": sha(Path(__file__)),
        "tools": tools, "build": str(build.resolve()), "variants": VARIANTS,
        "pins": "automatic, no LPF or external I/O timing constraints",
    })
    corners, incomplete, failed = [], [], []
    for variant in VARIANTS:
        synth = synthesize(build / variant / "ternary_tile.il", out / variant, suite / "bin/yosys")
        for seed in spec["seeds"]:
            row = route(out, variant, seed, synth, tools, suite / "bin/nextpnr-ecp5")
            corners.append(row)
            label = f"{variant}/seed-{seed}"
            if row["packed"] is None:
                incomplete.append(label)
            if row["errors"]:
                failed.append(label)
            print(label, row["errors"] or "ok", flush=True)
    save(out / "summary.json", {"corners": corners, "incomplete": incomplete, "failed": failed})
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for option in ("build", "out", "suite"):
        parser.add_argument(f"--{option}", required=True, type=Path)
    raise SystemExit(run(**vars(parser.parse_args())))
