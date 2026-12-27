"""Validate the pinned Snitch wide-port trace for one EXP-067 capture.

The job_* fields include grants in [start_ps, stop_ps). Other counts span
the complete simulator log. active_cycles counts edges with a
backing request (granted or blocked). stall_cycles counts the blocked subset,
excluding any upstream wait for AXI credits. Vector stalls are attributed to
the beat eventually granted. Timestamps refer to sampled rising edges in ps.

Bytes count full 64-byte reads and enabled write lanes. other_bytes includes
all nonvector traffic including the 64-byte argument read (40-byte payload).
text_read_bytes indicates reads overlapping ELF .text, without attributing
a requester. ELF addresses are checked with GNU readelf. trace_sha256 covers
only WINGNUT records, with one LF per line, for paired replay comparison.
"""

from collections import Counter, deque
import hashlib
import json
from pathlib import Path
import re
import subprocess

BEAT = 64
SIZE = 2560 * 8
ACCEPT = re.compile(
    r"WINGNUT_ACCEPT cycle=(\d+) time=(\d+) rw=([RW]) addr=([0-9a-f]{12}) "
    r"strb=([0-9a-f]{16}) gap=(\d+) latency=(\d+) stalls=(\d+)", re.ASCII)
RESPONSE = re.compile(r"WINGNUT_RESPONSE cycle=(\d+) time=(\d+)", re.ASCII)


def _layout(app, manifest, request):
    elf = app / "axpy.elf"
    if not (hashlib.sha256(elf.read_bytes()).hexdigest() == request["elf_sha256"]
            == manifest["sha256"]["axpy.elf"]) or manifest["n"] != 2560:
        raise ValueError("ELF identity or vector length mismatch")
    info = subprocess.check_output(["readelf", "-WSs", elf.resolve()], text=True)
    sections = re.findall(r"\] \.text\s+PROGBITS\s+(\w+)\s+\w+\s+(\w+)\s+\w+\s+AX\b", info)
    if len(sections) != 1:
        raise ValueError("Expected one executable .text section")
    start, length = (int(x, 16) for x in sections[0])
    syms = manifest["symbols"]
    for name in ("x", "y", "z", "args"):
        matches = re.findall(rf"^\s*\d+: (\w+)\s+(\d+) OBJECT\s+GLOBAL DEFAULT\s+\d+ {name}$",
                             info, re.MULTILINE)
        expected = 40 if name == "args" else SIZE
        if (len(matches) != 1 or int(matches[0][0], 16) != syms[name]
                or int(matches[0][1]) != expected or syms[name] % BEAT):
            raise ValueError(f"Unexpected ELF symbol {name}")
    return start, start + length


