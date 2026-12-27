"""Offline witness for EXP-070 batch-01 gap-16-0-1 only.

Report modeled commits relative to the tag. No consumer read is implied.
Pair this with the batch's separate executable, log inventory and bank checks.
Never substitute this diagnostic for validation of a successful trial.
"""

from bisect import bisect_right
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import readout
from external.trace import BASE, SIZE, TAG, bus, expected_image, require

Y = BASE + 0x6000
TOHOST = 0x80002e00
INPUTS = list(range(1278, 5423, 16))
OUTPUTS = list(range(120326, 120711, 16)) + [
    120742, 120774, 120790, 120822, 120854, 120870, 120902,
]


def check(run: Path) -> dict:
    """Validate the first failed job. Returned row and byte ranges include both ends."""
    logs = run / "logs"
    host = (run / "host.bin").read_bytes()
    final = expected_image(host)  # direct integer dot products on the original bytes
    require(host[0] == 0 and (run / "final.bin").read_bytes() == final, "wrong demand image")
    y = final[0x6000:]
    require((run / "expected.bin").read_bytes() == y, "expected output drift")
    control, inputs, outputs, requests = [], [], [], {}

    def narrow(e):
        if BASE <= e.addr < BASE + SIZE or e.addr & ~7 == TOHOST:
            require(e.commit, "uncommitted narrow control")
            if e.write:
                require(e.mask == 15, "wrong control byte enables")
                control.append((e.edge, e.addr, e.wdata & 0xffffffff))
            else:
                require(e.addr == BASE and e.rdata.to_bytes(8, "little") == host[:8],
                        "unexpected control read")
                control.append((e.edge, e.addr, None))

    def wide(e):
        if not BASE <= e.addr < BASE + SIZE:
            require(not e.write, "unexpected external write")
            return
        requests.setdefault(e.addr, e.edge)
        if not e.commit:
            return
        if e.write:
            i = len(outputs) * 64
            require(e.addr == Y+i and e.mask == (1 << 64)-1 and
                    e.wdata.to_bytes(64, "little") == y[i:i+64], "wrong output beat")
            outputs.append(e.edge)
        else:
            i = 0x1000 + len(inputs) * 64
            require(not outputs and e.addr == BASE+i and
                    e.rdata.to_bytes(64, "little") == host[i:i+64], "wrong input beat")
            inputs.append(e.edge)

    n = bus(logs / "wn_narrow.trace", 64, 0, narrow)
    w = bus(logs / "wn_wide.trace", 512, 16, wide)
    require(n["reset_edges"] == w["reset_edges"] == [1, 2, 3], "wrong reset")
    require(control == [(1211, BASE, None), (120744, BASE+64, TAG), (120952, TOHOST, 1)],
            "wrong descriptor, tag or exit")
    descriptor, tag, tohost = (edge for edge, _, _ in control)
    require(inputs == INPUTS and outputs == OUTPUTS, "unexpected payload commit edges")
    require(n["last_event"] == tohost and w["last_event"] <= 120999, "unexpected final bus event")
    readout.termination(run, 120999, False)

    count = bisect_right(outputs, tag)
    pending = Y + 64*count
    first = requests[pending]
    require(count == 26 and first == 120759 and tag < first < outputs[count] < outputs[-1] < tohost,
            "wrong early completion signature")
    return dict(descriptor_edge=descriptor, input_beats=len(inputs), output_beats=len(outputs),
                committed_by_tag=count, tag_edge=tag, first_pending_request=first,
                late_commit_edges=outputs[count:], pending_bytes=len(y)-64*count,
                pending_rows=[8*count, 255], pending_addresses=[pending, BASE+SIZE-1],
                tohost_edge=tohost, exit_edge=120999, final_y_sha256=sha256(y).hexdigest())


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1])), indent=2, sort_keys=True))
