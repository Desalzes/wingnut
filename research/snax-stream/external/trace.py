"""Read EXP-070 external register-bus evidence without invoking the simulator.

All REQ rows denote upstream valid. Commit is valid at the DPI backing port.
The bus reader checks all traffic, including boot. The job reader also needs
the core marker's edge number from a separate witness and both host images.
"""

from hashlib import sha256
import json
from pathlib import Path
import re
from typing import NamedTuple


BASE = 0x81000000
SIZE = 0x6800
TAG = 0x51A70001
PROTOCOL = Path(__file__).resolve().parents[1] / "protocol.json"
SPEC_SHA = "437cd61124f98ac4828bb0677c84237cfe80cd351be4612c0a8a30e1121e3135"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class Event(NamedTuple):
    edge: int
    write: int
    commit: int
    addr: int
    mask: int
    wdata: int
    rdata: int


def counts():
    return dict(reads=0, writes=0, read_stalls=0, write_stalls=0, stalls=0, write_bytes=0)


def account(stats, event):
    if event.commit:
        stats["writes" if event.write else "reads"] += 1
        if event.write:
            stats["write_bytes"] += event.mask.bit_count()
    else:
        stats["stalls"] += 1
        stats["write_stalls" if event.write else "read_stalls"] += 1


def bus(path: Path, bits: int, gap: int, observe=None) -> dict:
    """Check every sparse sample. An optional observer receives every REQ Event.

    A RESET may cancel a pending request. An idle edge may never replace a
    held request. Read data is meaningful only on commit. Write FIFO fields
    can change while a read is held and are preserved in the trace digest.
    """
    require(type(bits) is int and bits in (64, 512), "unexpected bus width")
    require(type(gap) is int and gap in ((0,) if bits == 64 else (0, 1, 4, 16)), "invalid gap")
    prefix = rb"REQ ([1-9][0-9]*) ([01]) ([01]) ([01])"
    fields = b"".join(rb" ([0-9a-f]{%d})" % width for width in (12, bits//32, bits//4, bits//4))
    request = re.compile(prefix + fields + rb"\n")
    stats = counts()
    resets = []
    previous = 0
    next_free = 1
    pending = None
    digest = sha256()
    with path.open("rb") as stream:
        header = stream.readline()
        require(header == f"CONFIG {bits} {gap}\n".encode(), f"unexpected config in {path.name}")
        digest.update(b"CONFIG 512\n" if bits == 512 else header)
        for number, line in enumerate(stream, 2):
            digest.update(line)
            reset = re.fullmatch(rb"RESET ([1-9][0-9]*)\n", line)
            match = reset or request.fullmatch(line)
            require(match, f"{path.name}:{number} malformed row")
            edge = int(match[1])
            require(previous < edge <= 5_000_000, f"invalid {bits}-bit edge {edge}")
            if pending is not None:
                require(edge == previous+1, f"missing held request at {previous+1}")
            previous = edge
            if reset:
                resets.append(edge)
                pending = None
                next_free = edge+1
                continue
            write, ready, commit = map(int, match.groups()[1:4])
            event = Event(edge, write, commit, *(int(x, 16) for x in match.groups()[4:]))
            require(ready == commit == (edge >= next_free), f"incorrect {bits}-bit grant at {edge}")
            require((commit and not write) or not event.rdata, f"unexpected read data at {edge}")
            signature = (event.addr, write, event.mask if write else 0, event.wdata if write else 0)
            require(pending is None or pending == signature, f"held request changed at {edge}")
            pending = None if commit else signature
            if commit:
                next_free = edge + max(gap, 1)
            account(stats, event)
            if observe is not None:
                observe(event)
    require(resets and resets[0] == 1, f"missing initial reset in {path.name}")
    require(pending is None, f"unfinished request in {path.name}")
    return dict(stats, reset_edges=resets, last_event=previous, trace_sha256=digest.hexdigest())


def expected_image(host):
    """Derive every sign-extended int64 sum directly from row-major ternary bytes."""
    spec = PROTOCOL.read_bytes()
    require(sha256(spec).hexdigest() == SPEC_SHA, "changed EXP-070 registration")
    layout = json.loads(spec)["layout"]
    require(len(host) == SIZE and int.from_bytes(host[:4], "little") in (0, 1), "invalid host descriptor")
    weights, x = host[0x1000:0x5000], host[0x5000:0x5100]
    for key, data in (("weights", weights), ("x", x)):
        require(sha256(data).hexdigest() == layout[key]["sha256"], f"wrong {key} image")
    require(host[4:0x1000] + host[0x5100:] == b"\xa5"*(0x1000-4+SIZE-0x5100), "changed initial padding")
    result = bytearray(host)
    result[64:68] = TAG.to_bytes(4, "little")
    for row in range(256):
        total = 0
        for col, byte in enumerate(x):
            trit = weights[row*64 + col//4] >> (2*(col%4)) & 3
            require(trit != 3, "illegal host trit")
            total += (byte if byte < 128 else byte-256) * (0, 1, -1)[trit]
        offset = 0x6000 + row*8
        result[offset:offset+8] = total.to_bytes(8, "little", signed=True)
    require(sha256(result[0x6000:]).hexdigest() == layout["y"]["sha256"], "output oracle drift")
    return bytes(result)


def check(run: Path, gap: int, host: bytes, start: int) -> dict:
    """Validate the one-job host contract. Edges are absolute and one-based.

    Outside-host traffic is inventoried per direction and port. These rows do
    not identify the originating hart or distinguish fetches from other reads.
    'window' counts requests on start < edge <= end, 'outside' covers the run.
    The parity digest is SHA-256 over the two binary digests in wide, narrow
    order. Only the wide CONFIG gap token and its separating space are omitted.
    """
    require(type(start) is int and start > 0, "invalid start marker")
    require((run / "host.bin").read_bytes() == host, "recorded host differs")
    final = expected_image(host)
    require((run / "final.bin").read_bytes() == final, "unexpected final host image")
    outside = {k: counts() for k in ("narrow", "wide")}
    window = {k: counts() for k in outside}
    descriptor = end = None

    def narrow(e):
        nonlocal descriptor, end
        if e.edge > start and end is None:
            account(window["narrow"], e)
        if not BASE <= e.addr < BASE+SIZE:
            account(outside["narrow"], e)
        elif e.addr == BASE and not e.write:
            require(start < e.edge and descriptor is None, "early or repeated descriptor")
            require(e.rdata == int.from_bytes(host[:8], "little"), "wrong descriptor data")
            descriptor = e.edge
        elif e.addr == BASE+64 and e.write:
            require(descriptor is not None and end is None, "unexpected completion")
            require(e.mask == 15 and (e.wdata & 0xffffffff) == TAG, "wrong completion word")
            end = e.edge
        else:
            raise ValueError(f"unexpected narrow host access at {e.edge}")

    logs = run / "logs"
    control = bus(logs / "wn_narrow.trace", 64, 0, narrow)
    require(descriptor is not None and end is not None, "missing descriptor or completion")
    required = set(range(0x1000, 0x5100, 64)) | set(range(0x6000, SIZE, 64))
    incoming, outgoing = [], []
    payload = counts()

    def wide(e):
        if start < e.edge <= end:
            account(window["wide"], e)
        offset = e.addr - BASE
        if not 0 <= offset < SIZE:
            account(outside["wide"], e)
            return
        account(payload, e)
        require(descriptor < e.edge < end, f"payload outside job at {e.edge}")
        require(offset in required, f"duplicate, unaligned or unexpected payload at {e.edge}")
        require(e.write == (offset >= 0x6000), f"wrong payload direction at {e.edge}")
        if e.write:
            require(len(incoming) == 260 and e.mask == (1 << 64)-1, "early or partial output")
        if e.commit:
            data = e.wdata if e.write else e.rdata
            require(data.to_bytes(64, "little") == final[offset:offset+64], f"wrong payload at {e.edge}")
            required.remove(offset)
            (outgoing if e.write else incoming).append(e.edge)

    memory = bus(logs / "wn_wide.trace", 512, gap, wide)
    resets = memory["reset_edges"]
    require(resets == control["reset_edges"] and resets == list(range(1, len(resets)+1)) and
            resets[-1] < start, "inconsistent or interrupted job reset")
    require(not required and len(incoming) == 260 and len(outgoing) == 32, "incomplete payload")
    canonical = sha256(bytes.fromhex(memory["trace_sha256"] + control["trace_sha256"])).hexdigest()
    return dict(mode=host[0], gap=gap, start=start, descriptor=descriptor, end=end, elapsed=end-start,
                input_beats=len(incoming), output_beats=len(outgoing),
                first_input=incoming[0], last_input=incoming[-1], first_output=outgoing[0],
                last_output=outgoing[-1], narrow=control, wide=memory, outside=outside, window=window,
                payload=payload, trace_sha256=canonical)
