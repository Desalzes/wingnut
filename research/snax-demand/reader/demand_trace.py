"""Independent EXP-077 direct-path WN1 reader for the D and C designs.

Grant tuples are (sampled edge, local byte address, byte enable, uint64 data).
Only a one-edge return is outstanding. A stalled offer reserves its word, but
there is no writer queue. The caller checks the arm identity, CSR and banks.
"""

from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path


# Load only the pinned wire-format helpers. Do not resolve a generic 'trace'
# or 'rtl' through another study's import path.
STREAM = Path(__file__).resolve().parents[2] / "snax-stream"
PARSER = STREAM / "rtl/trace.py"
if sha256(PARSER.read_bytes()).hexdigest() != "8a163bf16318bcf17aede27c428a6c80e810ea403b02cf4b7ab8d3050115b05c":
    raise ValueError("unexpected WN1 reader")
_spec = spec_from_file_location("wn_direct_format", PARSER)
_wn = module_from_spec(_spec)
_spec.loader.exec_module(_wn)
check = _wn.check
_raw = (STREAM / "protocol.json").read_bytes()
check(sha256(_raw).hexdigest() == _wn.PROTOCOL, "unexpected fixture contract")
_contract = json.loads(_raw)
LIMIT = _contract["watchdog_edges"]


def inactive(path, end):
    """A rejected pack job has only initial reset, release and footer."""
    check(type(end) is int and 4 <= end <= LIMIT, "invalid stop")
    # The direct writer deasserts out_ready while idle.
    rows = _wn.samples(path, end)
    for expected in ((1, (0,) * 21), (4, (16,) + (0,) * 20), (end, 0)):
        check(next(rows, None) == expected, "activity on rejected job")


