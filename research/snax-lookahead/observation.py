"""Keep the EXP-073 job checks, changing only the external bus reader.

test_replication.py compares the entire function against the pinned parent.
The new reader checks the unmodified raw buses, including the additional line.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import binding
import image_bus
from trial import (controls, drain_job, elf, execution, handoff, memory, observe,
                   packio, partition, ports, readout, require, retirement, shutdown, tile)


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
    ext, traffic, edges = image_bus.external(run, app, gap, mode, fault, owner, poll, end)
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
