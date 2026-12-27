"""Offline EXP-070 check of the reviewed RV32 load image, never a run verdict.

The digest covers each PT_LOAD header and its bytes in order. This image has
no zero-filled segment tails. The checker rejects a change to that layout.
Debug paths may differ across rebuilds. Supply --paired to require byte identity
within a pair. Instruction addresses describe static sites, not issue order.
FESVR consumes and clears tohost. Check the actual post-tag store of 1 and a
normal, uninterrupted host exit separately, not the final contents of tohost.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct


ENTRY = 0x80000000
HOST = (0x81000000, 0x81006800)
LOAD_SHA256 = "e74667028e2276b864b5f6ca6ec2f1f6ffb9c11f5115f14fa29f4985bfb4d70c"
# File offset, physical and virtual address, bytes, flags. No padding in memory.
LOADS = ((0x1000, ENTRY, 0x2b18, 5), (0x3b18, 0x80002b18, 0x2ac, 4),
         (0x3e00, 0x80002e00, 0x8c, 6))
# The executable bytes are pinned above. The debugger and FESVR use symbols
# outside those segments, so check those independently, including duplicates.
SYMBOLS = {
    "_start": (ENTRY, 0), "main": (0x800001e0, 1168), "snrt_main": (0x80002708, 1040),
    "tohost": (0x80002e00, 0), "fromhost": (0x80002e40, 0), "_edram": (0x80002e8c, 0),
    "__tdata_start": (0x80002e48, 0), "__tdata_end": (0x80002e48, 0),
    "__tbss_start": (0x80002e48, 0), "__tbss_end": (0x80002e50, 0), "_cls_ptr": (0, 4),
    "__cdata_start": (0x80002e50, 0), "__cdata_end": (0x80002e50, 0),
    "__cbss_start": (0x80002e50, 0), "__cbss_end": (0x80002e60, 0), "_cls": (0x80002e50, 16),
    "job_error": (0x80002e70, 4), "invalid": (0x80002e74, 8),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def symbols(data, shoff, count, names):
    """Check the same named tables as Spike fesvr/elfloader.cc."""
    require(0 < names < count and shoff + count*40 == len(data), "invalid section table")
    sections = list(struct.iter_unpack("<10I", data[shoff:shoff + count*40]))

    def body(index, kind):
        _, tag, _, _, off, size, *_ = sections[index]
        require(tag == kind and off + size <= len(data), "invalid symbol or string table")
        return data[off:off+size]

    def string(table, offset):
        end = table.find(b"\0", offset)
        require(end != -1, "invalid ELF string")
        return table[offset:end]

    table = body(names, 3)
    labels = [string(table, section[0]) for section in sections]
    require(labels.count(b".strtab") == labels.count(b".symtab") == 1, "missing or duplicate table")
    strings, entries = labels.index(b".strtab"), labels.index(b".symtab")
    strings_data = body(strings, 3)
    records = body(entries, 2)
    require(sections[entries][6] == strings and sections[entries][9] == 16 and len(records) % 16 == 0,
            "wrong ELF32 symbol format")
    found = {}
    for off, address, size, info, visibility, section in struct.iter_unpack("<IIIBBH", records):
        name = string(strings_data, off).decode("ascii", errors="replace")
        if name in SYMBOLS:
            expected = {"job_error": 1, "invalid": 1, "_cls_ptr": 0x16, "_cls": 0x11,
                        "main": 0x12, "snrt_main": 0x12}.get(name, 0x10)
            require(name not in found and 0 < section < count and info == expected and
                    visibility == 0 and (address, size) == SYMBOLS[name],
                    f"missing definition, duplicate or changed {name}")
            found[name] = address
    require(found.keys() == SYMBOLS.keys(), "missing reviewed symbols")
    return found


def reservation(sym):
    # Pinned start.S reserves CLS, an 8-byte slot, then staggered stacks and
    # TLS. main and snrt_main allocate 16 and 32 bytes in this lowering.
    def span(kind):
        return sym[f"__{kind}_end"] - sym[f"__{kind}_start"]

    tls = span("tdata") + span("tbss")
    cls = 0x10020000 - span("cdata") - span("cbss")
    top = cls - 8
    slots = []
    for hart in range(2):
        tp = (cls - 8 - hart*(1024+8) - tls) & ~7
        require(0x10008b00 <= tp-1024 and tp+tls <= top, "scratch, stacks or TLS overlap")
        slots.append({"hart": hart, "stack": [tp-1024, tp], "tls": [tp, tp+tls], "main_sp": tp-48})
        top = tp-1024
    return {"scratch": [0x10000000, 0x10008b00], "cls": [cls, 0x10020000], "harts": slots}


# Byte offsets from ENTRY, keyed to this compiler's instruction selection.
# 0x5b4 is the invalid-mode path. The success block at 0x650 branches back.
CONTROL = {
    0x374: 0x7c551073, 0x514: 0x7c551073, 0x518: 0x3ce025f3, 0x524: 0x3cb025f3,
    0x534: 0x3c051073, 0x540: 0x3c105073, 0x544: 0x3c245073, 0x548: 0x3c351073,
    0x554: 0x3c445073, 0x558: 0x3c551073, 0x560: 0x3c605073, 0x564: 0x3c745073,
    0x568: 0x3c851073, 0x570: 0x3c945073, 0x574: 0x3cd89073, 0x578: 0x3ca0d073,
    0x590: 0x3ce02573, 0x5b4: 0x3ce02573, 0x650: 0x3cb02573, 0x668: 0x7c559073,
}
DMA = {
    0x3bc: 0x00d6002b, 0x3c4: 0x02b5002b, 0x3cc: 0x0407052b,
    0x3d4: 0x00d6002b, 0x3dc: 0x02b5002b, 0x3e4: 0x0407052b, 0x3e8: 0x082002ab,
    0x5e8: 0x00d6002b, 0x5fc: 0x02b5002b, 0x600: 0x0407052b, 0x608: 0x082002ab,
}


def sites(text):
    main, length = SYMBOLS["main"]
    start = main - ENTRY
    app = {start + 4*i: op for i, (op,) in enumerate(struct.iter_unpack("<I", text[start:start+length]))}
    csr = {i: op for i, op in app.items() if op & 127 == 0x73 and
           (960 <= op >> 20 < 1024 or op >> 20 == 1989)}
    dma = {i: op for i, op in app.items() if op & 127 == 0x2b}
    require(csr == CONTROL and dma == DMA, "unexpected main CSR or DMA instructions")
    markers = {}
    for offset, value in ((0x374, 0x51), (0x514, 0x52), (0x668, 0x53)):
        reg = (csr[offset] >> 15) & 31
        require(app[offset-4] == (value << 20 | reg << 7 | 0x13), "wrong observable immediate")
        markers[hex(value)] = ENTRY+offset
    # The pin also covers branches, pointer materialization and register setup.
    # Check the instructions named in the report independently at their PCs.
    for off, expected in ((0x384, 0x00052883), (0x638, 0x04b62023),
                          (0x2e0, 0x04a5a023), (0x2afc, 0x30a5a423)):
        require(struct.unpack_from("<I", text, off)[0] == expected, "wrong host access")
    # CSR entries contain PC, CSR number and funct3. DMA lists instruction PCs.
    return {"markers": markers, "dma": [ENTRY+i for i in dma],
            "csr": [[ENTRY+i, op >> 20, (op >> 12) & 7] for i, op in csr.items()],
            "descriptor_load": ENTRY+0x384, "completion_store": ENTRY+0x638,
            "layout_error_store": ENTRY+0x2e0, "tohost_store": ENTRY+0x2afc}


def inspect_image(data):
    require(len(data) >= 52 and data[:16] == b"\x7fELF\1\1\1" + bytes(9), "expected ELF32 LE")
    header = struct.unpack_from("<HHIIIII6H", data, 16)
    require(header[:5] == (2, 243, 1, ENTRY, 52) and header[6:11] == (4, 52, 32, 6, 40),
            "wrong RV32 entry, ABI or header")
    require(len(data) >= 52 + 6*32, "truncated program headers")
    digest = sha256()
    for index in range(6):
        ph = data[52+32*index:84+32*index]
        tag, off, vaddr, addr, n, mem, flags, align = struct.unpack("<8I", ph)
        if index >= len(LOADS):
            require(tag == (7, 0x6474e551, 0x70000003)[index-3] and off+n <= len(data),
                    "unexpected program header")
            if tag == 7:
                require((off, vaddr, addr, n, mem, flags, align) ==
                        (0x3e48, 0x80002e48, 0x80002e48, 0, 8, 4, 4), "wrong TLS")
            if tag == 0x6474e551:
                require(flags == 6 and n == mem == 0, "unexpected stack flags")
            continue
        require(addr + mem <= HOST[0] or addr >= HOST[1], "load overlaps host image")
        require(tag == 1 and vaddr == addr and n == mem and align == 4096 and
                (off, addr, mem, flags) == LOADS[index] and off+n <= len(data), "wrong PT_LOAD layout")
        digest.update(ph)
        digest.update(data[off:off+n])
    require(digest.hexdigest() == LOAD_SHA256, "PT_LOAD content drift")
    sym = symbols(data, header[5], header[11], header[12])
    return {"elf_sha256": sha256(data).hexdigest(), "load_sha256": LOAD_SHA256,
            "entry": ENTRY, "host": list(HOST), "loads": [list(row) for row in LOADS],
            "runtime": reservation(sym), "tohost": sym["tohost"], "fromhost": sym["fromhost"],
            "sites": sites(data[LOADS[0][0]:LOADS[1][0]])}


def verify(elf: Path, paired: Path | None = None):
    data = elf.read_bytes()
    if paired is not None:
        require(data == paired.read_bytes(), "paired ELFs differ")
    return inspect_image(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--paired", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.elf, args.paired), indent=2))
