"""Optional ECP5 functional control. Run from the ternary-tile directory.

python3 mapped_check.py --rtl BUILD --flow FLOW --suite OSS_CAD_SUITE --out NEW_DIR
Use --smoke to exercise reset and a short prefix only. No timing annotation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import subprocess
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
VARIANTS = ("tree", "table", "parallel")
CELLS = ("cells_sim_ecp5.v", "common_sim.vh", "ccu2c_sim.vh", "cells_ff.vh", "cells_io.vh")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(endpoints):
    """Direct signed integer matrix products, independent of the implementation."""
    rng = random.Random(20261227)
    x = [-128] * 256 if endpoints else [-128, 127, -2, 3] + [
        rng.randrange(-128, 128) for _ in range(252)]
    codes = [bytearray(rng.randbytes(64)) for _ in range(256)]
    # Exercise every byte, including all canonical trits and cancellations.
    for r in range(256):
        codes[r][1] = r
    if endpoints:
        codes[0] = bytes([0xf0]) * 64
        codes[1] = bytes([0x0f]) * 64
    else:
        codes[0] = bytes([0xa5]) + bytes(63)
    # Restore the two codes overwritten by the forced rows.
    codes[3][2], codes[4][2] = 0, 1

    dots = []
    for row in codes:
        weights = [((byte >> j) & 1) - ((byte >> (j + 4)) & 1)
                   for byte in row for j in range(4)]
        dots.append(sum(a * w for a, w in zip(x, weights, strict=True)))
    if (endpoints and dots[:2] != [32768, -32768]) or (not endpoints and dots[0] != -260):
        raise ValueError("Signed fixture check failed")
    beats = []
    for g in range(64):
        beats.append(int.from_bytes(bytes(v & 255 for v in x[g*4:g*4+4]), "little"))
        for r in range(0, 256, 8):
            beats.append(int.from_bytes(bytes(row[g] for row in codes[r:r+8]), "little"))
    return beats, dots


class Edge(NamedTuple):
    reset: bool = False
    offer: int | None = None
    o_ready: bool = True
    i_ready: bool = False
    result: int | None = None

    def drive(self):
        word = self.reset << 66 | (self.offer is not None) << 65 | self.o_ready << 64
        return f"{word | (self.offer or 0):017x}\n"

    def observed(self):
        return f"{int(self.i_ready)}{int(self.result is not None)} {(self.result or 0) & 0x3ffff:05x}"


def frame(variant, stalled):
    """A deterministic schedule independent of the DUT ready and valid outputs."""
    beats, dots = fixture(not stalled)
    for i, data in enumerate(beats):
        if variant == "table" and i % 33 == 1:
            yield from [Edge(offer=data)] * 16
        if stalled and i % 33 == 17:
            yield Edge(i_ready=True)
        yield Edge(offer=data, i_ready=True)
    yield Edge()
    yield Edge()
    for i, dot in enumerate(dots):
        if stalled and i % 17 == 0:
            yield from [Edge(o_ready=False, result=dot)] * 3
        yield Edge(result=dot)


def schedule(variant, smoke):
    if variant not in VARIANTS:
        raise ValueError("Unknown design")
    direct = list(frame(variant, False))
    interrupted = list(frame(variant, True))
    # Abort once mid-build (on table) and once after writes to the accumulator.
    reset = Edge(reset=True, offer=0xdeadbeef)
    steps = [reset, reset] + interrupted[:4] + [reset] + direct[:62] + [reset]
    if smoke:
        return steps + interrupted[:64], []
    frames = [direct, interrupted]
    return steps + direct + interrupted + [Edge(i_ready=True)], frames


def verify(steps, trace):
    if len(trace) != len(steps):
        raise ValueError("Incomplete or extra sample")
    for n, (edge, sample) in enumerate(zip(steps, trace, strict=True)):
        if sample != edge.observed():
            raise ValueError(f"Edge {n}: expected {edge.observed()}, observed {sample}")


def fault_control(steps, trace):
    """Flip one bit in an accepted mapped output and require rejection."""
    n = next(i for i, s in enumerate(steps) if s.o_ready and s.result is not None)
    changed = trace.copy()
    changed[n] = f"01 {int(trace[n][3:], 16) ^ 1:05x}"
    try:
        verify(steps, changed)
    except ValueError as error:
        if str(error).startswith(f"Edge {n}:"):
            return str(error)
        raise
    raise ValueError("Missed the corrupted output")


def measurements(frames, samples):
    if not frames:
        return []
    # Full frames directly precede the final idle sample. Count handshakes
    # from the recorded DUT signals and their corresponding driver inputs.
    offset = len(samples) - 1 - sum(map(len, frames))
    sizes = []
    for frame_steps in frames:
        chunk = samples[offset:offset + len(frame_steps)]
        pairs = list(zip(frame_steps, chunk, strict=True))
        inputs = sum(e.offer is not None and s[0] == "1" for e, s in pairs)
        outputs = sum(e.o_ready and s[1] == "1" for e, s in pairs)
        if (inputs, outputs) != (2112, 256):
            raise ValueError("Wrong transfer counts")
        sizes.append(dict(inputs=inputs, outputs=outputs, cycles=len(chunk)))
        offset += len(chunk)
    return sizes


def toolchain(suite):
    files = ["bin/iverilog", "bin/vvp", "libexec/iverilog", "libexec/vvp",
             "lib/ivl/ivl", "lib/ivl/ivlpp", "lib/ivl/vvp.tgt", "lib/ivl/vvp.conf",
             *["share/yosys/lattice/" + name for name in CELLS]]
    hashes = {p: sha(suite / p) for p in files}
    identity = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    if ((suite / "VERSION").read_text().strip() != "20261216" or
            identity != "e27df4f44c02d9f478edda5cd2cb35d204a9475f213a1326c21ec829ffa251d2"):
        raise ValueError("Use the pinned Linux x64 OSS CAD Suite 2026-12-16")
    return hashes


def check(args, variant):
    out = args.out / variant
    out.mkdir()
    bench = HERE / "mapped_bench.v"
    cells = args.suite / "share/yosys/lattice"
    rtl = args.rtl / variant / "ternary_tile.v"
    mapped = args.flow / variant / "mapped.v"
    source = json.loads(rtl.with_name("source.json").read_text())
    synth = json.loads(mapped.with_name("synth.json").read_text())
    if synth["synth_status"] != 0 or synth["errors"]:
        raise ValueError("Synthesis failed")
    il = rtl.with_suffix(".il")
    if (sha(rtl) != source[rtl.name] or sha(il) != source[il.name] or
            sha(il) != synth["synth_sha256"][il.name] or
            sha(mapped) != synth["synth_sha256"][mapped.name]):
        raise ValueError("RTL or mapped source mismatch")
    primitives = {k for k, count in synth["mapped"].items() if count}
    required = {"LUT4", "CCU2C", "TRELLIS_FF", "TRELLIS_DPR16X4"}
    if not required <= primitives <= required | {"PFUMX", "L6MUX21"}:
        raise ValueError(f"Unexpected mapped cells: {sorted(primitives)}")
    steps, frames = schedule(variant, args.smoke)
    offers = out / "offers.hex"
    offers.write_text("".join(edge.drive() for edge in steps))
    for label, src in (("rtl", rtl), ("mapped", mapped)):
        model = [] if label == "rtl" else ["-I", cells, cells / CELLS[0]]
        with (out / f"{label}.compile").open("x") as log:
            subprocess.run([args.suite / "bin/iverilog", "-g2012", "-s", "mapped_bench",
                            f"-Pmapped_bench.LENGTH={len(steps)}", "-o", label+".vvp",
                            *model, src, bench], cwd=out, check=True, stdout=log, stderr=log)
        trace = out / f"{label}.trace"
        with trace.open("x") as log:
            subprocess.run([args.suite / "bin/vvp", label+".vvp"], cwd=out,
                           check=True, stdout=log, stderr=log)
        samples = trace.read_text().splitlines()
        verify(steps, samples)
    if (out / "rtl.trace").read_bytes() != (out / "mapped.trace").read_bytes():
        raise ValueError("RTL and mapped traces differ")
    sizes = measurements(frames, samples)
    files = [rtl, il, mapped, bench, offers, trace, out / "rtl.trace", mapped.with_name("synth.json")]
    return dict(frames=sizes, edges=len(steps), sha256={p.name: sha(p) for p in files},
                detected_error=fault_control(steps, samples) if frames else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("rtl", "flow", "suite", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    for key in ("rtl", "flow", "suite", "out"):
        setattr(args, key, getattr(args, key).resolve())
    protocol = sha(HERE / "protocol.json")
    manifest = json.loads((args.flow / "manifest.json").read_text())
    if (protocol != "776945f187d20689e2947a45b4eadfde20d5c5326d32d3f84a49121b86a5bf3e"
            or protocol != manifest["protocol_sha256"]):
        raise ValueError("Unexpected protocol")
    report = dict(smoke=args.smoke, toolchain=toolchain(args.suite), protocol_sha256=protocol,
                  checker_sha256=sha(Path(__file__)))
    args.out.mkdir(parents=True)
    for variant in VARIANTS:
        report[variant] = check(args, variant)
        print(variant, report[variant]["frames"], flush=True)
    (args.out / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
