"""Check one EXP-070 accelerator trace. No bank commit or elapsed-time claim.

verify(path, packed_path, expected_path, mode) returns one-based core edges.
reads and writes are (grant edge, local byte address, strobe, uint64 data).
Read data comes from the matching P event one edge later. 'done' is the
first edge sampling STATUS.done, not an inferred external completion.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

PROTOCOL = "437cd61124f98ac4828bb0677c84237cfe80cd351be4612c0a8a30e1121e3135"
# ctl status | reader Q/P | writer Q/P | external R | external W | tile
BITS = (5, 32, 5, 17, 8, 3, 17, 8, 64, 4, 17, 8, 64, 64, 4, 17, 8, 64, 4, 64, 64)
DEC = r"([1-9][0-9]{0,6})"
HEX = " ".join("([0-9a-fA-F]{%d})" % ((width + 3)//4) for width in BITS)
ROW = re.compile(r"E " + DEC + " " + HEX + r"\n")
END = re.compile(r"END " + DEC + " " + DEC + r" ([0-9a-fA-F]{8})\n")


def check(ok, message, edge=0):
    if not ok:
        raise ValueError(f"edge {edge}: {message}" if edge else message)


def words(path, region):
    data = Path(path).read_bytes()
    check(len(data) == region["bytes"] and hashlib.sha256(data).hexdigest() == region["sha256"],
          "fixture size or digest mismatch at " + region["offset"])
    return struct.unpack(f"<{len(data)//8}Q", data)


def samples(path, limit):
    """The emitter is sparse outside the job. The final() footer is mandatory."""
    previous = rows = 0
    with Path(path).open(encoding="ascii", newline="") as stream:
        check(stream.readline(10) == "WN1\n", "missing trace header")
        while True:
            line = stream.readline(256)
            end = END.fullmatch(line)
            if end:
                last, count, status = end.groups()
                check(previous <= int(last) <= limit and int(count) == rows
                      and not stream.read(1), "invalid footer or trailing data")
                yield int(last), int(status, 16)
                return
            match = ROW.fullmatch(line)
            check(match, f"malformed row {rows+1} or missing footer")
            edge = int(match[1])
            fields = tuple(int(value, 16) for value in match.groups()[1:])
            check(previous < edge <= limit and (rows or edge == 1), "edge order or bound", edge)
            check(all(v < 1 << b for v, b in zip(fields, BITS)), "signal width", edge)
            previous = edge
            rows += 1
            yield edge, fields


def verify(path, packed_path, expected_path, mode):
    check(type(mode) is int and mode in (0, 1), "mode must be 0 or 1")
    config = Path(__file__).resolve().parents[1].joinpath("protocol.json").read_bytes()
    check(hashlib.sha256(config).hexdigest() == PROTOCOL, "unexpected protocol")
    protocol = json.loads(config)
    data = words(packed_path, protocol["layout"]["packed"])
    results = words(expected_path, protocol["layout"]["y"])
    cap = 8 if mode else 1

    reads, writes = [], []
    takes = puts = peak = reserved = writer_peak = 0
    mode_we = start = done = first = last = 0
    status = previous = resume = setup = 0
    released = follow = busy_seen = busy_fell = raw_seen = False
    read_pending = write_pending = False
    for edge, row in samples(path, protocol["watchdog_edges"]):
        if isinstance(row, int):
            check(done and row == status == (mode << 3 | 3), "missing or bad final status", edge)
            return dict(reads=reads, writes=writes, mode=mode, mode_we=mode_we, start=start,
                        done=done, last_edge=edge, tile_first=first, tile_last=last,
                        max_owed=peak, max_reserved=reserved, max_writer=writer_peak,
                        setup_edges=setup)
        (ctl, actual, rq, ra, rs, wq, wa, ws, wd, br, bra, brs, brd, response,
         bw, bwa, bws, bwd, tile, din, dout) = row

        check(not follow or edge == previous + 1, "missing live edge", edge)
        previous = edge
        check(actual == status, "STATUS mismatch", edge)
        reset_n, configure, bit, launch, busy = (bool(ctl & flag) for flag in (16, 8, 4, 2, 1))
        check(not (edge == 1 and reset_n) and (reset_n or not released), "reset sequence", edge)
        released = reset_n
        live = bool(status & 1 and not status & 2)
        follow = configure or launch or live
        check(not bit or configure, "unmasked mode", edge)
        if configure:
            check(reset_n and not mode_we and bit == mode, "mode write", edge)
            mode_we = edge
            status = mode << 3
        if launch:
            check(mode_we and mode_we < edge and not start, "start sequence", edge)
            start = edge
            status |= 1
        if actual & 2 and not done:
            done = edge

        nr, nw = len(reads), len(writes)
        owed, buffered = nr - takes, puts - nw
        raw, gated_ready, exposed, rr, rp = (bool(rq & flag) for flag in (16, 8, 4, 2, 1))
        write, wr, wp = (bool(wq & flag) for flag in (4, 2, 1))
        iv, ir, ov, ready = (bool(tile & flag) for flag in (8, 4, 2, 1))
        take, put = iv and ir, ov and ready
        if not live:
            check(not (busy or raw or write or iv or ir or ov), "off-job activity", edge)
        else:
            check(busy or (not busy_seen and not raw) or nw == len(results),
                  "busy dropped during job", edge)
            check(not (busy_fell and busy), "mover restarted", edge)
            busy_fell |= busy_seen and not busy
            busy_seen |= busy
            # After a header the frozen table builds on the next 16 edges.
            # The last weight traverses two pipeline stages before row 0.
            setup += int(edge < resume)
            check(ir == (edge >= resume and (not last or puts == len(results))),
                  "tile input ready / setup", edge)
            check(ov == bool(last and edge >= last + 3 and puts < len(results)),
                  "tile output schedule", edge)
            check(ready == (buffered < 8), "registered writer ready", edge)
        check(iv == (owed > 0) and din == (data[takes] if iv else 0),
              "tile input availability or value", edge)
        check(dout == (results[puts] if ov else 0), "tile output value", edge)

        # A held address cannot advance. After the first raw offer the
        # unit-stride AGU can present one address per edge, subject only to
        # the response queue credit. This also checks raw holds behind a fence.
        raw_seen |= raw
        check(raw == (raw_seen and nr < len(data) and (owed < 8 or take)),
              "missing or spurious raw offer", edge)
        check((ra, rs) == ((0x4100 + nr*8, 255) if raw else (0, 0)), "raw payload", edge)
        # Compute space AFTER retirement. Demand must not replace a header.
        space = owed - int(take) < cap
        eligible = mode or (ir and not (take and takes % 33 == 0))
        permit = bool(live and nr < len(data) and space and eligible)
        check(exposed == (raw and permit) and gated_ready == (rr and permit),
              "read exposure or ready", edge)
        check(br == (exposed*8 + rr*4 + rp) and brd == 0
              and (bra, brs) == ((ra, rs) if exposed else (0, 0)), "read bus", edge)
        check(write == (buffered > 0), "writer occupancy", edge)
        check((wa, ws, wd) == ((0x8300 + nw*8, 255, results[nw]) if write else (0, 0, 0)),
              "writer payload", edge)
        check(bw == (write*10 + wr*4 + wp) and (bwa, bws, bwd) == (wa, ws, wd),
              "write bus", edge)
        check((rp, wp) == (read_pending, write_pending), "response timing", edge)
        check(response == (data[nr-1] if rp else 0), "read response data", edge)
        if rp:
            reads[-1] = (*reads[-1][:3], response)

        if (live and busy_seen and not busy and not rp and not wp
                and nr == takes == len(data) and nw == puts == len(results)):
            check(setup == 64 * 16, "incomplete setup", edge)
            status |= 2  # visible on the following sampled edge

        if take:
            first = first or edge
            if takes % 33 == 0:
                resume = edge + 17
            takes += 1
            if takes == len(data):
                last = edge
        puts += int(put)
        read_pending = exposed and rr
        write_pending = write and wr
        if read_pending:
            reads.append((edge, bra, brs, None))
        if write_pending:
            writes.append((edge, bwa, bws, bwd))
        # Only exposed, ungranted reads reserve an additional credit.
        occupied = len(reads) - takes
        held = int(exposed and not rr)
        peak = max(peak, occupied)
        reserved = max(reserved, occupied + held)
        writer_peak = max(writer_peak, puts - len(writes))
        check(0 <= occupied <= occupied + held <= cap and 0 <= puts - len(writes) <= 8,
              "occupancy or reservation", edge)
    raise ValueError("trace ended without footer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace")
    parser.add_argument("packed")
    parser.add_argument("expected")
    parser.add_argument("mode", type=int, choices=(0, 1))
    args = parser.parse_args()
    print(json.dumps(verify(args.trace, args.packed, args.expected, args.mode), sort_keys=True))
