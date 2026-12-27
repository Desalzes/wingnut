"""Reconcile the five independent EXP-070 monitors with the binary and process."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import host
from external import banks, trace
from external.trace import require
from rtl import trace as accelerator
from sw import csr, issued, verify_elf

BOOT = (b"[fesvr] Wrote 36 bytes of bootrom to 0x1000\n"
        b"[fesvr] Wrote entry point 0x80000000 to bootloader slot 0x1020\n"
        b"[fesvr] Wrote 72 bytes of bootdata to 0x1024\n")
DASM = b"".join(f"[Tracer] Logging Hart {i:10d} to logs/trace_chip_00_hart_{i:05d}.dasm\n".encode()
                for i in range(2))
LOGS = {".rtlbinary", "wn.trace", "wn_banks.trace", "wn_csr.trace", "wn_narrow.trace", "wn_wide.trace"}
HARTS = {f"trace_chip_00_hart_{i:05d}.dasm" for i in range(2)}


def termination(run, edge, traced):
    require((run / "status").read_bytes() == b"0\n", "abnormal simulator termination")
    # The initial eval is followed by two ticks, then two ticks per rising
    # edge. The host polls every 200 ticks on a falling edge.
    ticks = 2 + 2*edge
    require(ticks % 200 == 0, "not a host poll edge")
    expected = BOOT + (DASM if traced else b"") + f"WN_EXIT 0 TIME {ticks}\n".encode()
    require((run / "sim.txt").read_bytes() == expected, "unexpected simulator diagnostics or time")
    require({f.name for f in (run / "logs").iterdir()} == LOGS | (HARTS if traced else set()),
            "missing or extra logs")


def other_traffic(logs, ext, edge, raw):
    """Classify non-payload beats by port and address, never by presumed requester."""
    exits, entry_reads, starts = [], [], set()
    categories = {key: trace.counts() for key in ("boot", "code", "runtime", "descriptor", "tag", "exit")}
    window = {key: trace.counts() for key in categories}

    def record(kind, event):
        trace.account(categories[kind], event)
        if ext["start"] < event.edge <= ext["end"]:
            trace.account(window[kind], event)

    def narrow(e):
        if e.addr & ~7 == verify_elf.SYMBOLS["tohost"][0]:
            require(e.addr == 0x80002e00 and e.write and e.commit and e.mask == 15 and
                    e.wdata & 0xffffffff == 1, "wrong tohost write")
            exits.append(e.edge)
            record("exit", e)
        elif e.addr == host.BASE:
            record("descriptor", e)
        elif e.addr == host.BASE + 64:
            record("tag", e)
        elif e.addr == 0x1020:
            require(not e.write and e.commit and e.edge < ext["start"] and
                    e.rdata & 0xffffffff == verify_elf.ENTRY, "wrong bootloader entry load")
            entry_reads.append(e.edge)
            record("runtime", e)
        else:
            require(0x80002e00 <= e.addr < 0x80002e8c, "unexpected external narrow address")
            record("runtime", e)

    def wide(e):
        if host.BASE <= e.addr < host.BASE + host.LENGTH:
            return
        require(not e.write, "unexpected non-payload wide write")
        if e.addr == 0x1000:
            if e.commit:
                data = e.rdata.to_bytes(64, "little")
                require(e.edge < ext["start"] and data[:24] == struct.pack("<6I", *issued.BOOT)
                        and data[32:36] == struct.pack("<I", verify_elf.ENTRY),
                        "wrong entry instructions")
                starts.add("boot")
            record("boot", e)
            return
        # 32-byte instruction lines returned on a 64-byte port. The last
        # aligned block spans the end of text and the start of read-only data.
        require(0x80000000 <= e.addr < 0x80002b40 and e.addr % 32 == 0,
                "unexpected code-line address")
        start = 0x1000 + ((e.addr-0x80000000) & ~63)
        if e.commit:
            require(e.rdata.to_bytes(64, "little") == raw[start:start+64], "wrong ELF line")
            if e.addr == verify_elf.ENTRY and e.edge < ext["start"]:
                starts.add("code")
        record("code", e)

    require(trace.bus(logs / "wn_narrow.trace", 64, 0, narrow) == ext["narrow"] and
            trace.bus(logs / "wn_wide.trace", 512, ext["gap"], wide) == ext["wide"],
            "inconsistent repeated bus reads")
    require(len(exits) == 1 and ext["end"] < exits[0] <= edge < exits[0]+100 and
            exits[0] == ext["narrow"]["last_event"], "missing, repeated or mistimed termination")
    require(ext["wide"]["last_event"] <= edge and len(entry_reads) == 2 and
            starts == {"boot", "code"}, "incomplete boot or wide traffic outside run")
    for key in trace.counts():
        require(sum(v[key] for v in categories.values()) + ext["payload"][key] ==
                ext["wide"][key] + ext["narrow"][key], "external inventory")
        require(sum(v[key] for v in window.values()) + ext["payload"][key] ==
                sum(v[key] for v in ext["window"].values()), "charged external inventory")
    return dict(tohost=exits[0], whole=categories, charged=window)


def timing(path, acc):
    """Check first activity and measure response consumption separately from memory latency."""
    busy = first = held = 0
    takes = []
    for edge, row in accelerator.samples(path, host.SPEC["watchdog_edges"]):
        if isinstance(row, int):
            break
        control, _, req = row[:3]
        if control & 1 and not busy:
            busy = edge
        if req & 16 and not first:
            first = edge
        held += int(bool(req & 4) and not req & 2)
        if row[-3] & 12 == 12:
            takes.append(edge)
    require((busy, first) == (acc["start"]+1, acc["start"]+2), "unexpected mover startup")
    require(acc["setup_edges"] == 64 * 16 and len(takes) == len(acc["reads"]) == 2112 and
            len(acc["writes"]) == 256, "incomplete accelerator work")
    ages = Counter(t - entry[0] for t, entry in zip(takes, acc["reads"], strict=True))
    require(min(ages) >= 1, "consumed before response")
    require(acc["max_owed"] == (8 if acc["mode"] else 1), "read policy not exercised")
    # Each group contains a header, then 32 weights. When the fabric grants
    # every exposed request, both arms must sustain one weight per edge.
    bursts = sum(takes[i+32] - takes[i+1] == 31 for i in range(0, len(takes), 33))
    if not held:
        require(bursts == 64, "bubble in uncontended weight burst")
    return dict(busy=busy, first_raw=first, held=held, full_bursts=bursts,
                grant_to_take=[[k, ages[k]] for k in sorted(ages)])


def check(run: Path, elf: Path, mode: int, gap: int, traced: bool = False):
    raw = elf.read_bytes()
    app = verify_elf.inspect_image(raw)
    logs = run / "logs"
    require((logs / ".rtlbinary").read_bytes() == f"{elf.resolve()}\n".encode(), "wrong ELF path")
    path = logs / "wn_banks.trace"
    with path.open("rb") as rows:
        start = next((re.fullmatch(rb"M ([1-9][0-9]{0,6}) 51\n", row)
                      for row in rows if row.startswith(b"M ")), None)
    require(start, "missing first observable")
    image = host.image(mode)
    packed, y = run / "packed.bin", run / "expected.bin"
    acc = accelerator.verify(logs / "wn.trace", packed, y, mode)
    termination(run, acc["last_edge"], traced)
    ext = trace.check(run, gap, image, int(start[1]))
    bank = banks.check(path, image, packed.read_bytes(), y.read_bytes(), acc, ext)
    require(bank["reset_edges"] == [1, 2, 3], "wrong reset coverage")
    markers = [edge for edge, _ in bank["markers"]]
    control = csr.check(logs / "wn_csr.trace", mode, acc, markers)
    background = other_traffic(logs, ext, acc["last_edge"], raw)
    reads = timing(logs / "wn.trace", acc)
    begin, configured, drained = markers
    points = [begin, bank["phases"]["pack_read"]["first"], configured,
              acc["start"], acc["done"], drained, ext["end"]]
    names = ("ingress", "conversion", "configuration", "mover", "poll_tail", "egress")
    phases = dict(zip(names, (b-a for a, b in zip(points, points[1:])), strict=True))
    require(min(phases.values()) > 0 and sum(phases.values()) == ext["elapsed"], "bad cycle partition")
    activity = {k: v for k, v in acc.items() if k not in ("reads", "writes")}
    report = dict(mode=mode, gap=gap, elapsed=ext["elapsed"], phases=phases, accelerator=activity,
                  reads=reads, csr=control, banks=bank, external=ext, traffic=background,
                  load_sha256=app["load_sha256"])
    if traced:
        require(gap == 0, "issue tracing is a separate bypass control")
        issue = issued.check(run, elf, mode)
        require(issue["markers"] == markers and issue["polls"] == control["polls"] and
                drained < issue["tag_issue"] < ext["end"] < issue["tohost_issue"] <
                background["tohost"], "instruction and commit disagreement")
        report["issue"] = issue
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("elf", type=Path)
    parser.add_argument("mode", type=int, choices=(0, 1))
    parser.add_argument("gap", type=int, choices=(0, 1, 4, 16))
    parser.add_argument("--traced", action="store_true")
    print(json.dumps(check(**vars(parser.parse_args())), indent=2, sort_keys=True))
