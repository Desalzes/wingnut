"""Join EXP-070 SRAM observations to external beats and accelerator grants.

Use external.banks.check on logs/wn_banks.trace beside wn_wide.trace. 'acc'
and 'external' are already verified by rtl.trace.verify and external.trace.check.
The bank interface carries no requester ID. Phase, lane, data and grant matching
are necessary evidence, not independent identification of each bus master.
"""

from hashlib import sha256
import json
from pathlib import Path
import re

from .trace import BASE, PROTOCOL, SPEC_SHA, bus, require


PACKED, Y, LIMIT = 0x4100, 0x8300, 0x8b00
EDGE = rb"([1-9][0-9]{0,6})"
BANK = rb"([0-9]|[12][0-9]|3[01])"
ROW = rb"(0|[1-9][0-9]{0,2})"
DATA = rb"([0-9a-f]{16})"
PATTERNS = {
    b"RESET": re.compile(rb"RESET " + EDGE + rb"\n"),
    b"M": re.compile(rb"M " + EDGE + rb" ([0-9a-f]{2})\n"),
    b"D": re.compile(rb"D " + EDGE + b" " + BANK + b" " + DATA + rb"\n"),
    b"B": re.compile(rb"B " + EDGE + b" " + BANK + b" " + ROW + rb" ([01]) ([0-9a-f]{2}) " + DATA + rb"\n"),
    b"END": re.compile(rb"END " + EDGE + rb"\n"),
}


def events(path, image, markers, resets, last):
    """Consume the emitter's exact within-edge order, including D before B."""
    previous = (0, 0)
    pending = {}
    with path.open("rb") as stream:
        for number, line in enumerate(stream, 1):
            kind = line.partition(b" ")[0]
            match = kind in PATTERNS and PATTERNS[kind].fullmatch(line)
            require(match, f"malformed bank trace line {number}")
            edge = int(match[1])
            if kind == b"END":
                require(previous[0] <= edge == last <= 5_000_000 and not stream.read(1),
                        "bank footer disagrees with accelerator or has trailing data")
                require(not pending, "missing final bank return")
                return
            if kind == b"RESET":
                require(edge == len(resets)+1 and previous[0] == len(resets), "late reset")
                resets.append(edge)
                previous = (edge, 64)
                continue
            require(resets, "no reset before bank activity")
            rank = -1 if kind == b"M" else 2*int(match[2]) + int(kind == b"B")
            require((edge, rank) > previous and edge <= last, f"bank event order at {edge}")
            previous = (edge, rank)
            if kind == b"M":
                markers.append((edge, int(match[2], 16)))
                continue
            bank = int(match[2])
            if kind == b"D":
                require(bank in pending, f"unexpected return at {edge} bank {bank}")
                due, address = pending.pop(bank)
                require(edge == due, f"late bank return at {edge}")
                if address < LIMIT:
                    require(int(match[3], 16) == word(image, address), f"wrong SRAM response at {edge}")
                continue
            row, write, be, data = int(match[3]), int(match[4]), int(match[5], 16), int(match[6], 16)
            require(row < 512 and bank not in pending, f"bad row or missing return at {edge}")
            address = (row << 8) | (bank << 3)
            if not write:
                require(not data, f"nonzero read placeholder at {edge}")
                pending[bank] = (edge+1, address)
            yield edge, address, write, be, data
    raise ValueError("missing END in bank trace")


def word(image, address):
    return int.from_bytes(image[address:address+8], "little")


def transfers(path, external, image):
    """Bind every accepted wide payload address to a timestamp and 64 data bytes."""
    beats = {}

    def observe(e):
        off = e.addr - BASE
        if not e.commit or not 0 <= off < 0x6800:
            return
        if e.write:
            require(0x6000 <= off < 0x6800 and e.mask == 2**64-1, "bad external output")
            addr = Y + off - 0x6000
            data = e.wdata
        else:
            require(0x1000 <= off < 0x5100, "bad external input")
            addr = off - 0x1000
            data = e.rdata
        require(addr % 64 == 0 and addr not in beats, "bad external beat address")
        require(data.to_bytes(64, "little") == image[addr:addr+64], "external payload mismatch")
        beats[addr] = e.edge

    raw = bus(path.with_name("wn_wide.trace"), 512, external["gap"], observe)
    require(raw == external["wide"] and len(beats) == 292, "external trace mismatch")
    inputs = [edge for addr, edge in beats.items() if addr < PACKED]
    outputs = [edge for addr, edge in beats.items() if addr >= Y]
    require([len(inputs), len(outputs), min(inputs), max(inputs), min(outputs), max(outputs)] ==
            [external[k] for k in ("input_beats", "output_beats", "first_input", "last_input",
                                    "first_output", "last_output")], "external timing mismatch")
    return beats


