"""Offline EXP-073 physical ownership and full conversion-data checks."""

from hashlib import sha256
import json
from pathlib import Path

from .evidence import LIMIT, banks, require, transactions

HERE = Path(__file__).resolve().parent
PACKED, Y = 0x4100, 0x8300
PROTOCOL = "0af5102da12805cdab514c9cc647b48a0f541070cd2b7f30b6b0c0f64bf745fd"
PROBE = "9ea7bc9ec86c7ca6f0558a19582e22e7cd91873809f79579f9a45a07d41077ff"


def mask(byte):
    # Illegal pair 11 sets both signs. Still check both bits of the actual store.
    return sum(((byte >> bit) & 1) << (bit//2 + 4*(bit % 2)) for bit in range(8))


def images(run, mode, fault):
    raw = (HERE.parent / "protocol.json").read_bytes()
    require(sha256(raw).hexdigest() == PROTOCOL and
            sha256((HERE / "ports.svh").read_bytes()).hexdigest() == PROBE, "changed protocol or tap")
    layout = json.loads(raw)["layout"]
    host = (run / "host.bin").read_bytes()
    require(len(host) == 0x6800 and host[:4] == mode.to_bytes(4, "little"), "descriptor")
    w, x = host[0x1000:0x5000], host[0x5000:0x5100]
    canonical = bytearray(w)
    if fault:
        offset, bits = (0, 3) if fault == "first" else (0x3fff, 192)
        require(w[offset] & bits == bits, "missing illegal pair")
        for symbol in range(3):
            canonical[offset] = (w[offset] & ~bits) | (symbol * (bits//3))
            if sha256(canonical).hexdigest() == layout["weights"]["sha256"]:
                break
    require(sha256(canonical).hexdigest() == layout["weights"]["sha256"]
            and sha256(x).hexdigest() == layout["x"]["sha256"], "wrong inputs")
    packed = b"".join(x[4*g:4*g+4] + bytes(4) + bytes(map(mask, w[g::64])) for g in range(64))
    overlaps = [(r*64+g, b & (b >> 4)) for g in range(64)
                for r, b in enumerate(packed[264*g+8:264*(g+1)]) if b & (b >> 4)]
    require(overlaps == {None: [], "first": [(0, 1)], "last": [(16383, 8)]}[fault],
            "unexpected overlapping masks")
    y = b""
    if not fault:
        y = (run / "expected.bin").read_bytes()
        require(sha256(y).hexdigest() == layout["y"]["sha256"] and
                sha256(packed).hexdigest() == layout["packed"]["sha256"]
                and packed == (run / "packed.bin").read_bytes(), "unexpected legal reference")
    return w+x, packed, y


def hardware_order():
    for r in range(0, 256, 8):
        for g in range(0, 64, 8):
            for i in range(8):
                yield 0, 64*(r+i)+g
            for j in range(8):
                yield 1, PACKED+8+264*(g+j)+r
    for k in range(32):
        yield 0, 0x4000+8*k
        yield 1, PACKED+528*k
        yield 1, PACKED+528*k+264


def owner_sequence(status, transfers, mode, fault):
    require(status.get(4) == (0, 0, 0), "initial owner state")
    if not mode:
        require(len(status) == 1, "packer activity in software mode")
        return None, 0
    require([(q.write, q.addr) for q in transfers] == list(hardware_order()), "packer order")
    start = transfers[0].first-1
    require(start > 4 and status.get(start) == (0, 1, 0), "missing packer launch")
    due = start+1
    for q in transfers:
        require(q.first == due and q.port == 2+q.write and q.be == 255, "packer issue or overlap")
        due = q.edge+2  # One empty request slot for the mandatory response.
    terminal = 7 if fault else 3
    require(len(status) == 3 + due-start-1 and status.get(due) == (terminal, 0, 0)
            and all(status.get(t) == (1, 0, 1) for t in range(start+1, due)),
            "owner coverage or terminal status")
    return start, terminal


def conversion(transfers, mode, source, packed):
    consumed, stores, payload = [0]*PACKED, bytearray(len(packed)), bytearray(len(packed))
    counts = dict(w_reads=0, x_reads=0, headers=0, masks=0, per_hart=[0, 0], stalls=0)
    for q in transfers:
        a = q.addr
        require((q.port in (2, 3) if mode else q.port in (0, 1)), "wrong converter")
        require((PACKED <= a < Y) if q.write else a < PACKED, "converter address or direction")
        group, slot = divmod(a-PACKED, 264)
        if not q.write:
            group = a % 64 if a < 0x4000 else (a-0x4000)//4
        if not mode:
            require(q.port == (group//16)%2, "wrong hart stripe")
            counts["per_hart"][q.port] += 1
        size = 8 if mode else (1 if q.write and slot >= 8 else 4)
        require(a % size == 0 and q.be == ((1 << size)-1) << (a%8), "wrong conversion lanes")
        counts["stalls"] += q.edge-q.first
        if not q.write:
            counts["w_reads" if a < 0x4000 else "x_reads"] += 1
            require(q.reply.to_bytes(8, "little") == source[a & ~7:(a & ~7)+8], "wrong source data")
            for j in range(a, a+size):
                require(not consumed[j], "duplicate input byte")
                consumed[j] = q.edge+1
            continue
        counts["headers" if slot < 8 else "masks"] += 1
        word = q.data.to_bytes(8, "little")
        for i in range(size):
            pos = a+i-PACKED
            require(not stores[pos], "duplicate packed byte")
            if slot+i < 4 or slot+i >= 8:
                origin = (0x4000+4*group+slot+i if slot+i < 4 else (slot+i-8)*64+group)
                require(0 < consumed[origin] <= q.first, "packed before source return")
            payload[pos] = word[(a+i)%8]
            stores[pos] = 1
    expected = (2048, 32, 64, 2048) if mode else (4096, 64, 128, 16384)
    require(tuple(counts[k] for k in ("w_reads", "x_reads", "headers", "masks")) == expected
            and all(consumed) and all(stores) and payload == packed, "incomplete or wrong conversion")
    return dict(counts, reads=sum(expected[:2]), writes=sum(expected[2:]), returns=len(transfers))


def check(run: Path, mode: int, fault: str | None = None) -> dict:
    """Return observed physical boundaries and expected DRAM error words.

    The caller must separately compare those words, CSR and DMA retirement
    against their own traces. The fault names are None, "first" and "last".
    """
    require(type(mode) is int and mode in (0, 1) and fault in (None, "first", "last"), "arm")
    source, packed, y = images(run, mode, fault)
    jobs, status, last, activity = transactions(run / "logs/wn_owners.trace")
    marks = banks(run / "logs/wn_banks.trace", jobs, last)
    require([m for _, m in marks] == ([0x51] if fault else [0x51, 0x52, 0x53]), "marker sequence")
    markers = [t for t, _ in marks]
    boundary = last if fault else markers[1]
    dma_in, dma_out, pack, tile = [], [], [], []
    for q in jobs:
        if q.port == 5:
            (dma_in if q.write else dma_out).append(q)
        elif q.edge < boundary:
            pack.append(q)
        else:
            tile.append(q)
    require(len(dma_in) == 260 and len(dma_out) == (0 if fault else 32)
            and len(tile) == (0 if fault else 2112+256) and pack, "wrong job traffic")
    start, terminal = owner_sequence(status, pack, mode, fault)
    counts = conversion(pack, mode, source, packed)
    first = min(q.first for q in pack)
    final = pack[-1].edge+1
    require(markers[0] < dma_in[0].first and dma_in[-1].edge+1 < (start or first)
            and final < boundary, "conversion boundary")
    for i, q in enumerate(dma_in):
        require(q.addr == 64*i and q.be == 2**64-1 and
                q.data.to_bytes(64, "little") == source[64*i:64*i+64], "wrong inbound DMA")
    for i, q in enumerate(dma_out):
        require(markers[2] < q.first and q.addr == Y+64*i and
                q.reply.to_bytes(64, "little") == y[64*i:64*i+64], "wrong outbound DMA")
    indices = [0, 0]
    for q in tile:
        i = 8*indices[q.write]
        indices[q.write] += 1
        require(markers[1] < q.first and q.edge+1 < markers[2] and q.port == 2+q.write
                and q.be == 255 and q.addr == (Y if q.write else PACKED)+i
                and (q.data if q.write else q.reply).to_bytes(8, "little") ==
                (y if q.write else packed)[i:i+8], "wrong mover access")
    stripe = {None: None, "first": 0, "last": 1}[fault]
    errors = [0, 0]
    if fault:
        errors[0 if mode else stripe] = 3
    # The other core may still be writing its disjoint stripe. Bound each
    # publication by the grants of that core, independently of the join.
    stripe_last = [] if mode else [
        max(q.edge for q in pack if q.port == i and q.write) for i in (0, 1)]
    return dict(start=start, first_offer=first, conversion=pack[0].edge,
                last_grant=pack[-1].edge, last_return=final,
                stripe_last=stripe_last,
                last_edge=last, last_activity=activity, markers=markers, pack_status=terminal,
                stripe_errors=errors, fault_stripe=stripe, counts=counts, packed_sha256=sha256(packed).hexdigest(),
                first_tile=tile[0].edge if tile else None, last_tile=tile[-1].edge if tile else None)
