"""Offline DMA completion diagnostic for the fixed two-hart stream job."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

TRANSFERS = ((0x81001000, 0x10000000, 16384),
             (0x81005000, 0x10004000, 256),
             (0x10008300, 0x81006000, 2048))
MASK = (1 << 64) - 1
RESET = ["RESET 1", "RESET 2", "RESET 3"]


def require(ok, what):
    if not ok:
        raise ValueError(what)


def read_dma(path):
    lines = path.read_text("ascii").splitlines()
    require(lines[:4] == ["DMA1", *RESET] and re.fullmatch(r"END [0-9]+", lines[-1]),
            "DMA header, reset or footer")
    end = int(lines[-1].split()[1])
    require(4 < end <= 5_000_000, "DMA watchdog")
    events = defaultdict(list)
    # State is pre-edge. N and T change counters on the following edge.
    expected = [2, 1]
    state = None
    last, rank = 3, -1
    change = None
    for line in lines[4:-1]:
        kind, tick, *words = line.split()
        order = ("S", "Q", "R", "F", "N", "A", "W", "B", "T")
        require(kind in order, "unknown DMA event")
        i, t = order.index(kind), int(tick)
        require((last, rank) < (t, i) and 4 <= t <= end, "DMA event order")
        require(len(words) == (3, 4, 3, 3, 3, 5, 2, 2, 2)[i]
                and all(re.fullmatch("[0-9a-fA-F]{1,16}", w) for w in words),
                "DMA field encoding")
        args = tuple(int(w, 16) for w in words)
        if last != t and change is not None:
            require(t == change and kind == "S", "missing DMA counter transition")
            change = None
        if kind == "S":
            require(list(args[:2]) == expected and args[2] in (0, 1) and args != state,
                    "DMA counters or busy transition")
            state = args
        require(state is not None, "missing initial DMA state")
        if kind in ("N", "T"):
            expected[int(kind == "T")] += 1
            change = t + 1
        events[kind].append((t, *args))
        last, rank = t, i
    require(events["S"][:1] == [(4, 2, 1, 0)] and state == (5, 4, 0) and change is None,
            "initial or final DMA state")
    return events, end


def commands(e):
    states = iter(e["S"])
    following = next(states)
    regs, copies, req = [], [], []
    for t, op, rd, a, b in e["Q"]:
        while following and following[0] <= t:
            _, nxt, completed, busy = following
            following = next(states, None)
        require(rd == (op >> 7 & 31) and op & 0x707f == 0x2b, "DMA instruction")
        fn = op >> 25
        if fn in (0, 1):
            require(rd == 0 and fn == len(regs) and b == 0, "DMA address command")
            regs.append(a & 0xffffffff)  # hardware takes low word of sign-extended operand
        elif fn == 2:
            require(len(regs) == 2 and (op >> 20 & 31) == 0, "DMA copy command")
            copies.append((t, *regs, a))
            regs.clear()
            req.append((t, rd, nxt, None))
        else:
            selector = op >> 20 & 31
            require(fn == 4 and rd != 0 and selector < 3 and (op >> 15 & 31) == 0,
                    "unexpected status instruction")
            req.append((t, rd, (completed, nxt, busy)[selector], selector))
    require(not regs and copies == e["F"] and tuple(x[1:] for x in copies) == TRANSFERS,
            "wrong frontend transfers")
    require(len(req) == len(e["R"]), "unmatched accelerator replies")
    polls = []
    for (t, rd, want, sel), (u, dest, got, err) in zip(req, e["R"]):
        require(u > t and (rd, want, 0) == (dest, got, err), "DMA reply mismatch")
        if sel is not None:
            polls.append((t, u, sel, got))
    require(tuple(x[1:] for x in e["N"]) == TRANSFERS and
            all(f[0] <= n[0] for f, n in zip(copies, e["N"])), "ND issue mismatch")
    return polls


def bursts(e, committed):
    """Associate AW, W and B by order on this single-ID channel, allowing W before AW."""
    require(len(e["A"]) == len(e["B"]) and len(e["W"]) == 292,
            "missing AXI channel receipts")
    beat = burst = 0
    retired = []
    for transfer, (_, dst, length) in enumerate(TRANSFERS):
        pos = 0
        while pos < length:
            require(burst < len(e["A"]), "missing AW")
            at, addr, ident, n, size, incr = e["A"][burst]
            bt, bid, resp = e["B"][burst]
            require((addr, ident, size, incr) == (dst + pos, 0, 6, 1)
                    and 0 <= n <= 255 and (addr % 4096) + 64*(n+1) <= 4096
                    and pos + 64*(n+1) <= length, "AXI write burst")
            require(e["N"][transfer][0] <= at < bt and bid == ident and resp == 0,
                    "AXI B ID, order or error")
            for k in range(n+1):
                wt, last, strobe = e["W"][beat]
                require(e["N"][transfer][0] <= wt < bt and strobe == MASK and last == (k == n),
                        "AXI W order, strobe or last")
                if transfer == 2:
                    require(max(at, wt) <= committed[pos//64] <= bt,
                            "external commit outside originating AXI write")
                pos += 64
                beat += 1
            burst += 1
        retired.append((bt, 1, 0))
    require(len(e["A"]) == burst and retired == e["T"], "DMA retirement vs final B")


def external(path, wide, end):
    lines = path.read_text("ascii").splitlines()
    require(lines[1:4] == RESET and re.fullmatch(
        r"CONFIG 512 (0|1|4|16)" if wide else "CONFIG 64 0", lines[0]), "memory reset/config")
    gap = int(lines[0].split()[2])
    pending = None
    prev, earliest = 3, 4
    payload = []
    for line in lines[4:]:
        kind, tick, write, ready, commit, addr, strobe, data, rdata = line.split()
        t, wr, rdy, fire = map(int, (tick, write, ready, commit))
        a, s, d, r = (int(x, 16) for x in (addr, strobe, data, rdata))
        require(kind == "REQ" and prev < t <= end and wr in (0, 1)
                and rdy == fire == (t >= earliest), "memory handshake")
        row = (a, wr, s if wr else 0, d if wr else 0)
        require(pending is None or (t == prev + 1 and row == pending), "changed memory stall")
        prev, pending = t, None if fire else row
        if fire:
            earliest = t + gap
            if 0x81000000 <= a < 0x81006800:
                payload.append((t, a, wr, s, d, r))
    require(pending is None, "unterminated memory request")
    if wide:
        want = [(a, 0) for a in range(0x81001000, 0x81005100, 64)]
        want += [(a, 1) for a in range(0x81006000, 0x81006800, 64)]
        require([(p[1], p[2]) for p in payload] == want and
                all(p[3] == MASK for p in payload[-32:]), "wide payload map")
        return [p[0] for p in payload]
    require(len(payload) == 2 and payload[0][1:3] == (0x81000000, 0)
            and payload[0][5] in (0xa5a5a5a500000000, 0xa5a5a5a500000001)
            and payload[1][1:4] == (0x81000040, 1, 15)
            and payload[1][4] & 0xffffffff == 0x51a70001, "descriptor or success tag")
    return payload[0][0], payload[0][5] & 0xffffffff, payload[1][0]


def csr(path, mode, end):
    lines = path.read_text("ascii").splitlines()
    require(lines[-1:] == [f"END {end}"], "CSR clock mismatch")
    writes, reads = [], []
    it = iter(lines[:-1])
    previous = 3
    for line in it:
        kind, tick, reg, we, data = line.split()
        t, reg, value = int(tick), int(reg), int(data, 16)
        require(kind == "Q" and previous < t <= end and we in ("0", "1"), "CSR order")
        previous = t
        if we == "1":
            writes.append((t, reg, value))
        else:
            reply, at, word = next(it, "").split()
            previous = int(at)
            require(reply == "R" and previous == t + (reg == 974), "CSR response")
            reads.append((previous, reg, int(word, 16)))
    setup = [0x10004100, 0, 8, 2112, 8, 0x10008300, 0, 8, 256, 8]
    expected = list(enumerate(setup, 960)) + [(973, mode), (970, 1)]
    require([(r, v) for t, r, v in writes] == expected
            and [(r, v) for t, r, v in reads[:2]] == [(974, 0), (971, 0)]
            and 4 <= len(reads) <= 100003 and reads[1][0] < writes[0][0]
            and writes[-1][0] < reads[2][0], "CSR mode, reset or launch")
    require(all((r, v) == (974, mode*8 + 1) for t, r, v in reads[2:-2])
            and [(r, v) for t, r, v in reads[-2:]] == [(974, mode*8 + 3), (971, 0)],
            "CSR done or idle")
    return reads[0][0], reads[-1][0]


def check(run, *, require_completed=False):
    logs = Path(run) / "logs"
    e, end = read_dma(logs / "wn_dma.trace")
    polls = commands(e)
    payload = external(logs / "wn_wide.trace", True, end)
    descriptor, mode, tag = external(logs / "wn_narrow.trace", False, end)
    first, idle = csr(logs / "wn_csr.trace", mode, end)
    bursts(e, payload[-32:])
    require(descriptor < e["F"][0][0] <= e["N"][0][0] <= payload[0]
            and e["N"][1][0] <= payload[256] and payload[259] <= e["T"][1][0]
            < first < idle < e["F"][2][0] <= e["N"][2][0] <= payload[260],
            "inbound DMA, compute, outbound DMA order")
    phases = []
    for index, before in ((1, first), (2, tag)):
        after = e["F"][index][0]
        observed = [(t, u, sel, value) for t, u, sel, value in polls if after < t < before]
        require(observed and observed[-1][1] < before, "missing wait response")
        _, returned, sel, value = observed[-1]
        # A completed-ID loop must actually test each returned value before
        # polling again and stop at the first observation of its target.
        completed = ((sel, value) == (0, index + 2)
                     and all(a[2] == 0 and a[3] < value and a[1] < b[0]
                             for a, b in zip(observed, observed[1:])))
        require((sel, value) in ((2, 0), (0, index+2)), "terminal DMA poll")
        phases.append(dict(completed_observed=completed, last_poll_return=returned,
                           selector=sel, value=value,
                           retirement=e["T"][index][0]))
    post = sum(t > tag for t in payload[-32:])
    problems = []
    if payload[-1] >= tag:
        problems.append("success tag did not follow every external output commit")
    if require_completed and not all(p["completed_observed"] for p in phases):
        problems.append("missing or inconsistent completed-ID polling evidence")
    changes = [t for (t, _, _, busy), (_, _, _, old) in zip(e["S"][1:], e["S"])
               if busy != old and not busy and t >= e["F"][2][0]]
    require(changes, "no outbound busy fall")
    return dict(mode=mode, inbound=phases[0], outbound=phases[1], last_w=e["W"][-1][0],
                busy_falls=changes, last_commit=payload[-1], last_b=e["B"][-1][0],
                tag=tag, early_tag=payload[-1] >= tag, post_tag_writes=post,
                retired_before_tag=e["T"][-1][0] < tag, problems=problems)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--require-completed", action="store_true")
    args = parser.parse_args()
    try:
        result = check(args.run, require_completed=args.require_completed)
    except (OSError, ValueError, IndexError) as exc:
        print(json.dumps({"invalid": str(exc)}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return int(bool(result["problems"]))


if __name__ == "__main__":
    raise SystemExit(main())
