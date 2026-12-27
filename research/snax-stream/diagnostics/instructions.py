"""DASM evidence for the unchanged replay of batch-01 gap-16-0-1.

Orders hart instructions and register results against the original monitors.
A DMCPYI ID returned to the issuing hart is not downstream DMA completion.
The supplied ELF can be a relocated build with the same reviewed load image.
Validate the recorded kit and executable inventory separately.
"""

from hashlib import sha256
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diagnostics import visibility
from external.trace import require
from sw import issued, verify_elf
import readout

FILES = ("host.bin", "final.bin", "packed.bin", "expected.bin", "status",
         *("logs/" + name for name in sorted(readout.LOGS)))
# PC offsets outside issued.WATCH, including both barrier continuations.
LANDMARK = re.compile(rb" *[0-9]+ +[0-9]+ +3 0x80000(5c8|60c|610|618) ")


def parity(run, original):
    hashes = {}
    for name in FILES:
        left, right = run / name, original / name
        data = left.read_bytes()
        require(data and data == right.read_bytes() and not left.samefile(right),
                "missing, shared or changed replay file " + name)
        hashes[name] = sha256(data).hexdigest()
    path = (run / "logs/.rtlbinary").read_bytes()
    require(re.fullmatch(rb"/[^\n]+/wingnut-stream\.elf\n", path), "unexpected recorded program")
    return hashes


def landmarks(path, hart, digest):
    # scan() has checked all issue words, PC continuity and absence of exceptions.
    # Inspect the branch operands and both legs of the final wait loop as well.
    h = sha256()
    sites = []
    with path.open("rb") as f:
        for line in f:
            h.update(line)
            match = LANDMARK.match(line)
            if not match:
                continue
            m = issued.LINE.fullmatch(line)
            require(m, "malformed control row")
            if m["stall"] == b"1":
                continue
            pc = int(match[1], 16)
            edge = int(m[2])+3
            if pc == 0x60c:
                busy = edge != 120671
                require(hart == 1 and int(m["opa"], 16) == busy and m["opb"] == b"0" and
                        int(m["pc_d"], 16) == issued.BASE + (0x608 if busy else 0x610),
                        "wrong DMA wait branch")
            if pc == 0x618:
                require(int(m["opa"], 16) == hart and m["opb"] == b"0" and
                        int(m["pc_d"], 16) == issued.BASE + (0x2c0 if hart else 0x61c),
                        "wrong post-barrier branch")
            sites.append((pc, edge))
    require(h.hexdigest() == digest, "DASM changed while checking")
    branches = [(0x60c, t) for t in range(120321, 120672, 5)] if hart else []
    require(sites == [(0x5c8, 120286), *branches, (0x610, 120672 if hart else 120302),
                      (0x618, 120675)], "unexpected wait or barrier sequence")
    return sites[-2][1], sites[-1][1]


def outbound(dm, replies):
    polls = dm[0x608]
    result = [r for r in replies if r[0] >= 120312]
    require(dm[0x600] == [120312] and polls == list(range(120317, 120668, 5)),
            "wrong outbound command or poll sequence")
    # DMCPYI writes x10. DMSTATI busy writes x5, once per loop iteration.
    require(result == [(120315, 10, 4)] + [(t+3, 5, int(t != polls[-1])) for t in polls],
            "unexpected DMA command result or busy response")
    return dict(dmcpyi_issue=dm[0x600][0], dmcpyi_id_return=result[0][0], dmcpyi_id=result[0][2],
                outbound_polls=len(polls), last_poll_issue=polls[-1], last_poll_return=result[-1][0],
                last_poll_value=result[-1][2])


def check(run: Path, original: Path, elf: Path) -> dict:
    observed = visibility.check(original)
    end = observed["exit_edge"]
    readout.termination(run, end, True)
    files = parity(run, original)
    raw = elf.read_bytes()
    app = verify_elf.inspect_image(raw)
    offset, address, size, _ = verify_elf.LOADS[0]
    words = {address+4*i: op for i, (op,) in enumerate(struct.iter_unpack("<I", raw[offset:offset+size]))}
    words.update({0x1000+4*i: op for i, op in enumerate(issued.BOOT)})
    logs = run / "logs"
    markers = [1190, 116692, 120267]
    with (logs / "wn_banks.trace").open("rb") as f:
        markers_and_end = [r for r in f if r.startswith((b"M ", b"END "))]
    require(markers_and_end == [b"M 1190 51\n", b"M 116692 52\n", b"M 120267 53\n",
                                b"END 120999\n"], "wrong bank evidence")
    harts, fences, resumed = [], [], []
    for hart in (0, 1):
        path = logs / f"trace_chip_00_hart_{hart:05d}.dasm"
        events, replies, loads, stats = issued.scan(path, words, hart, end)
        fence, after = landmarks(path, hart, stats["sha256"])
        harts.append(stats)
        fences.append(fence)
        resumed.append(after)
        if hart == 0:
            with (logs / "wn_csr.trace").open("rb") as control:
                cpu = issued.cpu(events, replies, loads, control, 0, markers, end)
        else:
            require(not loads, "unexpected DMA hart descriptor read")
            dm = issued.dma(events, replies)
            report = outbound(dm, replies)

    finish = completion(cpu, dm, harts, observed)
    require(report["last_poll_return"] < fences[1] < finish["barrier"][1] < min(resumed)
            and fences[0] < finish["barrier"][0] < min(resumed)
            and max(resumed) < finish["tag_issue"], "wrong rendezvous order")
    return dict(**report, **finish, poll_fallthrough=120671, fence=fences,
                first_after_barrier=resumed, elf_sha256=app["elf_sha256"],
                load_sha256=app["load_sha256"], parity_sha256=files,
                harts=[dict(issued=h["issued"], sha256=h["sha256"]) for h in harts])


def completion(cpu, dm, harts, observed):
    before = [ops[0x5c4][0] for ops in (cpu, dm)]
    barrier = [ops[0x614][0] for ops in (cpu, dm)]
    wfi = [h["last_issue_or_retire"] for h in harts]  # scan requires a final WFI on each hart.
    tag, tohost = cpu[0x638][0], cpu[0x2afc][0]
    require(before == [120284, 5452] and barrier == [120303, 120673] and
            wfi == [120974, 120958] and tag == 120737 and tohost == 120945,
            "unexpected barrier, tag, exit or park")
    require(tag < observed["tag_edge"] < observed["first_pending_request"]
            < observed["late_commit_edges"][-1] < tohost < observed["tohost_edge"] < min(wfi),
            "issue and external commit ordering")
    return dict(before_dma_barrier=before, barrier=barrier, wfi=wfi, tag_issue=tag,
                tag_commit=observed["tag_edge"], tohost_issue=tohost, tohost_commit=observed["tohost_edge"])
