"""Verify a complete host transcript and the RTL-only port observations."""

from collections import defaultdict
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs
from source import SPEC, digest, require


def host(folder, variant):
    """Check every transfer. Construct the entire expected sequence of internal CSRs."""
    require((folder / "program.txt").read_bytes() == jobs.program(variant), "host program")
    lines = iter((folder / "host.log").read_text().splitlines())
    timeline = {f: [] for f in jobs.cases(variant)}
    counters = defaultdict(int)
    edge = -1
    for op, header, data, answer, error in jobs.operations(variant):
        if op == jobs.RESET:
            frame = header
            edge += 7
            require(next(lines, None) == f"R {frame} {edge}", "reset")
            start = edge
            continue
        if op == jobs.HALT:
            edge += 20
            require(next(lines, None) == f"END {edge}" and next(lines, None) is None and
                    edge < SPEC["simulation_watchdog_edges"], "trace tail")
            break
        addr = header & 8191
        kind = header >> 13 & 3
        csr = kind >= 2 and not error
        polls = 0
        while True:
            delay = 3 if error else (4 if csr and (kind == 3 or addr == 11) else 5)
            reply = start + delay
            hold = 2 + reply % 3 if frame % 2 else 0
            edge = reply + hold
            row = next(lines, "").split()
            require(len(row) == 9 and row[:7] == [str(frame), str(start), str(reply), str(edge),
                    str(op), f"{header:016x}", f"{data:016x}"] and row[8] == str(error), "host row")
            result = int(row[7], 16)
            require(row[7] == f"{result:016x}" and (result == answer or
                    op == jobs.POLL_PACK and result == 1 or op == jobs.POLL_TILE and result == 9),
                    "wrong reply")
            if csr:
                timeline[frame].append(("C", start + 3, int(kind == 3), addr, header >> 32))
                if kind == 2:
                    timeline[frame].append(("R", reply - 1, result))
            counters["commands"] += 1
            counters["rejected"] += error
            counters["held_edges"] += hold
            counters["readback"] += int(kind == 0 and not error)
            start = edge + 1
            if result == answer:
                require(op not in (jobs.POLL_PACK, jobs.POLL_TILE) or polls > 0, "missing busy status")
                break
            polls += 1
    return dict(**counters, edges=edge, log=digest(folder / "host.log")), timeline


def expected_pack():
    """Byte offsets in ownership order. Each transfer waits for its reply."""
    for block in range(32):
        for group in range(8):
            for i in range(8):
                yield 1, (8 * block + i) * 64 + 8 * group
            for i in range(8):
                yield 2, 0x4100 + 264 * (8 * group + i) + 8 * (1 + block)
    for pair in range(32):
        yield 1, 0x4000 + 8 * pair
        for i in (0, 1):
            yield 2, 0x4100 + 264 * (2 * pair + i)


def split_trace(lines, timeline):
    frames = {n: defaultdict(list) for n in timeline}
    previous = -1
    for line in lines:
        kind, n, t, *row = line.split()
        tick, frame = int(t), int(n)
        require(frame in frames and tick >= previous, "trace order")
        previous = tick
        d = frames[frame]
        if kind == "C":
            w, i, v = row
            d["csr"].append(("C", tick, int(w), int(i), int(v, 16)))
        elif kind == "R":
            value, = row
            d["csr"].append(("R", tick, int(value, 16)))
        elif kind == "D":
            status, busy, to_tile, from_tile, a, b = row
            require(busy in ("0", "1") and all(v in ("00", "01", "10", "11")
                    for v in (to_tile, from_tile)), "probe flags")
            d["D"].append((tick, int(status, 16), int(busy), to_tile, from_tile,
                           int(a, 16), int(b, 16)))
        elif kind == "M":
            stage, allow, valid, grant, ret, ra, wa, wd, rd = row
            require(stage in ("01", "10") and all(
                len(v) == 2 and set(v) <= {"0", "1"} for v in (allow, valid, grant, ret)),
                "invalid port flags")
            d[stage].append((tick, int(allow, 2), int(valid, 2), int(grant, 2), int(ret, 2),
                             int(ra, 16), int(wa, 16), int(wd, 16), int(rd, 16)))
        elif kind in ("I", "O"):
            value, = row
            d[kind].append((tick, int(value, 16)))
        else:
            require(kind == "S" and not row, "wrong event")
            d[kind].append(tick)
    for frame, d in frames.items():
        require(d["csr"] == timeline[frame], "CSR trace")
    return frames


