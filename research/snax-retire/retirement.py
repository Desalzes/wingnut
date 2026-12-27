"""Join EXP-071 DMA receipts to verified bank and external traces.

The caller has already checked bytes, software markers, and the accelerator
using external.banks.check and external.trace.check. Branch dependency needs
the separate instruction witness. All counters below are sampled pre-edge.
"""

from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[1] / "snax-stream"))
from diagnostics import dma
from external.banks import events
from external.trace import BASE, SIZE, TAG, bus, require


def payload(logs, mode, ext):
    """Recover every accepted external beat in address order."""
    control, data = [], []

    def narrow(e):
        if BASE <= e.addr < BASE + SIZE and e.commit:
            control.append((e.edge, e.addr, e.write, e.rdata if not e.write else e.wdata & 0xffffffff))
            if e.write:
                require(e.mask == 15, "partial success tag")

    def wide(e):
        if BASE <= e.addr < BASE + SIZE and e.commit:
            require(not e.write or e.mask == dma.MASK, "partial external output")
            data.append((e.edge, e.addr, e.write))

    require(bus(logs/"wn_narrow.trace", 64, 0, narrow) == ext["narrow"] and
            bus(logs/"wn_wide.trace", 512, ext["gap"], wide) == ext["wide"],
            "external witness mismatch")
    require(control == [(ext["descriptor"], BASE, 0, 0xa5a5a5a500000000 | mode),
                        (ext["end"], BASE + 64, 1, TAG)], "descriptor padding, mode or tag")
    expected = [(BASE+i, 0) for i in range(0x1000, 0x5100, 64)]
    expected += [(BASE+i, 1) for i in range(0x6000, SIZE, 64)]
    require([(addr, wr) for _, addr, wr in data] == expected, "external DMA addresses")
    edges = [t for t, _, _ in data]
    require([edges[i] for i in (0, 259, 260, -1)] ==
            [ext[k] for k in ("first_input", "last_input", "first_output", "last_output")],
            "external DMA timing")
    return edges


def local_beats(run, banks):
    """Reconstruct all eight lanes per beat from the already verified SRAM trace."""
    image = ((run/"host.bin").read_bytes()[0x1000:0x5100] +
             (run/"packed.bin").read_bytes() + (run/"expected.bin").read_bytes())
    markers, resets, lanes, first = [], [], [], {}
    for t, addr, write, mask, _ in events(run/"logs/wn_banks.trace", image, markers,
                                         resets, banks["last_edge"]):
        if (write and addr < 0x4100) or (not write and 0x8300 <= addr < 0x8b00):
            require(not write or mask == 255, "partial inbound SRAM write")
            lanes.append((t, addr))
        elif addr < 0x4100 or (write and addr < 0x8300):
            first.setdefault("pack_write" if write else "pack_read", t)
    require(first == {key: banks["phases"][key]["first"] for key in ("pack_read", "pack_write")},
            "conversion timing differs from bank evidence")
    require(markers == [tuple(m) for m in banks["markers"]] and resets == [1, 2, 3],
            "bank markers or reset")
    starts = [*range(0, 0x4100, 64), *range(0x8300, 0x8b00, 64)]
    edges = [t for t, _ in lanes[::8]]
    require(len(edges) == len(starts) and
            lanes == [(t, base+i) for t, base in zip(edges, starts) for i in range(0, 64, 8)],
            "split, missing or out-of-order SRAM beat")
    return edges


