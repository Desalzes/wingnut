"""Check the two inbound iDMA transfers on EXP-071's rejected trit control.

Call after sw.fault.check, which validates the input, packing, idle accelerator,
error propagation, exit and untouched outputs. No successful-job stand-ins.
"""

from bisect import bisect_left, bisect_right
from pathlib import Path
import re
import sys

sys.path.append(str(Path(__file__).resolve().parents[1] / "snax-stream"))
from external import banks
from external.trace import require
from sw import fault


# dma.svh prints one-based decimal edges and full-width lowercase %x fields.
WIDTHS = dict(S=(8, 8, 1), Q=(8, 2, 16, 16), R=(2, 16, 1),
              F=(12, 12, 12), N=(12, 12, 12), A=(12, 1, 2, 1, 1),
              W=(1, 16), B=(1, 1), T=(1, 1))
PATTERNS = {k: re.compile(k.encode() + rb" ([1-9][0-9]{0,6})" +
                         b"".join(rb" ([0-9a-f]{%d})" % n for n in widths) + rb"\n")
            for k, widths in WIDTHS.items()}


def read(path, error, end):
    require(4 < error < end <= 5_000_000, "invalid fault boundaries")
    rows = {k: [] for k in WIDTHS}
    previous = (3, 0)
    with path.open("rb") as stream:
        header = b"DMA1\nRESET 1\nRESET 2\nRESET 3\n"
        require(stream.read(len(header)) == header, "DMA header or reset")
        while (line := stream.readline(128)) != f"END {end}\n".encode():
            k = line[:1].decode("ascii")
            m = k in PATTERNS and PATTERNS[k].fullmatch(line)
            require(m, "malformed DMA record or missing END")
            t = int(m[1])
            rank = tuple(WIDTHS).index(k)
            require(4 <= t < error and previous < (t, rank), "DMA order or late activity")
            previous = (t, rank)
            rows[k].append((t, *(int(x, 16) for x in m.groups()[1:])))
        require(not stream.read(1), "trailing DMA data")
    return rows


def states(e):
    issue = [r[0] for r in e["N"]]
    retire = [r[0] for r in e["T"]]
    state = {t: (n, c, busy) for t, n, c, busy in e["S"]}
    require(len(issue) == len(retire) == len(e["F"]) == 2 and state.get(4) == (2, 1, 0)
            and e["S"][-1][1:] == (4, 3, 0)
            and all(t+1 in state for t in issue+retire), "DMA counter transitions")
    previous = None
    for t, values in state.items():
        require((t == 4 or t >= e["F"][0][0]) and values != previous and
                values[2] in (0, 1) and values[:2] ==
                (2+bisect_left(issue, t), 1+bisect_left(retire, t)), "wrong pre-edge DMA state")
        previous = values
    # idma_nd_midend includes ND valid in stage_done. idma_transport_layer_rw_axi
    # includes write datapath valid in busy. Neither establishes B receipt.
    changes = list(state)
    for row in e["N"] + e["W"]:
        require(state[changes[bisect_right(changes, row[0])-1]][2], "DMA active while idle")
    return issue, retire


def commands(e, descriptor, conversion):
    issue, retire = states(e)
    copies = [(0x81001000, 0x10000000, 16384), (0x81005000, 0x10004000, 256)]
    q = e["Q"]
    require(len(q) > 6 and len(e["R"]) == len(q)-4 and q[0][0] > descriptor,
            "missing or extra fault commands")
    for i, (src, dst, size) in enumerate(copies):
        setup = [(0x00d6002b, 0, 0xffffffff00000000 | src, 0),
                 (0x02b5002b, 0, dst, 0), (0x0407052b, 10, size, 0)]
        require([row[1:] for row in q[i*3:i*3+3]] == setup, "address or copy operand")
        t = q[3*i+2][0]
        u, rd, value, err = e["R"][i]
        require(t < u < retire[i] and (rd, value, err) == (10, i+2, 0)
                and bisect_left(issue, t) == i, "copy ID or response order")
    require(e["F"] == [(q[2][0], *copies[0]), (q[5][0], *copies[1])]
            and [row[1:] for row in e["N"]] == copies
            and all(front[0] <= nd[0] for front, nd in zip(e["F"], e["N"])),
            "fault DMA enqueue or issue")
    previous = None
    for request, response in zip(q[6:], e["R"][2:], strict=True):
        t, u = request[0], response[0]
        # A poll at T sees the old counter. A later reply still carries that sample.
        expected = 1 + bisect_left(retire, t)
        # Registered result, dependent branch, fence and barrier precede conversion.
        require(request[1:] == (0x080002ab, 5, 0, 0) and t < u and u+4 < conversion
                and (previous is None or t >= previous+4)
                and response[1:] == (5, expected, 0) and (expected == 3) == (u == e["R"][-1][0]),
                "wrong completed-ID polling or first equality")
        previous = u


def check(run: Path, result: dict) -> dict:
    """Bind every AXI write to its incoming read, eight SRAM lanes and B."""
    logs = run/"logs"
    end, error = result["last_edge"], result["error_edge"]
    e = read(logs/"wn_dma.trace", error, end)
    image = (run/"host.bin").read_bytes()
    descriptor, beats, observed_error, _, _ = fault.transfers(logs, image, end)
    require(error == observed_error, "fault result mismatch")
    lanes, markers, reset = [], [], []
    conversion = error
    for t, addr, write, mask, _ in banks.events(logs/"wn_banks.trace", image[0x1000:0x5100],
                                              markers, reset, end):
        if addr >= banks.LIMIT:
            continue
        if addr < banks.PACKED and write:
            require(mask == 255, "partial SRAM write")
            lanes.append((t, addr))
        else:
            require(addr < banks.Y, "unexpected result DMA")
            conversion = min(conversion, t)
    require(reset == [1, 2, 3] and len(lanes) == 2080 and conversion < error,
            "fault SRAM coverage")
    commands(e, descriptor, conversion)
    require(len(e["A"]) == len(e["B"]) == 5 and len(e["W"]) == 260, "fault burst count")
    for i, (aw, response) in enumerate(zip(e["A"], e["B"])):
        count = 64 if i < 4 else 4
        b, bid, code = response
        issued = e["N"][int(i == 4)][0]
        require(aw[1:] == (0x10000000 + 4096*i, 0, count-1, 6, 1)
                and issued <= aw[0] < b and bid == code == 0, "bad fault AW or B")
        for j in range(count):
            k = 64*i + j
            w, last, strobe = e["W"][k]
            stored = lanes[8*k][0]
            require(issued <= beats[k] < w < b and max(aw[0], w) <= stored <= b
                    and last == (j == count-1) and strobe == (1 << 64)-1
                    and lanes[8*k:8*k+8] == [(stored, 64*k+8*n) for n in range(8)],
                    f"fault DMA beat {k}")
    require(e["T"] == [(t, 1, 0) for t, _, _ in e["B"][-2:]], "invalid fault retirement")
    return dict(result, last_b=e["B"][-1][0], last_reply=e["R"][-1][0],
                last_request=e["Q"][-1][0], polls=len(e["Q"])-6, conversion=conversion,
                retirements=[row[0] for row in e["T"]], last_store=lanes[-1][0])
