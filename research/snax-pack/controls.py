"""Join the two status interfaces to the physical ownership and mover edges."""

from hashlib import sha256
from pathlib import Path

from packio import require
from sw import csr
from rtl import trace as tile


def check(path: Path, owner, flags, inbound, acc=None):
    """Register 976 samples on Q and answers on the following edge, like 974."""
    end = owner["last_edge"]
    fault = bool(sum(owner["stripe_errors"]))
    require(fault == (acc is None), "tile on rejected data")
    raw = path.read_bytes()
    lines = iter(raw.splitlines(keepends=True))
    previous = inbound["last_reply"]
    require(set(flags["stripes"]) == {"0","1"} and previous < min(flags["stripes"].values()),
            "stripe result before inbound retirement")
    reads = writes = 0

    def request(address, distance, value=None):
        nonlocal previous, reads, writes
        q = csr.Q.fullmatch(next(lines, b""))
        require(q and int(q[2]) == address and int(q[3]) == (value is not None) and
                int(q[4],16) == (value or 0), f"wrong request {address}")
        t = int(q[1])
        require(previous+distance <= t < end, f"request order {address}")
        previous = t
        if value is not None:
            writes += 1
            return t
        r = csr.R.fullmatch(next(lines, b""))
        require(r and int(r[1]) == t+int(address != 971), f"reply edge {address}")
        reads += 1
        return t, int(r[2],16)

    pack = None
    if owner["start"] is not None:
        pre, val = request(976, 5)
        require(val == 0, "stale pack status")
        start = request(975, 5, 1)
        require(start == owner["start"], "pack start not witnessed")
        for polls in range(1, 100_001):
            # Q follows issue by one edge. A dependent issue waits for R+2
            # (registered reply and scoreboard). The 0x7b4 loop has five
            # instructions plus three edges for the immediately dependent BNE.
            edge, status = request(976, 4 if polls == 1 else 8)
            # The final write return is consumed on the edge, so a Q accepted
            # on that same edge still observes the busy state.
            visible = edge > owner["last_return"]
            require(status == (owner["pack_status"] if visible else 1), "wrong pack reply")
            if visible:
                break
        else:
            raise ValueError("missing final pack reply")
        require(status == (7 if fault else 3) and edge+1 < flags["stripes"]["0"],
                "early pack result or flag")
        pack = dict(initial=pre, start=start, terminal=edge, result=status, polls=polls)
    else:
        require(owner["pack_status"] == 0, "software pack activity")

    compute = None
    if not fault:
        _, packed, finished = owner["markers"]
        require(previous < packed < acc["mode_we"] < acc["start"] < acc["done"] < finished < end
                and acc["mode"] == 1 and acc["last_edge"] == end, "tile phase")
        previous = packed
        initial, status = request(974, 1)
        _, busy = request(971, 5)
        require(status == busy == 0, "stale tile")
        # Minimum instruction distances in the linked common compute path.
        for k, (value, gap) in enumerate(zip(csr.CONFIG, (7,3,1,1,3,1,3,1,1,1), strict=True)):
            request(960+k, gap, value)
        require(request(973, 1, 1) == acc["mode_we"] and request(970, 1, 1) == acc["start"],
                "configuration mismatch")
        for polls in range(1, 100_001):
            # Eight instructions from 0x83c to its repeat, five to 0x870.
            edge, status = request(974, 2 if polls == 1 else 11)
            if polls == 1:
                first = edge
            require(status == (11 if edge >= acc["done"] else 9), "wrong tile reply")
            if edge >= acc["done"]:
                break
        else:
            raise ValueError("missing final tile reply")
        idle, busy = request(971, 8)
        # BUSY bypasses on Q. The fence and marker still follow its branch.
        require(busy == 0 and idle+6 <= finished, "premature tile completion")
        compute = dict(initial=initial, polls=polls, first=first, terminal=edge, idle=idle)
    require(next(lines, b"") == f"END {end}\n".encode() and next(lines, None) is None,
            "trailing or missing CSR data")
    return dict(pack=pack, tile=compute, requests=reads+writes, reads=reads, writes=writes,
                sha256=sha256(raw).hexdigest())


def inactive(path: Path, end):
    """No tile setup or data, even on illegal input processed by the packer."""
    empty = (0,)*17 + (1,0,0)
    require(list(tile.samples(path, end)) == [(1,(0,*empty)), (4,(16,*empty)), (end,0)],
            "unexpected mover activity on rejected input")
