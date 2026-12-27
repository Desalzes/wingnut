"""Observe the fixed HTIF interval without moving the job endpoint (EXP-072)."""

from hashlib import sha256
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"snax-retire"), str(HERE.parent/"snax-stream")]
import host
import readout
from external import banks, trace
from external.trace import require
from sw import issued, verify_elf

DRAIN = 100
QUIET = 16


def clocks(run, bad, traced):
    rc = 3 if bad else 0
    require(not (bad and traced), "unexpected tracing on the fault control")
    require((run/"status").read_bytes() == f"{rc}\n".encode(), "wrong process status")
    prefix = readout.BOOT + (readout.DASM if traced else b"")
    if bad:
        prefix += b"*** FAILED *** (tohost = 3)\n"
    transcript = (run/"sim.txt").read_bytes()
    require(transcript.startswith(prefix), "wrong boot or tracing mode")
    match = re.fullmatch(rb"WN_EXIT "+str(rc).encode()+rb" TIME ([1-9][0-9]{0,7})\n"
                         rb"WN_DRAIN 200 TIME ([1-9][0-9]{0,7})\n", transcript[len(prefix):])
    require(match, "missing or malformed host poll and drain")
    stop, final = map(int, match.groups())
    require(stop % 200 == 0 and final == stop+2*DRAIN and
            final <= 2*host.SPEC["watchdog_edges"]+2, "host poll or observation interval")
    return stop//2-1, final//2-1


def host_exit(tohost, poll, end):
    require(type(tohost) is int and tohost > 3 and tohost <= poll < tohost+100
            and poll % 100 == 99 and end == poll+DRAIN, "not the first HTIF completion")


def stores(logs):
    """Runtime stores only. Discard timestamps and unused data lanes, retain multiplicity."""
    rows = []
    for key in ("banks", "narrow"):
        with (logs/f"wn_{key}.trace").open("rb") as f:
            for line in f:
                parts = line.split()
                if key == "banks":
                    if parts[0] != b"B" or parts[4] != b"1":
                        continue
                    addr = int(parts[2])*8 + int(parts[3])*256
                    if addr < banks.LIMIT:
                        continue
                    mask, value = int(parts[5], 16), int(parts[6], 16)
                else:
                    if parts[0] != b"REQ" or parts[2:5] != [b"1", b"1", b"1"]:
                        continue
                    addr, mask, value = (int(x, 16) for x in parts[5:8])
                    if addr == host.BASE+64:
                        continue
                enabled = sum(255 << (8*i) for i in range(8) if mask >> i & 1)
                rows.append((key, addr, mask, value & enabled))
    payload = "".join(f"{k} {a:x} {m:x} {v:x}\n" for k,a,m,v in sorted(rows))
    return dict(bank=sum(k == "banks" for k,*_ in rows), narrow=sum(k == "narrow" for k,*_ in rows),
                sha256=sha256(payload.encode()).hexdigest())


def quiet(logs, poll, end):
    """All six streams must be independently parsed by the job verifier too."""
    last = {}
    for name in ("wn", "wn_csr", "wn_dma", "wn_banks", "wn_wide", "wn_narrow"):
        path = logs/(name+".trace")
        latest, footer = 0, False
        with path.open("rb") as source:
            for line in source:
                row = line.split(None, 2)
                require(row and not footer, "blank or trailing monitor data")
                if row[0] in (b"WN1", b"DMA1", b"CONFIG"):
                    continue
                edge = int(row[1])
                if row[0] == b"END":
                    require(edge == end, "different monitor duration")
                    footer = True
                    continue
                require(0 < edge <= end-QUIET, f"activity in final quiet interval on {name}")
                if name in ("wn", "wn_csr", "wn_dma"):
                    require(edge <= poll, f"post-host activity on {name}")
                latest = max(latest, edge)
        require(footer == (name not in ("wn_wide", "wn_narrow")), "unexpected monitor footer")
        last[name] = latest
    return last


