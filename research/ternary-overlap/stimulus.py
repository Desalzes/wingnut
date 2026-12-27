"""Data and ready/valid driver shared by the two EXP-069 RTL simulations."""

import hashlib
import json
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent
REF = HERE.parent / "ternary-tile"
SPEC = json.loads((HERE / "protocol.json").read_text())
if hashlib.sha256((REF / "simulation.py").read_bytes()).hexdigest() != SPEC["reference_vectors_sha256"]:
    raise ValueError("Changed EXP-068 fixture generator")
sys.path.insert(0, str(REF))
from simulation import fixtures, check_row

NAMES = ("canonical", "endpoints", "all_masks", "stalled_canonical", "stalled_masks")
ABORTS = ("setup", "overlap", "queue_tail", "last_write", "output_hold")


def stalls(seed):
    # Generate before driving. Delays attach to transfer indices, independent of latency.
    if seed is None:
        return [0] * 2112, [0] * 256
    src = Random(seed)
    sink = Random(seed ^ 0xA5A5A5A5)
    return [0] + [src.randrange(4) if not src.randrange(4) else 0 for _ in range(2111)], [
        sink.randrange(1, 6) if not sink.randrange(3) else 0 for _ in range(256)]


def frame(words, dots, seed=None, abort=None):
    """Advance one settled sample per active edge, including source gaps and sink holds."""
    gaps, holds = stalls(seed)
    send = receive = first_hold = waited = 0
    held = None
    for edge in range(1, 25001):
        valid = send < len(words) and not gaps[send]
        word = words[send] if valid else 0
        ready = not holds[receive] and abort != "output_hold"
        taken, out_valid, value = yield (0, int(valid), word, int(ready))
        if held is not None and (not out_valid or value != held):
            raise ValueError("Offered output changed")
        held = value if out_valid and not ready else None
        if out_valid:
            if send != len(words):
                raise ValueError("Output before final input")
            check_row(receive, dots[receive], value)
            if ready:
                receive += 1
            elif abort == "output_hold":
                first_hold += 1
                if first_hold == 3:
                    return
            else:
                holds[receive] -= 1
        if send < len(words):
            if not valid:
                gaps[send] -= 1
            elif taken:
                send += 1
            else:
                waited += 1
        if abort is not None and edge == abort:
            return
        if receive == len(dots):
            if abort is not None or any(gaps) or any(holds):
                raise ValueError("Unexpected end of frame")
            return dict(cycles=edge, inputs=send, outputs=receive, input_wait=waited)
    raise ValueError("Frame timed out")


def run(name):
    if name not in ("tree", "pairs"):
        raise ValueError("Unknown design")
    a, b, c = fixtures()
    reset = (1, 1, 0xdeadbeef, 1)
    for _ in range(2):
        if (yield reset)[:2] != (0, 0):
            raise ValueError("Handshake during reset")
    # Exercise the same abort classes and a held output. Prefixes are excluded
    # from the measured windows. The tree has no queued tail.
    cutoffs = (4, 37, 2116 if name == "pairs" else 2112,
               2121 if name == "pairs" else 2113, "output_hold")
    for cutoff in cutoffs:
        yield from frame(*c, abort=cutoff)
        if (yield reset)[:2] != (0, 0):
            raise ValueError("Handshake during reset")
    inputs, outputs = hashlib.sha256(), hashlib.sha256()
    results = []
    for label, (words, dots), seed in zip(NAMES, (a, b, c, a, c),
                                         (None, None, None, *SPEC["stall_seeds"]), strict=True):
        counters = yield from frame(words, dots, seed=seed)
        gaps, holds = stalls(seed)
        results.append(dict(name=label, gaps=sum(gaps), holds=sum(holds), **counters))
        inputs.update(b"".join(x.to_bytes(8, "little") for x in words))
        # Every accepted output was checked for equality with its signed reference.
        outputs.update(b"".join(x.to_bytes(4, "little", signed=True) for x in dots))
    for _ in range(12):
        ready, valid, _ = yield 0, 0, 0, 1
        if valid or not ready:
            raise ValueError("Tile did not return to idle")
    return dict(variant=name, frames=results, input_sha256=inputs.hexdigest(),
                checked_output_sha256=outputs.hexdigest(), aborts=list(ABORTS))


def vectors(driven, observed):
    rst, valid, word, ready = driven
    take, out_valid, value = observed
    drive = rst << 66 | valid << 65 | ready << 64 | word
    read = f"{take}{out_valid} {(value if out_valid else 0) & 0x3ffff:05x}"
    return f"{drive:017x}\n", read + "\n"


def validate_trace(name, offers, samples):
    if len(offers) != len(samples):
        raise ValueError("Input and output trace lengths differ")
    sequence = run(name)
    drive = next(sequence)
    for i, (given, response) in enumerate(zip(offers, samples, strict=True), 1):
        if given != vectors(drive, (0, 0, 0))[0]:
            raise ValueError(f"Incorrect stimulus at {i}")
        value = int(response[3:], 16)
        signed = value - (1 << 18) if value & (1 << 17) else value
        observed = (int(response[0]), int(response[1]), signed)
        if any(v not in (0, 1) for v in observed[:2]) or response != vectors(drive, observed)[1]:
            raise ValueError(f"Invalid response at {i}")
        try:
            drive = sequence.send(observed)
        except StopIteration as done:
            if i != len(samples):
                raise ValueError("Extra edge")
            return done.value
    raise ValueError("Truncated trace")


def fault(name, offers, samples):
    # Flip one observed bit of a transferred result in the first complete frame.
    start = max(i for i, word in enumerate(offers) if int(word, 16) >> 66)
    pos = next(i for i in range(start + 1, len(samples))
               if samples[i][1] == "1" and ((int(offers[i], 16) >> 64) & 1))
    changed = samples.copy()
    changed[pos] = changed[pos][:3] + f"{int(changed[pos][3:], 16) ^ 1:05x}\n"
    try:
        validate_trace(name, offers, changed)
    except AssertionError as exc:
        if str(exc).startswith("row 0:"):
            return dict(name="observed output bit", detail=str(exc), expected_failure_detected=True)
        raise
    raise ValueError("Missed output fault")
