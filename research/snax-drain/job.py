"""Check one EXP-072 capture over the job and the entire terminal interval."""

from hashlib import sha256
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"snax-retire"), str(HERE.parent/"snax-stream")]
import hart
import shutdown
import fault_dma
import firmware
import host
import observe
import readout
import retirement
from external import banks, trace
from external.trace import require
from rtl import trace as accelerator
from sw import csr, fault


def invalid_dma(logs, image, end, error, inputs, descriptor):
    """Same fault checks as EXP-071, now with separate poll and bank clocks."""
    e = fault_dma.read(logs/"wn_dma.trace", error, end)
    marks, reset, lanes = [], [], []
    conversion = error
    for t, addr, write, be, _ in banks.events(logs/"wn_banks.trace", image[0x1000:0x5100],
                                             marks, reset, end):
        if addr >= banks.LIMIT:
            continue
        if addr < banks.PACKED and write:
            require(be == 255, "partial input grant")
            lanes.append((t, addr))
        else:
            require(addr < banks.Y, "DMA on rejected output")
            conversion = min(conversion, t)
    require(len(lanes) == 260*8 and conversion < error and reset == [1, 2, 3], "bank inventory")
    fault_dma.commands(e, descriptor, conversion)
    require(len(e["A"]) == len(e["B"]) == 5 and len(e["W"]) == 260, "wrong burst count")
    for i, (aw, response) in enumerate(zip(e["A"], e["B"], strict=True)):
        count = 64 if i < 4 else 4
        issued = e["N"][int(i == 4)][0]
        b, ident, code = response
        require(aw[1:] == (0x10000000+4096*i, 0, count-1, 6, 1)
                and issued <= aw[0] < b and ident == code == 0, "wrong burst address or reply")
        for j in range(count):
            k = i*64+j
            w, last, mask = e["W"][k]
            stored = lanes[8*k][0]
            require(issued <= inputs[k] < w < b and max(aw[0], w) <= stored <= b
                    and last == int(j == count-1) and mask == (1 << 64)-1 and
                    lanes[8*k:8*k+8] == [(stored, k*64+n) for n in range(0, 64, 8)],
                    "inconsistent rejected-job delivery")
    require(e["T"] == [(t, 1, 0) for t, _, _ in e["B"][-2:]], "missing DMA retirement")
    return dict(last_b=e["B"][-1][0], last_reply=e["R"][-1][0], polls=len(e["Q"])-6,
                conversion=conversion, retirements=[item[0] for item in e["T"]])


def rejected(run, poll, end):
    image = fault.inputs(host.image(0))
    final = bytearray(image)
    final[64:68] = fault.FAILURE.to_bytes(4, "little")
    require((run/"host.bin").read_bytes() == image and (run/"final.bin").read_bytes() == final,
            "changed illegal input or output")
    logs = run/"logs"
    fault.idle(logs, end)
    # In the gap-zero fault control all external transfers precede the poll.
    descriptor, inputs, error, tag, status = fault.transfers(logs, image, poll)
    shutdown.host_exit(status, poll, end)
    fault.delivery(logs, image, end, descriptor, inputs, error)
    dma = invalid_dma(logs, image, end, error, inputs, descriptor)
    return dict(status=3, tag=fault.FAILURE, tohost=7, input_beats=len(inputs), output_beats=0,
                csr_requests=0, host_sha256=sha256(image).hexdigest(), final_sha256=sha256(final).hexdigest(),
                tohost_edge=status, error_edge=error, tag_edge=tag, **dma)


def legal(run, elf, mode, gap, traced, poll, end):
    app = firmware.verify(elf)
    require(app["load_sha256"] == hart.issued.LOAD and app["tohost"] == 0x80002e00
            and app["symbols"]["job_error"][0] == 0x80002e70, "wrong program")
    logs = run/"logs"
    path = logs/"wn_banks.trace"
    with path.open("rb") as src:
        first = next((re.fullmatch(rb"M ([1-9][0-9]{0,6}) 51\n", row)
                      for row in src if row.startswith(b"M ")), None)
    require(first, "missing observable start")
    image, packed, y = host.image(mode), run/"packed.bin", run/"expected.bin"
    acc = accelerator.verify(logs/"wn.trace", packed, y, mode)
    require(acc["last_edge"] == end, "different accelerator clock")
    ext = trace.check(run, gap, image, int(first[1]))
    bank = banks.check(path, image, packed.read_bytes(), y.read_bytes(), acc, ext)
    marks = [t for t, _ in bank["markers"]]
    control = csr.check(logs/"wn_csr.trace", mode, acc, marks)
    ack = retirement.check(run, mode, bank, ext)
    traffic = shutdown.background(logs, ext, poll, end, elf.read_bytes())
    timing = readout.timing(logs/"wn.trace", acc)
    begin, configured, drained = marks
    points = (begin, ack["conversion"], configured, acc["start"], acc["done"], drained, ext["end"])
    names = ("ingress", "conversion", "configuration", "mover", "poll_tail", "egress")
    phases = dict(zip(names, (b-a for a,b in zip(points, points[1:])), strict=True))
    require(min(phases.values()) > 0 and sum(phases.values()) == ext["elapsed"]
            and ext["end"] < traffic["tohost"] <= poll, "invalid job or drain partition")
    result = dict(mode=mode, gap=gap, elapsed=ext["elapsed"], phases=phases,
                  accelerator={k:v for k,v in acc.items() if k not in ("reads", "writes")},
                  reads=timing, csr=control, banks=bank, external=ext, traffic=traffic,
                  retirement=ack, load_sha256=app["load_sha256"])
    if traced:
        result["issue"] = hart.check(run, elf, mode, poll, end)
        observe.join(result["issue"], marks, control, ack, ext, traffic)
    return result


def check(run, elf, mode, gap, traced, bad):
    poll, end = shutdown.clocks(run, bad, traced)
    logs = run/"logs"
    last = shutdown.quiet(logs, poll, end)
    if bad:
        require((mode, gap, traced) == (0, 0, False), "wrong fault mode")
        result = rejected(run, poll, end)
        status = result["tohost_edge"]
    else:
        result = legal(run, elf, mode, gap, traced, poll, end)
        status = result["traffic"]["tohost"]
    extra = shutdown.runtime(logs/"wn_banks.trace", status, poll)
    result["shutdown"] = dict(poll=poll, end=end, last=last, runtime=extra, stores=shutdown.stores(logs))
    return result
