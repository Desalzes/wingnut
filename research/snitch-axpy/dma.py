"""Account for the iDMA backend during the job, including the argument copy.

The pinned iDMA tracer emits a row on busy, request-valid or response-valid.
A missing cycle is not an observed stall. These are backend AXI handshakes,
including the local side of a copy. Do not add these bytes to the wide port.
"""

from collections import Counter
import re

FILE = "dma_trace_00008_00000.log"
FIELDS = {
    "meta": "time",
    "backend": "req_length req_ready req_valid rsp_ready rsp_valid",
    "busy": "buffer eh_cnt eh_fsm r_dp r_leg raw_coupler w_dp w_leg",
    "bus": "axi_read_rsp_ready axi_read_rsp_valid axi_write_req_ready "
           "axi_write_req_strobe axi_write_req_valid",
}


def pattern():
    groups = []
    for group, fields in FIELDS.items():
        parts = []
        for key in fields.split():
            if key in ("time", "req_length", "axi_write_req_strobe"):
                bits = "[0-9a-f]{1,16}"
            else:
                bits = "[01]"
            parts.append(f"'{key}': 0x(?P<{key}>{bits}),")
        groups.append(f"'{group}':{{{''.join(parts)}}},")
    return re.compile("{" + "".join(groups) + "}")


LINE = pattern()


def account(lines, start_ps, stop_ps, tile):
    sizes, strobes = [], Counter()
    counts = Counter()
    previous, pending = -1, 0
    first = last = None
    for index, line in enumerate(lines):
        if index == 0:
            if not line.startswith("{'cnst':{") or "'data_width': 0x200," not in line:
                raise ValueError("Expected a 512-bit iDMA trace")
            line = "{" + line[line.index("'meta':"):]
        event = LINE.fullmatch(line.rstrip("\n"))
        if event is None:
            raise ValueError(f"Malformed iDMA sample {index}")
        time = 1000 * int(event["time"], 16)
        if time <= previous:
            raise ValueError("Nonmonotone iDMA clock")
        previous = time
        if not start_ps <= time < stop_ps:
            continue
        counts["observed_cycles"] += 1
        if event["req_valid"] == "1":
            if event["req_ready"] == "1":
                sizes.append(int(event["req_length"], 16))
                first = first if first is not None else time
                pending += 1
            else:
                counts["request_wait"] += 1
        if event["rsp_ready"] == event["rsp_valid"] == "1":
            if not pending:
                raise ValueError("Unmatched iDMA response")
            pending -= 1
            last = time
        for name, channel in (("read", "axi_read_rsp"), ("write", "axi_write_req")):
            if event[channel + "_valid"] == "1":
                if event[channel + "_ready"] == "1":
                    counts[name + "_beats"] += 1
                    if name == "write":
                        strobes[int(event["axi_write_req_strobe"], 16).bit_count()] += 1
                else:
                    counts[name + "_wait"] += 1
    if pending or sizes != [40] + [tile * 8] * (3 * (2560 // tile)):
        raise ValueError("Missing or incorrect iDMA transfers")
    if (counts["read_beats"] != 961 or counts["write_beats"] != 961
            or strobes != {40: 1, 64: 960} or not first < last):
        raise ValueError("Incomplete iDMA data")
    return dict(requests=len(sizes), payload_bytes=sum(sizes), first_request_ps=first,
                last_response_ps=last, **{key: counts[key] for key in
                ("observed_cycles", "request_wait", "read_beats", "write_beats",
                 "read_wait", "write_wait")})


def analyze(folder, timing, tile):
    if list(folder.glob("dma_trace_*.log")) != [folder / FILE]:
        raise ValueError("Expected one iDMA backend")
    with (folder / FILE).open() as log:
        return account(log, timing["start_ps"], timing["stop_ps"], tile)