def runtime(path, tohost, poll):
    """Cross-check the bank data outside the job against earlier byte enables.

    The regular bank reader enforces ordering and returns on every bank. This
    second pass also accounts for initialized stack bytes and post-exit reads.
    No requester identity is inferred from a bank number.
    """
    saved, initialized, pending, after = {}, {}, {}, []
    reads = stores = 0
    with path.open("rb") as f:
        for line in f:
            fields = line.split()
            kind, edge = fields[0], int(fields[1])
            if kind == b"D":
                bank = int(fields[2])
                if bank in pending:
                    due, addr, value, valid = pending.pop(bank)
                    data = int(fields[3], 16)
                    require(due == edge and not ((value ^ data) & valid),
                            "runtime read response time or bytes")
                    if edge > poll:
                        after.append([edge, bank, addr, data])
                continue
            if kind != b"B":
                continue
            bank, row, write = map(int, fields[2:5])
            addr = 8*(row*32+bank)
            require(bank not in pending, "lost runtime response")
            if addr < banks.LIMIT:
                require(edge < tohost, "job access after exit")
                continue
            lanes, data = (int(field, 16) for field in fields[5:])
            mask = sum(255 << (8*i) for i in range(8) if lanes >> i & 1)
            require(mask, "empty runtime mask")
            if write:
                require(edge < tohost, "runtime write after exit")
                saved[addr] = (saved.get(addr, 0) & ~mask) | (data & mask)
                initialized[addr] = initialized.get(addr, 0) | mask
                stores += 1
            else:
                require(not mask & ~initialized.get(addr, 0), "uninitialized runtime read")
                pending[bank] = edge+1, addr, saved[addr], initialized[addr]
                reads += 1
    require(not pending, "undrained runtime return")
    return dict(reads=reads, stores=stores, post_poll_returns=after)


def background(logs, ext, poll, end, raw):
    """Partition all non-payload requests. Code reads may finish after the poll."""
    exits, entry, starts = [], [], set()
    whole = {k: trace.counts() for k in ("boot", "code", "runtime", "descriptor", "tag", "exit")}
    charged = {k: trace.counts() for k in whole}

    def record(kind, event):
        trace.account(whole[kind], event)
        if ext["start"] < event.edge <= ext["end"]:
            trace.account(charged[kind], event)

    def narrow(e):
        if e.addr & ~7 == 0x80002e00:
            require(e.addr == 0x80002e00 and e.write and e.commit and e.mask == 15
                    and e.wdata & 0xffffffff == 1, "wrong successful exit")
            exits.append(e.edge)
            record("exit", e)
        elif e.addr in (host.BASE, host.BASE+64):
            record("descriptor" if e.addr == host.BASE else "tag", e)
        elif e.addr == 0x1020:
            require(not e.write and e.commit and e.edge < ext["start"] and
                    e.rdata & 0xffffffff == verify_elf.ENTRY, "bootloader entry")
            entry.append(e.edge)
            record("runtime", e)
        else:
            require(0x80002e00 <= e.addr < 0x80002e8c, "unknown narrow request")
            record("runtime", e)

    def wide(e):
        if host.BASE <= e.addr < host.BASE+host.LENGTH:
            return
        require(not e.write, "unexpected wide write")
        if e.addr == 0x1000:
            if e.commit:
                data = e.rdata.to_bytes(64, "little")
                require(e.edge < ext["start"] and data[:24] == struct.pack("<6I", *issued.BOOT)
                        and data[32:36] == struct.pack("<I", verify_elf.ENTRY), "bad boot image")
                starts.add("boot")
            record("boot", e)
            return
        offset = 0x1000+((e.addr-0x80000000) & ~63)
        require(0x80000000 <= e.addr < 0x80002b40 and not e.addr % 32, "code-line address")
        if e.commit:
            require(e.rdata.to_bytes(64, "little") == raw[offset:offset+64], "code-line bytes")
            if e.addr == verify_elf.ENTRY and e.edge < ext["start"]:
                starts.add("code")
        record("code", e)

    require(trace.bus(logs/"wn_narrow.trace", 64, 0, narrow) == ext["narrow"]
            and trace.bus(logs/"wn_wide.trace", 512, ext["gap"], wide) == ext["wide"],
            "changed memory observation")
    require(len(exits) == 1 and exits[0] == ext["narrow"]["last_event"] > ext["end"]
            and ext["wide"]["last_event"] <= end-QUIET and len(entry) == 2
            and starts == {"boot", "code"}, "exit or boot history")
    host_exit(exits[0], poll, end)
    for key in trace.counts():
        require(sum(v[key] for v in whole.values()) + ext["payload"][key] ==
                ext["wide"][key]+ext["narrow"][key], "external inventory")
        require(sum(v[key] for v in charged.values()) + ext["payload"][key] ==
                sum(v[key] for v in ext["window"].values()), "charged inventory")
    return dict(tohost=exits[0], whole=whole, charged=charged)
