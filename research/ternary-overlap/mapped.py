"""EXP-069 sampled Icarus checks. No timing annotation or route claim.

python3 -IB mapped.py --build BUILD --flow FLOW --source SOURCE --suite OSS --out NEW
Append --recheck to validate retained files without invoking either executable.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "ternary-tile"
BENCH = PRIOR / "mapped_bench.v"
PINS = {
    "mapped_bench.v": "3add4769ef18d0e226e6ef6e2d0ef588beb06687976655f324b8f10012c8cd64",
    "mapped_check.py": "739cc5fc5e4da449173fdb2addb04f0127971008f8cdc36c7244cc4fa4dc3d42",
    "reference_protocol.json": "776945f187d20689e2947a45b4eadfde20d5c5326d32d3f84a49121b86a5bf3e",
    "implementation.py": "d67d2cb7bb3ff90a9e343669075b2c997282c32277466378f4883978519af632",
    "design.py": "4e54f697db7e6a055c35ce9279f6be3d10a3a16b8f0458d00ae9c74f250129bc",
    "source_check.py": "edce8ce902084d033146723f31ada9ec5526c99294f0a048ff5c5b6cc10c172b",
    "monitor.py": "04f39e53ebe0eeae10ff091ad21b978251af3d074ff5898f715a0a394d15b0a6",
    "stimulus.py": "ff41b78aa74c97cf163c153764ed102dbd175c40a239cde05c3c00b84973c348",
}
PAIR_FILES = {
    "ternary_tile.il": "6e55ce5ca3f5f3b6fe81a64b6e0143cec7328aec749813626d9d76049e2e215b",
    "ternary_tile.v": "14392847e33cddcde79a2bfccee111e981b2d67511e5017b6d45187486bc7f5d",
}
for filename, digest in PINS.items():
    base = PRIOR if filename in ("mapped_bench.v", "mapped_check.py", "reference_protocol.json") else HERE
    if hashlib.sha256((base / filename.removeprefix("reference_")).read_bytes()).hexdigest() != digest:
        raise ValueError(f"Changed input {filename}")
sys.path[:0] = [str(HERE), str(PRIOR)]
import implementation as impl
from implementation import hashes, load, require, same
import mapped_check
import monitor
import stimulus


def lines(path):
    return path.read_bytes().decode("ascii").splitlines(keepends=True)


def internal(path, offers, replies):
    rows = []
    state = monitor.Monitor()
    with path.open() as stream:
        for i, (line, drive, reply) in enumerate(zip(stream, offers, replies, strict=True), 1):
            row = json.loads(line, object_pairs_hook=impl.unique)
            state.step(**row)
            inp = row["rst"], row["i_valid"], row["i_data"], row["o_ready"]
            out = row["i_ready"], row["o_valid"], row["o_data"]
            require(stimulus.vectors(inp, out) == (drive, reply), f"internal mismatch at {i}")
            rows.append(row)
    stats = state.finish()
    require((stats["completed"], stats["aborts"], stats["resets"]) == (5, 5, 7), "monitor counts")
    return stats, monitor.check_faults(rows)


def capture(name, source):
    files = ["offers.hex", "source.trace"]
    offers, replies = (lines(source / p) for p in files)
    result = stimulus.validate_trace(name, offers, replies)
    require(len(result["frames"]) == 5 and len(result["aborts"]) == 5, "incomplete source")
    controls = [stimulus.fault(name, offers, replies)]
    expected = dict(result, edges=len(offers), negative_controls=controls)
    if name == "pairs":
        files.append("internal.jsonl")
        expected["monitor"], more = internal(source / files[-1], offers, replies)
        controls.extend(more)
    expected["sha256"] = hashes(source, files)
    same(load(source / "result.json"), expected, f"{name} source result")
    return offers, replies, result, expected["sha256"] | hashes(source, ["result.json"])


def compare(name, offers, replies, trace, result):
    samples = lines(trace)
    require(len(samples) == len(replies), f"{trace.name} sample count")
    for i, (sample, reply) in enumerate(zip(samples, replies, strict=True), 1):
        # Invalid data is a don't-care. The frozen bench also masks it to zero.
        if re.fullmatch(r"[01]0 [0-9a-fxz]{5}\n", sample):
            samples[i-1] = sample[:3] + "00000\n"
        require(samples[i-1] == reply, f"{trace.name} edge {i}: expected {reply!r}, got {sample!r}")
    same(stimulus.validate_trace(name, offers, samples), result, trace.name)
    return stimulus.fault(name, offers, samples)


def command(folder, argv, log, products, recheck):
    """Keep exact argv, exit code and nonportable VVP digests beside the raw files."""
    receipt = folder / (log + ".json")
    argv = list(map(str, argv))
    if not recheck:
        with (folder / log).open("xb") as stream:
            status = subprocess.run(argv, cwd=folder, stdout=stream, stderr=stream).returncode
        observed = hashes(folder, [log] + [p for p in products if (folder / p).is_file()])
        impl.flow.save(receipt, dict(argv=argv, status=status, sha256=observed))
        require(status == 0, f"{log} exited {status}")
    for product in products:
        require((folder / product).stat().st_size > 0, f"empty {product}")
    expected = dict(argv=argv, status=0, sha256=hashes(folder, [log, *products]))
    same(load(receipt), expected, log)


def check(name, build, flow, source, suite, out, record, recheck):
    synth = impl.check_synthesis(flow, suite, record)
    cells = {k for k, count in synth["mapped"].items() if count}
    required = {"LUT4", "CCU2C", "TRELLIS_FF", "TRELLIS_DPR16X4"}
    require(required <= cells <= required | {"PFUMX", "L6MUX21"}, f"unexpected primitives {cells}")
    offers, replies, result, digests = capture(name, source)
    digests.update(record | hashes(build, ["source.json"]))
    digests["mapped.v"] = synth["synth_sha256"]["mapped.v"]
    digests.update(hashes(flow, ["synth.json"]))
    if not recheck:
        out.mkdir()
        (out / "offers.hex").write_bytes("".join(offers).encode("ascii"))
    same(impl.flow.sha(out / "offers.hex"), digests["offers.hex"], "sampled offers")
    controls = {}
    lattice = suite / "share/yosys/lattice"
    for label, design in (("rtl", build / "ternary_tile.v"), ("mapped", flow / "mapped.v")):
        model = [] if label == "rtl" else ["-I", lattice, lattice / mapped_check.CELLS[0]]
        vvp, trace = label + ".vvp", label + ".trace"
        command(out, [suite / "bin/iverilog", "-g2012", "-s", "mapped_bench",
                      f"-Pmapped_bench.LENGTH={len(offers)}", "-o", vvp, *model, design, BENCH],
                label + ".compile", [vvp], recheck)
        command(out, [suite / "bin/vvp", vvp], trace, [vvp, "offers.hex"], recheck)
        same(impl.flow.sha(design), digests[design.name], design.name)
        same(impl.flow.sha(out / "offers.hex"), digests["offers.hex"], "sampled offers")
        controls[label] = compare(name, offers, replies, out / trace, result)
        digests.update(hashes(out, [trace]))
    return dict(result, edges=len(offers), sha256=digests, negative_controls=controls)


def run(build, flow, source, suite, out, recheck=False):
    build, flow, source, suite, out = (p.resolve() for p in (build, flow, source, suite, out))
    manifest = impl.metadata(build, suite, recheck=True)
    same(load(flow / "manifest.json"), manifest, "flow manifest")
    same(manifest["sources"]["pairs"], PAIR_FILES, "pair export")
    report = dict(checker_sha256=impl.flow.sha(Path(__file__)), protocol_sha256=impl.PROTOCOL_SHA,
                  pins=PINS, toolchain=mapped_check.toolchain(suite))
    if not recheck:
        out.mkdir(parents=True)
    for name in impl.VARIANTS:
        row = check(name, build / name, flow / name, source / name, suite,
                    out / name, manifest["sources"][name], recheck)
        report[name] = row
        print(name, row["edges"], [f["cycles"] for f in row["frames"]], flush=True)
    if recheck:
        same(load(out / "mapped.json"), report, "portable mapped evidence")
    else:
        impl.flow.save(out / "mapped.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("build", "flow", "source", "suite", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--recheck", action="store_true")
    try:
        run(**vars(parser.parse_args()))
    except impl.flow.BAD_OUTPUT + (AssertionError, IndexError, StopIteration) as exc:
        parser.error(str(exc))
