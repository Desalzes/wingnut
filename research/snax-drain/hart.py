"""EXP-072 traced controls. Separate the first host poll from the final sample.

The binary and issue paths are unchanged from EXP-071. The drain must now
include both complete epilogues. The enclosing reader verifies the other
traffic, outstanding responses, quiet interval and unchanged host snapshot.
"""

from pathlib import Path
import re
import sys

RESEARCH = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RESEARCH / "snax-retire"), str(RESEARCH / "snax-stream")]
import instructions as issued
import readout
from external.trace import bus, require


def termination(run, poll, end):
    require(type(poll) is int and type(end) is int and 3 < poll and poll % 100 == 99
            and end == poll + 100 <= 5_000_000, "wrong poll or drain interval")
    transcript = (readout.BOOT + readout.DASM +
                  f"WN_EXIT 0 TIME {2+2*poll}\nWN_DRAIN 200 TIME {2+2*end}\n".encode())
    require((run / "status").read_bytes() == b"0\n" and
            (run / "sim.txt").read_bytes() == transcript, "wrong exit or drain transcript")


def witnesses(logs, mode, poll, end):
    # The prior reader used one edge for both the first poll and all footers.
    with (logs / "wn_wide.trace").open("rb") as f:
        require(f.readline() in (b"CONFIG 512 0\n", b"CONFIG 512 16\n"), "wrong traced gap")
    markers = []
    with (logs / "wn_banks.trace").open("rb") as f:
        require([f.readline() for _ in range(3)] == [b"RESET 1\n", b"RESET 2\n", b"RESET 3\n"],
                "wrong bank reset")
        for line in f:
            if line.startswith(b"M"):
                m = re.fullmatch(rb"M ([1-9][0-9]{0,6}) 5([123])\n", line)
                require(m and int(m[2]) == len(markers)+1 and
                        (markers[-1] if markers else 3) < int(m[1]) < poll, "bad marker")
                markers.append(int(m[1]))
            elif line.startswith(b"END"):
                require(line == f"END {end}\n".encode() and len(markers) == 3
                        and not f.read(1), "incomplete bank log")
                break
        else:
            raise ValueError("missing bank end")

    watched = []

    def observe(e):
        if e.addr & ~7 in (0x81000000, 0x81000040, 0x80002e00):
            require(e.commit and (not e.write or e.mask == 15), "incomplete host access")
            watched.append((e.edge, e.addr, e.write, e.wdata & 0xffffffff if e.write else e.rdata))

    stats = bus(logs / "wn_narrow.trace", 64, 0, observe)
    require(stats["reset_edges"] == [1, 2, 3] and stats["last_event"] <= end, "narrow clock")
    require([row[1:] for row in watched] == [(0x81000000, 0, 0xa5a5a5a500000000 | mode),
                                           (0x81000040, 1, 0x51a70001),
                                           (0x80002e00, 1, 1)], "descriptor, tag or tohost")
    descriptor, tag, tohost = [row[0] for row in watched]
    require(markers[0] < descriptor < markers[1] and markers[2] < tag < tohost
            and tohost <= poll < tohost+100, "wrong host order or first poll")
    return markers, descriptor, tag, tohost


def finished(hart, index, end):
    stats = issued.epilogue(hart, index)
    require(stats["tail_length"] == 7 and stats["wfi"] == stats["last_event"] <= end,
            "missing terminal WFI")
    return stats


def check(run: Path, elf: Path, mode: int, poll: int, end: int) -> dict:
    require(type(mode) is int and mode in (0, 1), "wrong mode")
    termination(run, poll, end)
    logs = run / "logs"
    markers, descriptor, tag, tohost = witnesses(logs, mode, poll, end)
    app, words = issued.program(elf)
    events, last = issued.dma.read_dma(logs / "wn_dma.trace")
    require(last == end, "wrong DMA end")
    issued.dma.commands(events)
    paths = sorted(logs.glob("*.dasm"))
    require([p.name for p in paths] == sorted(readout.HARTS), "missing or extra hart trace")
    cpu, dm = [issued.scan(p, words, i, end) for i, p in enumerate(paths)]
    harts = [finished(cpu, 0, end), finished(dm, 1, end)]
    issued.barriers(cpu, dm)
    polls, at = issued.cpu_control(cpu, logs / "wn_csr.trace", mode, markers, end)
    copies, waits = issued.dma_control(dm, events)
    require(at[0x384] < descriptor < cpu.loads[0][0] and dm.barriers[5][2] <= copies[0]
            and waits[0]["branch"] < dm.barriers[6][1] < markers[1] < markers[2]
            and markers[2] < copies[2] and waits[1]["branch"] < dm.barriers[8][1]
            < at[0x640] < tag < at[0x2b04] < tohost, "wrong cross-hart order")
    return dict(elf_sha256=app["elf_sha256"], load_sha256=issued.LOAD, mode=mode, markers=markers,
                polls=polls, csr_reads=len(cpu.replies), tag_issue=at[0x640], tohost_issue=at[0x2b04],
                dma_issues=copies, waits=waits, wait_polls=[w["polls"] for w in waits], harts=harts)
