"""EXP-071. Reconcile bank, DMA, program, mover and memory events by edge."""

from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "snax-stream")]
import fault_dma
import firmware
import instructions
import retirement
import host
import readout
from external import banks, trace
from external.trace import require
from rtl import trace as accelerator
from sw import csr, fault

LOGS = readout.LOGS | {"wn_dma.trace"}


def termination(run, edge, traced):
    require((run / "status").read_bytes() == b"0\n", "abnormal termination")
    ticks = 2 + 2*edge
    require(ticks % 200 == 0 and 0 < edge <= host.SPEC["watchdog_edges"], "host poll edge")
    expected = readout.BOOT + (readout.DASM if traced else b"") + f"WN_EXIT 0 TIME {ticks}\n".encode()
    require((run / "sim.txt").read_bytes() == expected, "unexpected diagnostics or time")
    require({p.name for p in (run / "logs").iterdir()} == LOGS | (readout.HARTS if traced else set()),
            "missing or extra logs")


def rejected(run):
    """The invalid job must never launch the tile or initiate an output DMA."""
    return fault_dma.check(run, fault.check(run, host.image(0)))


def join(issue, markers, control, ack, ext, traffic):
    require(issue["markers"] == markers and issue["polls"] == control["polls"]
            and markers[-1] < issue["tag_issue"] < ext["end"] < issue["tohost_issue"] <
            traffic["tohost"], "instruction and commit disagreement")
    require([edge+1 for edge in issue["dma_issues"]] == [t["enqueue"] for t in ack["transfers"]],
            "DMA issue time disagreement")
    for wait, phase, before in zip(issue["waits"], ("inbound", "outbound"),
                                   (ack["conversion"], issue["tag_issue"]), strict=True):
        poll = ack[phase]
        require((wait["polls"], wait["request"], wait["reply"], wait["completed"]) ==
                (poll["polls"], poll["last_request"], poll["last_reply"], poll["target"])
                and wait["reply"] < wait["hart_result"] < wait["branch"] < before,
                "completion and branch disagreement")


def check(run, elf, mode, gap, traced):
    raw = elf.read_bytes()
    app = firmware.verify(elf)
    require(app["load_sha256"] == instructions.LOAD and app["symbols"]["tohost"][0] == 0x80002e00
            and app["symbols"]["job_error"][0] == 0x80002e70, "unreviewed runtime")
    logs = run / "logs"
    path = logs / "wn_banks.trace"
    with path.open("rb") as rows:
        start = next((re.fullmatch(rb"M ([1-9][0-9]{0,6}) 51\n", line)
                      for line in rows if line.startswith(b"M ")), None)
    require(start, "missing first observable")
    image = host.image(mode)
    packed, y = run / "packed.bin", run / "expected.bin"
    acc = accelerator.verify(logs / "wn.trace", packed, y, mode)
    termination(run, acc["last_edge"], traced)
    ext = trace.check(run, gap, image, int(start[1]))
    bank = banks.check(path, image, packed.read_bytes(), y.read_bytes(), acc, ext)
    markers = [edge for edge, _ in bank["markers"]]
    control = csr.check(logs / "wn_csr.trace", mode, acc, markers)
    ack = retirement.check(run, mode, bank, ext)
    # The recompiled application retains the entry, runtime and tohost addresses.
    # The final 32-byte instruction line still lands in the same aligned 64-byte block.
    traffic = readout.other_traffic(logs, ext, acc["last_edge"], raw)
    timing = readout.timing(logs / "wn.trace", acc)
    begin, configured, drained = markers
    points = [begin, ack["conversion"], configured, acc["start"], acc["done"], drained, ext["end"]]
    names = ("ingress", "conversion", "configuration", "mover", "poll_tail", "egress")
    phases = dict(zip(names, (b-a for a, b in zip(points, points[1:])), strict=True))
    require(min(phases.values()) > 0 and sum(phases.values()) == ext["elapsed"], "bad cycle partition")
    activity = {k: v for k, v in acc.items() if k not in ("reads", "writes")}
    result = dict(mode=mode, gap=gap, elapsed=ext["elapsed"], phases=phases, accelerator=activity,
                  reads=timing, csr=control, banks=bank, external=ext, traffic=traffic,
                  retirement=ack, load_sha256=app["load_sha256"])
    if traced:
        result["issue"] = instructions.check(run, elf, mode)
        join(result["issue"], markers, control, ack, ext, traffic)
    return result