def interval(csr, addr, terminal):
    start, = [t for k, t, *p in csr if k == "C" and p == [1, addr, 1]]
    stop, = [t for k, t, *p in csr if k == "R" and p == [terminal]]
    require(start < stop, "reversed phase")
    return start, stop


def grants(rows, frame, start, stop, image):
    """Check the external service pattern, held offers and one-edge replies."""
    require(len(rows) == stop - start, "incomplete owner interval")
    pending = rd = hold = read_stalls = write_stalls = 0
    held = None
    accepted = []
    for i, (tick, allow, valid, grant, ret, ra, wa, wd, data) in enumerate(rows, start + 1):
        enables = int((i-1) % 7 >= 2) + 2*int((i-1) % 11 >= 3) if frame % 2 else 3
        require(tick == i and allow == enables and grant == (valid & allow), "service")
        require((ret, data) == (pending, rd), "return identity")
        if hold & 1:
            require(valid & 1 and held[0] == ra, "changed read")
        if hold & 2:
            require(valid & 2 and held[1:] == (wa, wd), "changed write")
        require((valid & 1 or not ra) and (valid & 2 or not (wa or wd)) and
                not ((ra | wa) & 7) and max(ra, wa) < 0x8B00 and
                (valid != 3 or ra != wa), "address or enable")
        hold = valid & ~grant
        held = ra, wa, wd
        read_stalls += bool(hold & 1)
        write_stalls += bool(hold & 2)
        pending, rd = grant, image[ra // 8] if grant & 1 else 0
        if grant & 1:
            accepted.append((tick, 1, ra))
        if grant & 2:
            require(wd == image[wa // 8], "write data")
            accepted.append((tick, 2, wa))
    require(not pending and not hold and accepted and accepted[-1][0] + 1 < stop and
            (min(read_stalls, write_stalls) > 0 if frame % 2 else not (read_stalls or write_stalls)),
            "terminal status or stalls")
    return accepted, dict(read_stalls=read_stalls, write_stalls=write_stalls)


def check_pack(frame, d, image):
    terminal = 7 if frame in (jobs.FIRST, jobs.LAST) else 3
    start, end = interval(d["csr"], 15, terminal)
    rows = d["10"]
    require(d["D"][:len(rows)] == [(edge, 0, 0, "00", "01", 0, 0)
            for edge in range(start + 1, end + 1)], "packer ownership")
    accepted, stalls = grants(rows, frame, start, end, image)
    require([(port, addr) for _, port, addr in accepted] == list(expected_pack()),
            "converter order")
    for tick, _, valid, _, reply, *_ in rows:
        require(valid == 0 if reply or tick > accepted[-1][0] else valid in (1, 2),
                "converter overlap or bubble")
    polls = [(t, value) for k, t, value, *rest in d["csr"] if k == "R" and start < t <= end]
    last_reply = accepted[-1][0] + 1
    require(all(value == (1 if t - 1 <= last_reply else terminal) for t, value in polls),
            "pack status timing")
    return dict(**stalls, reads=2080, writes=2112, terminal=terminal)


def check_mover(frame, d, image):
    start, end = interval(d["csr"], 10, 11)
    require(d["S"] == [start], "launch pulse")
    accepted, stalls = grants(d["01"], frame, start, end, image)
    # A final grant G still owes its reply at G+1. Earliest registered
    # completion is visible at G+3 and a poll sampling it replies at G+4.
    last = accepted[-1][0]
    require(end >= last + 4, "premature completion")
    require(all(value == (9 if t < last + 4 else 11)
                for k, t, value, *rest in d["csr"] if k == "R" and start < t <= end),
            "terminal poll")
    require([(port, addr) for _, port, addr in accepted] ==
            [(1, addr) for addr in range(0x4100, 0x8300, 8)] +
            [(2, addr) for addr in range(0x8300, 0x8b00, 8)], "mover port order")
    it, ot = d["I"], d["O"]
    for seq, a, b in ((it, jobs.P, jobs.Y), (ot, jobs.Y, jobs.N)):
        times = [t for t, _ in seq]
        require(tuple(v for _, v in seq) == image[a:b] and times == sorted(set(times))
                and start < times[0] <= times[-1] < end, "tile data or order")
    require(it[-1][0] < ot[0][0] and
            all(it[i+1][0] == it[i][0] + 17 for i in range(0, 2112, 33)), "table setup")
    take, put = {t for t, _ in it}, {t for t, _ in ot}
    owed = held = peak = reads = takes = puts = writes = 0
    probes = d["D"][len(d["10"]):]
    for row, probe in zip(d["01"], probes, strict=True):
        t, _, valid, grant, _, ra, wa, wd, _ = row
        moment, status, busy, front, back, i_data, o_data = probe
        require(moment == t and status == (9 if t < last + 3 else 11)
                and busy == int(t <= last + 1), "mover status")
        require((front == "11") == (t in take) and (back == "11") == (t in put)
                and bool(owed) == (front[0] == "1") and (held < 8) == (back[1] == "1"),
                "stream handshake")
        require(i_data == (image[jobs.P + takes] if owed else 0) and
                o_data == (image[jobs.Y + puts] if back[0] == "1" else 0), "held stream data")
        # A returning input may pass directly to the tile on this edge.
        # The writer is registered, so an empty queue cannot already offer a put.
        require(bool(valid & 2) == bool(held) and
                (not held or (wa == 0x8300 + 8*writes and wd == image[jobs.Y + writes])),
                "writer offer")
        if t in take:
            require(owed > 0, "input underflow")
            owed -= 1
            takes += 1
        require(bool(valid & 1) == (t >= start + 2 and reads < 2112 and owed < 8)
                and (not valid & 1 or ra == 0x4100 + 8*reads), "reader offer")
        if grant & 2:
            require(held > 0, "output underflow")
            held -= 1
            writes += 1
        reads += grant & 1
        puts += t in put
        owed += grant & 1
        held += t in put
        require(max(owed, held) <= 8, "credit overflow")
        peak = max(peak, owed)
    require(peak == 8 and owed == held == 0, "undrained")
    return dict(**stalls, reads=2112, writes=256, setup=1024, max_owed=peak)


def internal(path, timeline):
    result = {}
    with path.open() as f:
        frames = split_trace(f, timeline)
    for frame, d in frames.items():
        item = {}
        require([row[0] for row in d["D"]] == [row[0] for row in d["10"] + d["01"]],
                "owner timeline")
        _, image = jobs.memory(frame)
        if frame >= 2:
            item["packer"] = check_pack(frame, d, image)
        else:
            require(not d["10"], "unexpected packer access")
        if frame in (jobs.FIRST, jobs.LAST):
            require(not any(d[k] for k in ("01", "I", "O", "S")), "tile on fault")
        else:
            item["tile"] = check_mover(frame, d, image)
        result[str(frame)] = item
    return dict(frames=result, log=digest(path))


def verify(folder, variant, rtl):
    receipt, timeline = host(folder, variant)
    return dict(host=receipt, internal=internal(folder / "internal.log", timeline) if rtl else None)