def _events(records, depth, gap, latency, symbols, text, window=None):
    vectors = {symbols[k] + off: k for k in "xyz" for off in range(0, SIZE, BEAT)}
    if len(vectors) != 3 * SIZE // BEAT or symbols["args"] in vectors:
        raise ValueError("Overlapping buffers")
    config = f"WINGNUT_CONFIG depth={depth} gap={gap} latency={latency}"
    if not records or records[0] != config:
        raise ValueError(f"Expected {config}")

    counts = Counter()
    pending = deque()
    seen = set()
    last_event = last_accept = -1
    for line in records[1:]:
        accept = ACCEPT.fullmatch(line)
        match = accept or RESPONSE.fullmatch(line)
        if not match:
            raise ValueError(f"Invalid or duplicate trace record {line!r}")
        cycle, stamp = map(int, match.group(1, 2))
        # vip_snitch_cluster reset sequence and verilator_lib initial time.
        if cycle < last_event or stamp != cycle + 4:
            raise ValueError(f"Out-of-order event or wrong timestamp at cycle {cycle}")
        last_event = cycle
        ps = stamp * 1000
        if not accept:
            if not pending or pending[0][0] != cycle:
                raise ValueError(f"Unexpected or mistimed response at cycle {cycle}")
            _, vector = pending.popleft()
            counts["response_beats"] += 1
            counts["last_response_ps"] = ps
            if vector:
                counts["last_vector_response_ps"] = ps
            continue

        rw, address, strobe = match.group(3, 4, 5)
        addr, mask = int(address, 16), int(strobe, 16)
        g, delay, stalls = map(int, match.group(6, 7, 8))
        if (g, delay) != (gap, latency) or addr % BEAT:
            raise ValueError(f"Wrong timing controls or unaligned address at cycle {cycle}")
        spacing = cycle - last_accept
        if last_accept != -1 and spacing < gap:
            raise ValueError(f"Grant gap violation at cycle {cycle}")
        if stalls >= gap or (stalls and (last_accept == -1 or spacing != gap)):
            raise ValueError(f"Impossible stalls at cycle {cycle}")
        last_accept = cycle
        # AXI adapter forwards W.strb on reads too. It has no read semantics.
        size = BEAT if rw == "R" else mask.bit_count()
        counts.setdefault("first_accept_ps", ps)
        counts["accepted_beats"] += 1
        counts["stall_cycles"] += stalls
        counts["read_bytes" if rw == "R" else "write_bytes"] += size
        vector = vectors.get(addr)
        in_job = window is not None and window[0] <= ps < window[1]
        if in_job:
            counts["job_vector_bytes" if vector else "job_other_bytes"] += size
        pending.append((cycle + latency, vector))
        if vector:
            if addr in seen or rw != ("W" if vector == "z" else "R") or size != BEAT:
                raise ValueError(f"Duplicate, misdirected or partial {vector} beat at {address}")
            seen.add(addr)
            counts.setdefault("first_vector_ps", ps)
            counts[f"{vector}_beats"] += 1
            counts["vector_bytes"] += size
            counts["vector_stall_cycles"] += stalls
        else:
            counts["other_bytes"] += size
            counts["other_beats"] += 1
            if addr == symbols["args"]:
                if rw != "R" or counts["argument_bytes"]:
                    raise ValueError("Unexpected argument access")
                counts["argument_bytes"] = size
                counts["argument_ps"] = ps
            elif addr < text[1] and addr + BEAT > text[0]:
                if rw != "R":
                    raise ValueError("Write into executable section")
                counts["text_read_bytes"] += size
                if in_job:
                    counts["job_text_reads"] += size
            else:
                counts["remaining_read_bytes" if rw == "R" else "remaining_write_bytes"] += size

    if pending:
        raise ValueError(f"Missing response at cycle {pending[0][0]}")
    if len(seen) != len(vectors) or not counts["argument_bytes"]:
        raise ValueError(f"Incomplete vector or argument traffic ({len(seen)} vector beats)")
    counts["active_cycles"] = counts["accepted_beats"] + counts["stall_cycles"]
    counts["argument_payload_bytes"] = 40
    if window is not None:
        counts.setdefault("job_text_reads", 0)
        if (counts["job_vector_bytes"] != counts["vector_bytes"]
                or not window[0] <= counts["argument_ps"] < window[1]
                or counts["last_vector_response_ps"] >= window[1]):
            raise ValueError("Transfer outside the measurement window")
    for k in ("text_read_bytes", "remaining_read_bytes", "remaining_write_bytes"):
        counts.setdefault(k, 0)
    digest = hashlib.sha256(("\n".join(records) + "\n").encode()).hexdigest()
    return {"stock": False, "depth": depth, "gap": gap, "latency": latency,
            "trace_sha256": digest, **counts}


def analyze(run_dir, app_dir, window=None):
    """Return JSON-compatible complete-run accounting or raise on inconsistent traces."""
    run, app = Path(run_dir), Path(app_dir)
    req = json.loads((run / "request.json").read_text())
    with (run / "sim.log").open() as log:
        records = [line.rstrip("\n") for line in log if "WINGNUT_" in line]
    if req["stock"] is True:
        if records:
            raise ValueError("Unexpected overlay record in stock run")
        return {"stock": True}

    manifest = json.loads((app / "manifest.json").read_text())
    variant = f"t{manifest['tile']}-{manifest['kernel']}-b{manifest['buffers']}"
    gap, latency = req["gap"], req["latency"]
    control = run.name.startswith("control-")
    label = "control" if control else f"g{gap}-l{latency}"
    if (req["stock"] is not False or type(gap) is not int or type(latency) is not int
            or (gap, latency) not in ((1, 1), (4, 1), (16, 1), (4, 8), (4, 32))
            or (control and (gap, latency, manifest["tile"]) != (1, 1, 512))
            or run.name not in {f"{label}-{variant}-r1", f"{label}-{variant}-r2"}):
        raise ValueError("Run name or controls disagree with experiment")
    text = _layout(app, manifest, req)
    return _events(records, 1 if control else 32, gap, latency, manifest["symbols"], text, window)
