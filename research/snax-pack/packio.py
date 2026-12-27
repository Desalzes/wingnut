"""Cross-check host data, the two conversion flags and the external traffic."""

from hashlib import sha256
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/n) for n in ("snax-drain", "snax-retire", "snax-stream")]
import host
import shutdown
from external import trace
from external.trace import BASE, SIZE, require
from sw import issued

ENTRY = 0x80000000
EXIT = ENTRY + 0x3000
FLAGS = EXIT + 0x70
BAD = {"first": (0x1000, 3), "last": (0x4fff, 192)}


def image(mode, fault):
    require(type(mode) is int and mode in (0, 1), "unknown converter")
    data = bytearray(host.image(mode))
    if fault is not None:
        require(fault in BAD, "unknown fault")
        offset, mask = BAD[fault]
        require(data[offset] & mask != mask, "already corrupt")
        data[offset] |= mask
    return bytes(data)


def job_flags(events, mode, errors, owners, start, tag):
    """The read mask is not meaningful. Select the half using the actual address."""
    rows, reads, cleared = [], [], []
    for e in events:
        if not start < e.edge < tag and FLAGS <= e.addr < FLAGS+16:
            lane = e.addr & 4
            require(e.edge < start and e.write and e.commit and e.mask == 15 << lane and
                    (e.wdata >> (8*lane)) & 0xffffffff == 0, "unexpected uncharged flag access")
            cleared.append(e.addr)
        if start < e.edge < tag:
            require(FLAGS <= e.addr < FLAGS+16 and not e.addr % 4 and e.commit,
                    "unknown charged runtime request")
            lane = e.addr & 4
            require(not e.write or e.mask == 15 << lane, "wrong flag strobe")
            data = (e.wdata if e.write else e.rdata) >> (8*lane)
            if not e.write:
                reads.append(e.rdata)
            rows.append((e.edge, e.addr-FLAGS, e.write, data & 0xffffffff))
    require(cleared == list(range(FLAGS, FLAGS+16, 4)), "startup flag clear")
    require(len(rows) == 11, "flag access count")
    keys = [r[1:] for r in rows]
    require(keys[:4] == [(0,1,mode), (4,1,0), (0,0,mode), (0,0,mode)], "mode handoff")
    stripes = [(8,1,errors[0]), (12,1,errors[1])]
    require(sorted(keys[4:6]) == stripes, "wrong stripe flags")
    code = errors[0] | errors[1]
    require(keys[6:] == [(8,0,errors[0]), (12,0,errors[1]), (4,1,code), (4,0,code), (4,0,code)],
            "result rendezvous")
    require(reads == [mode]*2 + [errors[0] | (errors[1] << 32)]*2 + [mode | (code << 32)]*2,
            "corrupt companion word")
    edges = [e for e, *_ in rows]
    require(edges[3] < owners["conversion"] and owners["last_return"] < edges[6],
            "flag timing or incomplete conversion")
    if not code:
        require(edges[7] < owners["markers"][1] < owners["markers"][2] < edges[8],
                "status outside compute boundaries")
    write_edges = {str((delta-8)//4): edge for edge,delta,_,_ in rows[4:6]}
    if mode:
        # The DMA hart can publish zero while the packer is still running.
        require(write_edges["0"] > owners["last_return"], "early hardware flag")
    else:
        require(all(write_edges[str(i)] > owners["stripe_last"][i] for i in (0,1)),
                "early stripe flag")
    return dict(shared=edges[0], read_mode=edges[2:4], stripes=write_edges,
                joined=edges[6:8], error=edges[8], published=edges[9:])


def external(run, elf, gap, mode, fault, owners, poll, end):
    """Partition every request. Both modes pay for boot-independent code fetches."""
    before = image(mode, fault)
    logs = run/"logs"
    require((run/"host.bin").read_bytes() == before, "host mismatch")
    start = owners["markers"][0]
    error = 3 if fault else 0
    tag = 0xe0000003 if fault else trace.TAG
    if fault:
        require(gap == 0, "fault gap")
        after = before[:64]+struct.pack("<I",tag)+before[68:]
    else:
        after = trace.expected_image(before)
    require((run/"final.bin").read_bytes() == after, "host output or guard bytes")
    control, runtime, exits, boots, payload, code = [], [], [], [], [], set()
    names = ("boot", "code", "runtime", "descriptor", "tag", "exit", "payload")
    whole = {k:trace.counts() for k in names}
    charged = {k:trace.counts() for k in names}

    def account(kind, e):
        trace.account(whole[kind], e)
        if e.edge > start and (len(control) < 2 or e.edge <= control[1]):
            trace.account(charged[kind], e)

    def narrow(e):
        require(e.commit, "narrow stall")
        if e.addr == BASE and not e.write:
            require(not control and e.rdata == int.from_bytes(before[:8],"little"), "descriptor")
            control.append(e.edge)
            account("descriptor", e)
        elif e.addr == BASE+64:
            require(len(control) == 1 and e.write and e.mask == 15 and e.wdata & 0xffffffff == tag,
                    "bad or repeated completion")
            control.append(e.edge)
            account("tag", e)
        elif e.addr & ~7 == EXIT:
            require(e.addr == EXIT and e.write and e.mask == 15 and e.wdata & 0xffffffff == 2*error+1,
                    "wrong HTIF write")
            exits.append(e.edge)
            account("exit", e)
        elif e.addr == 0x1020:
            require(not e.write and e.rdata & 0xffffffff == ENTRY and e.edge < start, "startup")
            boots.append(e.edge)
            account("runtime", e)
        else:
            require(EXIT+0x40 <= e.addr < EXIT+0x98, "unknown runtime address")
            runtime.append(e)
            account("runtime", e)

    narrow_stats = trace.bus(logs/"wn_narrow.trace", 64, 0, narrow)
    require(len(boots) == len(control) == 2 and len(exits) == 1 and
            start < control[0] < control[1] < exits[0] == narrow_stats["last_event"], "exit order")
    shutdown.host_exit(exits[0], poll, end)
    descriptor, finish = control
    flags = job_flags(runtime, mode, owners["stripe_errors"], owners, start, finish)
    require(descriptor < flags["shared"], "mode before descriptor")
    raw = elf.read_bytes()

    def wide(e):
        if BASE <= e.addr < BASE + SIZE:
            k = len(payload)
            offset = 0x1000+64*k if k < 260 else 0x6000+64*(k-260)
            require(descriptor < e.edge < finish and e.addr == BASE+offset and
                    e.write == (k >= 260) and (not e.write or e.mask == (1 << 64)-1), "payload order")
            if e.commit:
                data = e.wdata if e.write else e.rdata
                require(data.to_bytes(64,"little") == after[offset:offset+64], "payload bytes")
                payload.append(e.edge)
            account("payload", e)
            return
        require(not e.write, "unexpected wide write")
        if e.addr == 0x1000:
            if e.commit:
                data = e.rdata.to_bytes(64,"little")
                require(e.edge < start and data[:24] == struct.pack("<6I", *issued.BOOT)
                        and data[32:36] == struct.pack("<I", ENTRY), "boot image")
                code.add("boot")
            account("boot", e)
            return
        require(ENTRY <= e.addr < ENTRY+0x2d40 and not e.addr % 32, "code address")
        if e.commit:
            off = 0x1000+((e.addr-ENTRY) & ~63)
            require(e.rdata.to_bytes(64,"little") == raw[off:off+64], "instruction bytes")
            if e.addr == ENTRY and e.edge < start:
                code.add("entry")
        account("code", e)

    wide_stats = trace.bus(logs/"wn_wide.trace", 512, gap, wide)
    require(code == {"boot","entry"} and wide_stats["reset_edges"] == narrow_stats["reset_edges"]
            == [1,2,3] and wide_stats["last_event"] <= end-16, "boot, reset or late traffic")
    require(len(payload) == (260 if fault else 292) and charged["payload"] == whole["payload"],
            "payload count")
    for k in trace.counts():
        require(sum(v[k] for v in whole.values()) == wide_stats[k]+narrow_stats[k], "inventory")
    timing = dict(mode=mode, gap=gap, start=start, descriptor=descriptor, end=finish,
                  first_input=payload[0], last_input=payload[259], narrow=narrow_stats,
                  wide=wide_stats, payload=whole["payload"])
    if not fault:
        timing.update(first_output=payload[260], last_output=payload[-1], elapsed=finish-start)
        checked = trace.check(run, gap, before, start)
        require(all(checked[k] == v for k,v in timing.items()), "external reader disagreement")
        for k in trace.counts():
            require(sum(v[k] for v in charged.values()) ==
                    sum(v[k] for v in checked["window"].values()), "charged inventory")
    detail = dict(tohost=exits[0], flags=flags, whole=whole, charged=charged,
                  final_sha256=sha256(after).hexdigest())
    return timing, detail, payload
