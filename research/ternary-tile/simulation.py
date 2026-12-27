"""Independent EXP-068 integer oracle, ready/valid driver and Verilator entry point."""

from hashlib import sha256
import argparse
from itertools import product
import json
import os
from pathlib import Path
from random import Random
import subprocess


HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / "protocol.json").read_text())
SEED = SPEC["fixture_seed"]
ROWS, COLS, GROUP, LANES = (SPEC[k] for k in ("rows", "columns", "group", "lanes"))
BEATS = (COLS // GROUP) * (1 + ROWS // LANES)
CANONICAL = tuple(sum((1 << i if t == 1 else 16 << i if t == -1 else 0)
                      for i, t in enumerate(pattern))
                  for pattern in product((-1, 0, 1), repeat=GROUP))


def frame(activations, weights):
    """Return input beats and scalar dots from a row-major matrix of mask bytes."""
    # Compute dots before serializing. Expand each trit and multiply using Python
    # integers, independently of subset construction and the bus lane ordering.
    dots = []
    for row in weights:
        dot = 0
        for j, x in enumerate(activations):
            code = row[j // GROUP]
            bit = 1 << (j % GROUP)
            dot += x * (bool(code & bit) - bool(code & (bit << 4)))
        dots.append(dot)
    beats = []
    for g in range(COLS // GROUP):
        xs = activations[g * GROUP:(g + 1) * GROUP]
        beats.append(int.from_bytes(bytes(x & 255 for x in xs), "little"))
        for r in range(0, ROWS, LANES):
            beats.append(int.from_bytes(bytes(row[g] for row in weights[r:r + LANES]), "little"))
    return beats, dots


def fixtures():
    rng = Random(SEED)
    groups = COLS // GROUP
    xs = [rng.randrange(-128, 128) for _ in range(COLS)]
    weights = [[rng.choice(CANONICAL) for _ in range(groups)] for _ in range(ROWS)]
    for r, code in enumerate(CANONICAL):
        weights[r][0] = code
    random_frame = frame(xs, weights)
    # All -128 with all negative and all positive weights reaches both endpoints.
    extremes = frame([-128] * COLS, [[CANONICAL[r % 81]] * groups for r in range(ROWS)])
    # Each group covers all 256 byte encodings, including overlapping masks.
    xs = [(-128, 127, -1, 0, 1, 63, -32)[j % 7] for j in range(COLS)]
    masks = frame(xs, [[(r + g * 17) % 256 for g in range(groups)] for r in range(ROWS)])
    return random_frame, extremes, masks


def check_row(row, expected, actual):
    if actual != expected:
        raise AssertionError(f"row {row}: expected {expected}, got {actual}")


def drive(inputs, dots, *, stalls=False, abort_after=None):
    """Yield (rst, i_valid, i_data, o_ready), receive (i_ready, o_valid, signed o_data).

    Sample exactly once per rising edge. An offered word cannot be withdrawn.
    Stalls imposed by the design are counted even with a fully ready environment.
    """
    rng = Random(SEED)
    sent = received = 0
    offered = False
    held = None
    gaps = input_wait = output_wait = 0
    results = []
    for cycle in range(1, 50001):  # watchdog only, no expected design latency
        if sent < len(inputs) and not offered:
            offered = sent == 0 or not stalls or rng.randrange(4) != 0
            gaps += not offered
        word = inputs[sent] if offered else 0
        ready = not stalls or rng.randrange(3) != 0
        accepted, valid, data = yield (0, int(offered), word, int(ready))
        if held is not None and (not valid or held != data):
            raise AssertionError("output withdrawn or changed under backpressure")
        if valid:
            if sent != len(inputs):
                raise AssertionError("output before all inputs accepted")
            check_row(received, dots[received], data)
            if ready:
                results.append(data)
                received += 1
            else:
                output_wait += 1
        held = data if valid and not ready else None
        if offered and accepted:
            offered = False
            sent += 1
            if sent == abort_after:
                return
        elif offered:
            input_wait += 1
        if received == len(dots):
            if stalls and (not output_wait or not gaps):
                raise AssertionError("stalled fixture missed backpressure or input gaps")
            return dict(cycles=cycle, input_beats=sent, output_beats=received, input_gaps=gaps,
                        input_wait=input_wait, output_wait=output_wait), results
    raise AssertionError(f"frame timeout at input {sent}, output {received}")


def exercise():
    random_frame, extremes, masks = fixtures()
    yield (1, 0, 0, 0)
    yield (1, 0, 0, 0)
    # Abort after one full group and a partial second group. Offer a different
    # frame's data during reset to expose a spurious transfer or stale accumulator.
    yield from drive(*extremes, abort_after=37)
    yield (1, 1, masks[0][0], 1)

    inputs, results = bytearray(), bytearray()
    frames = []
    for name, stimulus, stalls in (("canonical", random_frame, False),
                                    ("endpoints", extremes, False),
                                    ("all_masks", masks, True)):
        stats, observed = yield from drive(*stimulus, stalls=stalls)
        frames.append(dict(name=name, **stats))
        inputs.extend(b"".join(word.to_bytes(8, "little") for word in stimulus[0]))
        results.extend(b"".join(y.to_bytes(4, "little", signed=True) for y in observed))
    for _ in range(8):
        _, valid, _ = yield (0, 0, 0, 1)
        if valid:
            raise AssertionError("extra output after drain")

    # Change one observed result after the real comparisons. Only a mismatch
    # raised by the same comparator used above counts as a detected injection.
    try:
        check_row(0, masks[1][0], observed[0] ^ 1)
    except AssertionError as exc:
        control = dict(name="flipped output bit", expected_failure_detected=True, detail=str(exc))
    else:
        raise AssertionError("injected output error escaped detection")
    return dict(seed=SEED, frames=frames, frame_cycles=frames[0]["cycles"],
                input_sha256=sha256(inputs).hexdigest(), result_sha256=sha256(results).hexdigest(),
                negative_controls=[control])


def run(verilog, output, variant, top="ternary_tile"):
    """Build and run in a fresh directory using the pinned OSS CAD Suite's Python."""
    if variant not in ("tree", "table", "parallel") or top != "ternary_tile":
        raise ValueError("unexpected EXP-068 design")
    source, out = Path(verilog).resolve(strict=True), Path(output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError(f"simulation directory is not empty: {out}")
    suite = Path(os.getenv("OSS_CAD_SUITE", Path.home() / ".cache/wingnut-eda/oss-cad-suite"))
    digest = sha256(source.read_bytes()).hexdigest()
    with (out / "runner.log").open("x") as log:
        subprocess.run([suite / "bin/tabbypy3", HERE / "tb_tile.py", source, top],
                       cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=600)
    if sha256(source.read_bytes()).hexdigest() != digest:
        raise ValueError("Verilog changed during simulation")
    result = json.loads((out / "measurements.json").read_text())
    result.update(variant=variant, top=top, verilog_sha256=digest)
    (out / "simulation.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    for design in ("tree", "table", "parallel"):
        data = run(args.build / design / "ternary_tile.v", args.out / design, design)
        print(design, data["frame_cycles"], data["result_sha256"], flush=True)