def check(path: Path, host: bytes, packed: bytes, expected: bytes, acc: dict, external: dict) -> dict:
    spec = PROTOCOL.read_bytes()
    require(sha256(spec).hexdigest() == SPEC_SHA, "unexpected protocol")
    layout = json.loads(spec)["layout"]
    require(len(host) == 0x6800 and int.from_bytes(host[:4], "little") ==
            external["mode"] == acc["mode"] in (0, 1),
            "different job descriptors")
    image = host[0x1000:0x5100] + packed + expected
    for key, data in (("weights", image[:0x4000]), ("x", image[0x4000:PACKED]),
                      ("packed", packed), ("y", expected)):
        require(len(data) == layout[key]["bytes"] and sha256(data).hexdigest() == layout[key]["sha256"],
                f"unexpected {key} fixture")
    beats = transfers(path, external, image)
    # Local byte addresses in the grant witness include all 17 address bits.
    grants = {}
    for write, name, base, count in ((0, "reads", PACKED, 2112), (1, "writes", Y, 256)):
        require(len(acc[name]) == count, f"wrong number of {name}")
        prior = acc["start"]
        for i, (edge, addr, mask, data) in enumerate(acc[name]):
            require(prior < edge < acc["done"] and addr == base+8*i and
                    mask == 255 and data == word(image, addr), f"invalid {name} grant {i}")
            grants[addr] = (edge, write, mask)
            prior = edge

    reset, markers = [], []
    dma_edges = {}
    consume = [0] * PACKED
    stores = bytearray(Y-PACKED)
    phases = {}
    runtime = [0, 0]
    for t, addr, write, be, data in events(path, image, markers, reset, acc["last_edge"]):
        if addr >= LIMIT:
            runtime[write] += 1
            continue
        if (addr < PACKED and write) or (addr >= Y and not write):
            # One 512-bit DMA access selects eight adjacent 64-bit banks.
            beat = addr & ~63
            require(dma_edges.setdefault(beat, t) == t, f"split or repeated DMA beat at {t}")
            if write:
                require(be == 255 and data == word(image, addr) and beats[beat] < t,
                        f"bad DMA input at {t}")
                phase = "dma_in"
            else:
                # Read BE comes from an unrelated AXI W channel. Check full D data instead.
                require(t+1 <= beats[beat], f"premature external write for DMA read at {t}")
                phase = "dma_out"
        elif addr < PACKED or (addr < Y and write):
            # RV32 packing reads the input words and writes aligned headers and byte masks.
            require(be in (15, 240) or (write and be.bit_count() == 1),
                    f"unexpected RV32 byte enables at {t}")
            phase = "pack_write" if write else "pack_read"
            for lane in range(8):
                if not (be >> lane & 1):
                    continue
                byte = addr+lane
                if not write:
                    require(not consume[byte], f"duplicate pack read at {t}")
                    consume[byte] = t
                    continue
                offset = byte - PACKED
                group, slot = divmod(offset, 264)
                require(not stores[offset] and data >> (8*lane) & 255 == image[byte],
                        f"wrong or repeated packed byte at {t}")
                if slot < 4 or slot >= 8:
                    source = 0x4000 + group*4+slot if slot < 4 else (slot-8)*64 + group
                    require(0 < consume[source] < t, f"packed before source load at {t}")
                stores[offset] = 1
        else:
            require(grants.pop(addr, None) == (t, write, be), f"unmatched accelerator access at {t}")
            require(not write or data == word(image, addr), f"wrong accelerator write at {t}")
            phase = "accelerator_write" if write else "accelerator_read"

        record = phases.setdefault(phase, dict(first=t, last=t, accesses=0))
        record["last"] = t
        record["accesses"] += 1

    require(reset == external["wide"]["reset_edges"] == external["narrow"]["reset_edges"],
            "bank reset mismatch")
    require([v for _, v in markers] == [0x51, 0x52, 0x53], "invalid software markers")
    start, configured, drained = [edge for edge, _ in markers]
    require(not grants and all(consume) and all(stores), "missing accelerator or packing access")
    require(dma_edges.keys() == beats.keys() and len(set(dma_edges.values())) == len(beats)
            and phases["dma_in"]["accesses"] == 260*8 and phases["dma_out"]["accesses"] == 32*8,
            "incomplete DMA banks")
    require(start == external["start"] < external["descriptor"] < external["first_input"]
            and phases["dma_in"]["last"] < min(phases[k]["first"] for k in ("pack_read", "pack_write"))
            and phases["pack_write"]["last"] < configured < acc["mode_we"] < acc["start"]
            and phases["accelerator_read"]["last"] < phases["accelerator_write"]["first"]
            and phases["accelerator_write"]["last"] + 1 < acc["done"] < drained < phases["dma_out"]["first"]
            and external["last_output"] < external["end"] <= acc["last_edge"]
            and max(external[k]["last_event"] for k in ("narrow", "wide")) <= acc["last_edge"],
            "inconsistent marker or DMA timing")
    ingress = [t - beats[a] for a, t in dma_edges.items() if a < PACKED]
    egress = [beats[a] - t for a, t in dma_edges.items() if a >= Y]
    return dict(markers=markers, reset_edges=reset, last_edge=acc["last_edge"], phases=phases,
                external_to_sram_range=[min(ingress), max(ingress)],
                sram_to_external_range=[min(egress), max(egress)],
                dma_input_beats=260, dma_output_beats=32, packed_bytes=sum(stores),
                runtime_reads=runtime[0], runtime_writes=runtime[1])
