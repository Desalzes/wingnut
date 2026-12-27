"""Inspect the EXP-071 shutdown without supplying the unobserved next edge."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report
import batch
import host
import measure
from diagnostics import dma
from external import trace
from external.trace import require


def excerpt(run, name):
    logs = run / "logs"
    terminal = report.witness(logs)
    reads = [0, 0]
    returned = [0, 0]
    pending = {}
    for line in (logs / "wn_banks.trace").read_bytes().splitlines():
        op, tick, *r = line.split()
        if op == b"B" and r[2] == b"0":
            bank, row = map(int, r[:2])
            job = int((row*32+bank)*8 < 0x8b00)
            pending[bank] = job
            reads[job] += 1
        elif op == b"D":
            returned[pending.pop(int(r[0]))] += 1
    require(pending == {terminal["bank"]: 0} and reads == [22, 6528] and returned == [21, 6528],
            "unexpected read accounting")
    address = 0x10000000 + (terminal["row"]*32+terminal["bank"])*8
    raw = batch.inventory(run, False, False)
    raw.pop("logs/.rtlbinary")
    require(report.digest(raw) == name, "changed raw capture")
    image = host.image(0)
    trace.check(run, 4, image, 1009)
    outputs = []

    def append(e):
        if e.write and e.commit:
            require(e.addr == host.BASE+0x6000+len(outputs)*64 and e.mask == (1 << 64)-1,
                    "wrong output beat")
            outputs.append([e.edge, e.wdata.to_bytes(64, "little").hex()])

    trace.bus(logs/"wn_wide.trace", 512, 4, append)
    events, last = dma.read_dma(logs/"wn_dma.trace")
    dma.commands(events)
    dma.bursts(events, [edge for edge, _ in outputs])
    require(last == terminal["last_edge"], "different DMA and bank footers")
    return dict(files=raw, terminal=terminal, last_address=hex(address), reads=reads,
                returns=returned, outputs=outputs, last_dma={k: events[k][-1] for k in "WBTSQR"},
                last_bank_rows=(logs/"wn_banks.trace").read_text().splitlines()[-8:])


def inspect(stopped, data):
    require(stopped["outcome"] == "INCONCLUSIVE" and stopped["second_launched"] is False and
            stopped["verified"] == [j[0] for j in batch.JOBS[:report.STOP]] and
            stopped["reason"] == report.ERROR and stopped["stopped_at"] == report.LABEL,
            "changed disposition")
    require(report.digest(stopped["observations"]) == report.PORTABLE == stopped["portable_sha256"]
            and report.digest(data["files"]) == stopped["observations"][report.LABEL],
            "raw inventory mismatch")
    wanted = trace.expected_image(host.image(0))
    require(sha256(wanted).hexdigest() == data["files"]["final.bin"], "unexpected host result")
    outputs = data["outputs"]
    require(len(outputs) == 32 and all(b[0]-a[0] >= 4 for a, b in zip(outputs, outputs[1:]))
            and all(len(row) == 128 for _, row in outputs) and
            b"".join(bytes.fromhex(row) for _, row in outputs) == wanted[0x6000:],
            "output count, data or spacing")
    d = data["last_dma"]
    t = data["terminal"]
    require(t == stopped["witness"] and data["reads"] == [22, 6528]
            and data["returns"] == [21, 6528] and
            int(data["last_address"], 16) == 0x10000000+(t["row"]*32+t["bank"])*8 == 0x1001fbc8
            and data["last_bank_rows"][-2:] == ["B 117299 25 507 0 0f 0000000000000000", "END 117299"]
            and t["last_edge"]+1 == t["return_due"] == 117300, "pending read")
    require(d["W"] == [117073, 1, (1 << 64)-1] and d["B"] == [117114, 0, 0]
            and d["T"] == [117114, 1, 0] and d["S"] == [117115, 5, 4, 0]
            and d["Q"] == [117117, 0x080002ab, 5, 0, 0] and d["R"] == [117118, 5, 4, 0]
            and d["W"][0] <= outputs[-1][0] == 117108 < d["T"][0] < d["R"][0] <
            t["tag"] == 117137 < t["tohost"] == 117295 < t["last_edge"], "event order")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first-output", type=Path, help="compare against local raw files too")
    parser.add_argument("--export", type=Path, help="write a new terminal excerpt")
    args = parser.parse_args()
    evidence = HERE.parent / "evidence"
    stopped = json.loads((evidence/"stopped.json").read_bytes())
    if args.first_output:
        run = args.first_output.resolve(strict=True)/report.LABEL
        data = excerpt(run, stopped["observations"][report.LABEL])
        inspect(stopped, json.loads(measure.encode(data)))
        measure.receipt(args.export or evidence/"terminal.json", data, bool(args.export))
    else:
        require(not args.export, "need the first capture")
        inspect(stopped, json.loads((evidence/"terminal.json").read_bytes()))
    print("INCONCLUSIVE. The 256 outputs match. One non-job read was still pending at shutdown.")