def command_log(e):
    polls = dma.commands(e)  # samples next/completed at Q, checks R after the spill register
    copies = [q[1:] for q in e["Q"] if q[1] >> 25 != 4]
    expected = []
    for source, target, length in dma.TRANSFERS:
        # Snitch sign-extends the low RV32 register. The high register is zero.
        for op, addr in ((0x00d6002b, source), (0x02b5002b, target)):
            value = addr | (0xffffffff00000000 if addr >> 31 else 0)
            expected.append((op, 0, value, 0))
        expected.append((0x0407052b, 10, length, 0))
    require(copies == expected, "DMA descriptor instructions or operands")
    require(all(q[1:] == (0x080002ab, 5, 0, 0) for q in e["Q"] if q[1] >> 25 == 4),
            "expected DMSTATI t0,0")
    ids = [(t, val) for t, rd, val, _ in e["R"] if rd == 10]
    require([v for _, v in ids] == [2, 3, 4], "wrong DMCPYI IDs")
    return polls, ids


def check(run: Path, mode: int, banks: dict, ext: dict) -> dict:
    """Check one legal job. Fail before returning any incomplete receipt."""
    logs = run/"logs"
    e, end = dma.read_dma(logs/"wn_dma.trace")
    require(type(mode) is int and mode == ext["mode"] in (0, 1) and
            end == banks["last_edge"] and banks["reset_edges"] == ext["narrow"]["reset_edges"]
            == ext["wide"]["reset_edges"] == [1, 2, 3], "mode, clock or reset")
    polls, ids = command_log(e)
    remote = payload(logs, mode, ext)
    local = local_beats(run, banks)
    dma.bursts(e, remote[260:])  # AW, WLAST, strobes, B IDs/codes, last B == T
    require([a[3]+1 for a in e["A"]] == [64, 64, 64, 64, 4, 32], "burst partition")
    source = remote[:260] + local[260:]
    destination = local[:260] + remote[260:]
    start, configured, drained = (edge for edge, _ in banks["markers"])
    out_src = [t for t, op, *_ in e["Q"] if op == 0x00d6002b][-1]
    conversion = min(banks["phases"][name]["first"] for name in ("pack_read", "pack_write"))
    require(ext["start"] == start < ext["descriptor"] < e["Q"][0][0] and
            conversion < configured < drained < out_src and remote[-1] < ext["end"] <= end,
            "DMA phase boundaries")
    transfers = []
    # Four aligned 4 KiB weight bursts, one activation burst and one result burst.
    for i, (begin, stop) in enumerate(((0, 256), (256, 260), (260, 292))):
        issued = e["N"][i][0]
        t = e["T"][i][0]
        require(issued <= source[begin] and ids[i][0] < t, "DMA issue, source or copy reply")
        for k in range(begin, stop):
            burst = k//64 if k < 260 else 5
            aw, w, b = e["A"][burst][0], e["W"][k][0], e["B"][burst][0]
            require(source[k] < w <= destination[k] <= b and aw <= destination[k],
                    f"DMA beat {k} outside source, write or response window")
        transfers.append(dict(id=ids[i][1], id_reply=ids[i][0], enqueue=e["F"][i][0],
                              source=e["F"][i][1], destination=e["F"][i][2],
                              issue=issued, beats=stop-begin, last_w=e["W"][stop-1][0],
                              last_commit=destination[stop-1], last_b=t, retirement=t, completed=t+1))

    def wait(i, before):
        group = [p for p in polls if e["F"][i][0] < p[0] < before]
        target = i+2
        # After R the registered result, dependent branch, fence and barrier
        # each take at least one edge. A taken branch must reissue through
        # the registered request path. Extra stalls are permitted.
        require(group and group[-1][1]+4 < before and group[-1][3] == target and
                transfers[i]["completed"] <= group[-1][0] and
                all(a[3] < target and a[1]+4 <= b[0] for a, b in zip(group, group[1:])),
                f"missing, premature or repeated completion wait for {target}")
        return dict(target=target, polls=len(group), first_request=group[0][0],
                    last_request=group[-1][0], last_reply=group[-1][1])

    inbound, outbound = wait(1, conversion), wait(2, ext["end"])
    require(inbound["polls"] + outbound["polls"] == len(polls), "poll outside wait")
    return dict(transfers=transfers, inbound=inbound, outbound=outbound,
                conversion=conversion, tag=ext["end"], last_edge=end)