def verify(path, packed_path, expected_path, arm):
    check(arm in ("D", "C"), "expected D or C")
    data = _wn.words(packed_path, _contract["layout"]["packed"])
    results = _wn.words(expected_path, _contract["layout"]["y"])
    reads, writes = [], []
    status = mode_we = start = done = previous = 0
    first = last = setup = cooldown = 0
    read_stalls = write_stalls = replacements = chained = 0
    follow = wr_due = False
    pending = None
    owed = queued = peak = reserved = writer_peak = 0

    for edge, row in _wn.samples(path, LIMIT):
        if isinstance(row, int):
            check(done and row == status == 11 and setup == 64 * 16
                  and not (pending or wr_due or cooldown or owed or queued)
                  and (len(reads), len(writes)) == (2112, 256), "incomplete job", edge)
            return dict(reads=reads, writes=writes, mode=1, mode_we=mode_we, start=start,
                        done=done, last_edge=edge, tile_first=first, tile_last=last,
                        max_owed=peak, max_reserved=reserved, max_writer=writer_peak, setup_edges=setup,
                        read_stalls=read_stalls, write_stalls=write_stalls,
                        replacement_offers=replacements, replacement_grants=chained)
        (ctl, actual, rq, ra, rs, wq, wa, ws, wd, br, bra, brs, brd, response,
         bw, bwa, bws, bwd, tile, din, dout) = row
        check(not follow or edge == previous + 1, "missing live edge", edge)
        check(previous != 1 or edge == 4, "missing reset release", edge)
        previous = edge
        reset_n, configure, bit, launch, busy = (bool(ctl & k) for k in (16, 8, 4, 2, 1))
        check(reset_n == (edge >= 4), "reset", edge)
        live = status == 9
        check(actual == status and busy == live, "STATUS or busy", edge)
        check(bit == configure and (not configure or (reset_n and status == 0)), "mode", edge)
        check(not launch or status == 8, "start", edge)
        check(edge in (1, 4) or follow or configure or launch, "unexpected idle row", edge)
        follow = configure or launch or live
        if status == 11 and not done:
            done = edge

        # Each completed read is also a tile take. No input or result FIFO.
        nr, nw = len(reads), len(writes)
        rd_due = pending is not None
        can_take = live and not cooldown and (nr < len(data) or nw == len(results))
        check(not rd_due or can_take, "no consumer for read", edge)
        header = rd_due and nr % 33 == 0
        next_word = nr + int(rd_due)
        offer = (can_take and next_word < len(data) and
                 (not rd_due or (arm == "C" and not header)))
        rr = bool(rq & 2)
        grant = offer and rr
        # Rebuilding every address from the cursor also checks every stall.
        addr, mask = (0x4100 + 8 * next_word, 255) if offer else (0, 0)
        check(rq == 20*offer + 8*grant + 2*rr + rd_due, "read offer or reply", edge)
        check((ra, rs) == (addr, mask) and (br, bra, brs, brd) ==
              (8*offer + 4*rr + rd_due, addr, mask, 0), "read bus", edge)
        source_word = data[nr] if rd_due else 0
        check(response == din == source_word, "read or tile input payload", edge)

        # The last weight traverses two stages before the first visible result.
        # The tile returns to header-ready on the final acknowledgment edge.
        write = bool(live and last and edge >= last + 3 and nw < len(results))
        wr = bool(wq & 2)
        store = write and wr
        value = results[nw] if write else 0
        payload = (0x8300 + 8*nw, 255, value) if write else (0, 0, 0)
        check(wq == 4*write + 2*wr + wr_due and bw == 10*write + 4*wr + wr_due,
              "write offer or reply", edge)
        check((wa, ws, wd) == (bwa, bws, bwd) == payload and dout == value,
              "write or tile output payload", edge)
        check(tile == 8*rd_due + 4*can_take + 2*write + (live and wr),
              "tile schedule or backpressure", edge)

        if cooldown:
            setup += 1
            cooldown -= 1
        if rd_due:
            reads.append((*pending, response))
            first = first or edge
            if header:
                cooldown = 16
            if len(reads) == len(data):
                last = edge
        if store:
            writes.append((edge, bwa, bws, bwd))
        read_stalls += int(offer and not rr)
        write_stalls += int(write and not wr)
        replacements += int(offer and rd_due)
        chained += int(grant and rd_due)
        if configure:
            mode_we, status = edge, 8
        if launch:
            start, status = edge, 9
        if wr_due and nw == len(results):
            status = 11
        # Reconcile accepted bus transfers with sampled tile handshakes.
        owed += int(grant) - int(tile & 12 == 12)
        queued += int(tile & 3 == 3) - int(store)
        reserved = max(reserved, owed + int(offer and not rr))
        peak = max(peak, owed)
        writer_peak = max(writer_peak, queued)
        check(0 <= owed <= reserved <= 1 and queued == 0, "direct occupancy", edge)
        pending = (edge, bra, brs) if grant else None
        wr_due = store
    raise ValueError("missing trace footer")


def timing(path, acc):
    """Equivalent summary to the stream reader, using direct service rules."""
    busy = first = held = 0
    takes = []
    for edge, row in _wn.samples(path, LIMIT):
        if isinstance(row, int):
            check((edge, row) == (acc["last_edge"], 11), "timing footer")
            break
        ctl, _, req = row[:3]
        if ctl & 1 and not busy:
            busy = edge
        if req & 16 and not first:
            first = edge
        held += int(bool(req & 4) and not req & 2)
        if row[-3] & 12 == 12:
            takes.append(edge)
    check(busy == first == acc["start"] + 1 and held == acc["read_stalls"],
          "direct startup or stalls")
    check(acc["mode"] == 1 and acc["max_owed"] == acc["max_reserved"] == 1 and
          acc["max_writer"] == 0 and acc["setup_edges"] == 1024 and len(acc["writes"]) == 256,
          "direct transfer summary")
    check(len(takes) == len(acc["reads"]) == 2112 and
          all(t == grant[0]+1 for t, grant in zip(takes, acc["reads"], strict=True)),
          "direct reply ages")
    bursts = sum(takes[i+32] - takes[i+1] == 31 for i in range(0, len(takes), 33))
    return dict(busy=busy, first_raw=first, held=held, full_bursts=bursts,
                grant_to_take=[[1, len(takes)]])
