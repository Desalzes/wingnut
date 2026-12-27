"""Join one EXP-073 observation to all the independent transaction witnesses."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import packio
import controls
from owners import ports
from external import banks
from external.trace import require
from rtl import trace as tile
import job as drain_job
import observe
import readout
import retirement
import shutdown

sys.path.insert(0, str(HERE/"firmware"))
import elf
import execution


def grant_map(acc, image):
    """Key by byte address. A tile read matches a D, not the B placeholder."""
    grants = {}
    for write, key, base, count in ((0,"reads",banks.PACKED,2112), (1,"writes",banks.Y,256)):
        require(len(acc[key]) == count, "grant count")
        previous = acc["start"]
        for i, (t, addr, mask, data) in enumerate(acc[key]):
            require(previous < t < acc["done"] and addr == base+8*i and mask == 255
                    and data == banks.word(image, addr), "tile grant")
            grants[addr] = (t, write, mask, data if write else 0)
            previous = t
    return grants


def memory(run, owner, acc):
    w = (run/"host.bin").read_bytes()[0x1000:0x5100]
    image = w + (run/"packed.bin").read_bytes() + (run/"expected.bin").read_bytes()
    require(len(image) == banks.LIMIT, "local image")
    grants = grant_map(acc, image)
    markers, reset, phases = [], [], {}
    path = run/"logs/wn_banks.trace"
    for t, a, wr, mask, data in banks.events(path, image, markers, reset, owner["last_edge"]):
        if a >= banks.LIMIT:
            continue
        if a < banks.PACKED:
            phase = "dma_in" if wr else "pack_read"
        elif a < banks.Y:
            phase = "pack_write" if wr else "tile_read"
        else:
            phase = "tile_write" if wr else "dma_out"
        if phase.startswith("tile"):
            require(grants.pop(a, None) == (t,wr,mask,data), "mover and bank disagree")
        stats = phases.setdefault(phase, dict(first=t, last=t, words=0))
        stats["last"] = t
        stats["words"] += 1
    require(not grants and reset == [1,2,3] and
            markers == [(t, 0x51+i) for i,t in enumerate(owner["markers"])], "missing grant or marker")
    require(phases["pack_read"]["first"] == owner["conversion"] and
            phases["pack_write"]["last"] == owner["last_grant"] and
            phases["tile_read"]["first"] == owner["first_tile"] and
            phases["tile_write"]["last"] == owner["last_tile"], "physical phase disagreement")
    return dict(markers=markers, reset_edges=reset, phases=phases, last_edge=owner["last_edge"])


def handoff(flags, ack):
    # The bus lacks a hart ID. At least one read must precede the corresponding
    # copy, and the linked instruction trace identifies the issuer separately.
    require(min(flags["read_mode"]) < ack["transfers"][0]["enqueue"] and
            min(flags["published"]) < ack["transfers"][2]["enqueue"], "DMA before shared input")


def partition(owner, acc, ack, ext):
    """Use the same completed-ID reply boundary before either conversion path."""
    start, packed, drained = owner["markers"]
    reply = ack["inbound"]["last_reply"]
    require(start == ext["start"] < ext["descriptor"] < reply < owner["first_offer"] <= owner["conversion"]
            == ack["conversion"] <= owner["last_grant"] < owner["last_return"] < packed
            and drained < ack["outbound"]["last_reply"] < ext["end"], "inconsistent milestones")
    points = (start, reply, packed, acc["start"], acc["done"], drained, ext["end"])
    names = ("ingress", "conversion_and_sync", "configuration", "mover", "poll_tail", "egress")
    phases = dict(zip(names, (b-a for a,b in zip(points, points[1:])), strict=True))
    require(min(phases.values()) > 0 and sum(phases.values()) == ext["elapsed"], "charge partition")
    return phases


def check(run: Path, app: Path, mode: int, gap: int, traced: bool, fault):
    require(type(gap) is int and gap in (0,1,4,16) and type(traced) is bool and
            (not traced or gap in (0,16)) and (fault is None or
            (fault in packio.BAD and not traced and gap == 0)), "trial settings")
    load = elf.verify(app)
    poll, end = shutdown.clocks(run, fault is not None, traced)
    logs = run/"logs"
    last = shutdown.quiet(logs, poll, end)
    owner = ports.check(run, mode, fault)
    require(owner["last_edge"] == end and owner["last_activity"] <= end-shutdown.QUIET,
            "owner clock or quiet interval")
    last["wn_owners"] = owner["last_activity"]
    ext, traffic, edges = packio.external(run, app, gap, mode, fault, owner, poll, end)
    runtime = shutdown.runtime(logs/"wn_banks.trace", traffic["tohost"], poll)
    result = dict(mode=mode, gap=gap, fault=fault, load_sha256=load["load_sha256"],
                  owner=owner, external=ext, traffic=traffic,
                  shutdown=dict(poll=poll, end=end, last=last, runtime=runtime,
                                stores=shutdown.stores(logs)))
    flags = traffic["flags"]
    if fault:
        controls.inactive(logs/"wn.trace", end)
        # Require even the first input command to follow a shared mode read.
        ack = drain_job.invalid_dma(logs, (run/"host.bin").read_bytes(), end,
                                    flags["error"], edges, min(flags["read_mode"]))
        require(ack["conversion"] == owner["conversion"] and ack["last_reply"] <
                owner["first_offer"] <= owner["conversion"] < flags["error"] < ext["end"],
                "illegal job ordering")
        result.update(error=3, retirement=ack,
                      csr=controls.check(logs/"wn_csr.trace", owner, flags, ack))
        return result

    acc = tile.verify(logs/"wn.trace", run/"packed.bin", run/"expected.bin", 1)
    bank = memory(run, owner, acc)
    ack = retirement.check(run, mode, bank, ext)
    handoff(flags, ack)
    control = controls.check(logs/"wn_csr.trace", owner, flags, ack["inbound"], acc)
    result.update(elapsed=ext["elapsed"], phases=partition(owner, acc, ack, ext),
                  accelerator={k:v for k,v in acc.items() if k not in ("reads", "writes")},
                  reads=readout.timing(logs/"wn.trace", acc), csr=control, banks=bank, retirement=ack)
    if traced:
        issue = execution.check(run, app, mode, poll, end)
        observe.join(issue, owner["markers"], control["tile"], ack, ext, traffic)
        require(issue["csr_reads"] == control["reads"] and
                issue["packer_polls"] == (control["pack"]["polls"] if mode else 0)
                and issue["load_sha256"] == load["load_sha256"], "unmatched traced arm")
        result["issue"] = issue
    return result
