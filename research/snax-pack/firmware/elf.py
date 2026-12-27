"""Check the EXP-073 RV32 ELF and report static sites, never dynamic counts.

The digest covers the three PT_LOAD headers and contents in order. FESVR's
symbol tables are checked separately. All site addresses in verify() are
absolute. Confirm actual issue, observations and commits in the raw logs.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct


ENTRY = 0x80000000
LOAD_SHA256 = "20521eab75859846ace3ffb683b9ee65ab92c244575bf6dec9fe232f97df637b"
LOADS = ((0x1000, ENTRY, 0x2d38, 5), (0x3d38, ENTRY+0x2d38, 0x2ac, 4),
         (0x4000, ENTRY+0x3000, 0x98, 6))
# Section, st_info, absolute address, byte size. _cls_ptr is TLS-relative.
SYMBOLS = {
    "_start": (1, 16, ENTRY, 0), "main": (1, 18, ENTRY+0x1e0, 1712),
    "snrt_main": (1, 18, ENTRY+0x2928, 1040),
    "tohost": (3, 16, ENTRY+0x3000, 0), "fromhost": (3, 16, ENTRY+0x3040, 0),
    "__tdata_start": (4, 16, ENTRY+0x3048, 0), "__tdata_end": (4, 16, ENTRY+0x3048, 0),
    "__tbss_start": (5, 16, ENTRY+0x3048, 0), "__tbss_end": (5, 16, ENTRY+0x3050, 0),
    "_cls_ptr": (5, 22, 0, 4), "_cls": (8, 17, ENTRY+0x3050, 16),
    "__cdata_start": (7, 16, ENTRY+0x3050, 0), "__cdata_end": (7, 16, ENTRY+0x3050, 0),
    "__cbss_start": (8, 16, ENTRY+0x3050, 0), "__cbss_end": (8, 16, ENTRY+0x3060, 0),
    "shared_mode": (11, 1, ENTRY+0x3070, 4), "job_error": (11, 1, ENTRY+0x3074, 4),
    "stripe_error": (11, 1, ENTRY+0x3078, 8), "invalid": (11, 1, ENTRY+0x3080, 8),
    "_edram": (12, 16, ENTRY+0x3098, 0),
}
WAITS = ((0x43c, 3), (0x768, 4))
MARKERS = (0x3c4, 0x700, 0x888)
BARRIERS = (0x26c, 0x2b0, 0x2d4, 0x394, 0x3a0, 0x3a8, 0x3cc, 0x3ec,
            0x448, 0x460, 0x6e0, 0x720, 0x774)
DMA = {
    0x40c: 0x00d6002b, 0x414: 0x02b5002b, 0x41c: 0x0407052b,
    0x424: 0x00d6002b, 0x42c: 0x02b5002b, 0x434: 0x0407052b, 0x43c: 0x080002ab,
    0x744: 0x00d6002b, 0x758: 0x02b5002b, 0x75c: 0x0407052b, 0x768: 0x080002ab,
}
CONTROL = {
    0x3c4: 0x7c551073, 0x6cc: 0x3d002573, 0x700: 0x7c551073, 0x704: 0x3ce025f3,
    0x710: 0x3cb025f3, 0x7a4: 0x3cf0d073, 0x7b4: 0x3d002573, 0x7f0: 0x3c051073,
    0x7fc: 0x3c105073, 0x800: 0x3c245073, 0x804: 0x3c359073, 0x810: 0x3c445073,
    0x814: 0x3c551073, 0x820: 0x3c605073, 0x824: 0x3c745073, 0x828: 0x3c861073,
    0x82c: 0x3c945073, 0x830: 0x3cd0d073, 0x834: 0x3ca0d073, 0x83c: 0x3ce02573,
    0x870: 0x3cb02573, 0x888: 0x7c559073,
}


def require(ok, what):
    if not ok:
        raise ValueError(what)


def symbols(data, start):
    require(start >= 0x41e0 and start + 18*40 == len(data), "invalid section table")
    sections = list(struct.iter_unpack("<10I", data[start:]))

    def body(index, expected):
        _, kind, _, _, offset, size, *_ = sections[index]
        require(kind == expected and offset + size <= start, "invalid ELF table")
        return data[offset:offset+size]

    def name(table, pos):
        end = table.find(b"\0", pos)
        require(end >= 0, "invalid ELF string")
        return table[pos:end].decode("ascii")

    labels = body(16, 3)
    names = [name(labels, row[0]) for row in sections]
    require(names[15:] == [".symtab", ".shstrtab", ".strtab"] and len(set(names)) == 18,
            "changed or duplicate section name")
    records, strings = body(15, 2), body(17, 3)
    require(sections[15][6] == 17 and sections[15][9] == 16 and len(records) % 16 == 0,
            "wrong symbol layout")
    found = {}
    for offset, addr, size, info, vis, index in struct.iter_unpack("<IIIBBH", records):
        key = name(strings, offset)
        if key in SYMBOLS:
            require(key not in found and vis == 0 and (index, info, addr, size) == SYMBOLS[key],
                    "changed or duplicate symbol " + key)
            found[key] = [addr, size]
    require(found.keys() == SYMBOLS.keys(), "missing symbol")
    return found


def stripe(code):
    # Inspect both unrolled bodies. s3 holds X or W+128, s2 holds the group
    # base minus 256, s4 holds the mask base minus 12 before the row step.
    def accesses(start, end):
        for pc in range(start, end, 4):
            op = code[pc]
            kind = op & 127
            if kind in (3, 35):
                off = (op >> 25) * 32 + (op >> (7 if kind == 35 else 20) & 31)
                yield pc, (kind, op >> 12 & 7, op >> 15 & 31, off - 4096 * (off >= 2048))

    header = dict(accesses(0x4d0, 0x520))
    body = dict(accesses(0x520, 0x68c))
    require(list(header.values()) == [item for j in range(4) for item in
            [(3, 2, 19, j*4), (35, 2, 18, 256+j*264), (35, 2, 18, 260+j*264)]],
            "X load or header stride")
    require([x for x in body.values() if x[0] == 3] == [(3, 2, 19, 64*i-128) for i in range(4)]
            and sorted(x for x in body.values() if x[0] == 35) ==
            [(35, 0, 20, 12+j*264+i) for j in range(4) for i in range(4)], "W or mask stride")
    # 16*hart, two stripes 32 groups apart, four quartets per stripe, 64
    # four-row iterations per quartet. The last s2 tested is 252.
    loops = {0x47c: 0x00479f13, 0x490: 0x0fc00593, 0x4b8: 0x02000393, 0x4c0: 0x010f0f13,
             0x518: 0xffc00913, 0x52c: 0x00490913, 0x688: 0x10098993, 0x68c: 0xe8b96ae3,
             0x690: 0x00448493, 0x694: 0x42040413, 0x698: 0x004f8f93, 0x69c: 0xe3e4eae3,
             0x6a0: 0x020e0f13, 0x6a8: 0x02030313, 0x6ac: 0xe07e68e3}
    require(all(code[pc] == word for pc, word in loops.items()), "stripe bounds")
    sites, counts = {}, {}
    for key, region, op, times in (("w", body, 3, 1024), ("x", header, 3, 16),
                                   ("header", header, 35, 16), ("mask", body, 35, 1024)):
        sites[key] = [ENTRY+i for i, item in region.items() if item[0] == op]
        counts[key] = len(sites[key]) * times
    return dict(pcs=sites, expected_both_harts=counts)


def inspect_sites(text):
    code = {4*i: op for i, (op,) in enumerate(struct.iter_unpack("<I", text))}
    main = {i: code[i] for i in range(0x1e0, 0x890, 4)}
    dma = {i: op for i, op in main.items() if op & 127 == 0x2b}
    csr = {i: op for i, op in main.items() if op & 127 == 0x73 and
           (960 <= op >> 20 < 1024 or op >> 20 == 1989)}
    require(dma == DMA and csr == CONTROL, "DMA or CSR sites")
    require(tuple(i for i, op in main.items() if op == 0x7c202073) == BARRIERS
            and all(code[i-4] == 0x0330000f for i in BARRIERS), "fenced barriers")
    waits = []
    for pc, expected in WAITS:
        require(code[pc-4] == expected << 20 | 0x313 and code[pc+4] == 0xfe629ee3
                and pc+12 in BARRIERS, "DMSTATI operand, branch or fence")
        waits.append(dict(setup=ENTRY+pc-4, poll=ENTRY+pc, branch=ENTRY+pc+4,
                          exit=ENTRY+pc+8, expected=expected))
    # DMCPYI lengths 16384, 256, and 1 << 11. Tile transfer bounds 2112, 256.
    transfers = {0x418: 0x00004737, 0x430: 0x10000713, 0x750: 0x00100713, 0x754: 0x00b71713,
                 0x7e8: 0x000015b7, 0x7f8: 0x84058593, 0x808: 0x10000613}
    require(all(code[pc] == word for pc, word in transfers.items()), "transfer count")
    # The status loop retries on 1 only. 7 and 3 select the shared error
    # mapping at 0x6bc. The tile must report mode 1 and accepted (9 or 11).
    status = {0x6d0: 0x0c050a63, 0x7b0: 0x00100613, 0x7b8: 0x00c51a63,
              0x7c4: 0xfe0598e3, 0x7cc: 0x00700593, 0x7d0: 0x00b50663,
              0x7d4: 0x00300593, 0x7d8: 0x08b51463, 0x7dc: 0xffd50513,
              0x838: 0x00900613, 0x840: 0xffd57693, 0x844: 0x02c69263}
    require(all(code[pc] == word for pc, word in status.items()), "status branch")
    controls = {0x3bc: 0x05100513, 0x6fc: 0x05200513, 0x884: 0x05300593,
                0x300: 0x04a5a023, 0x3d0: 0x0005a503, 0x798: 0x04b62023, 0x2d1c: 0x2ea5a423}
    require(all(code[pc] == word for pc, word in controls.items()), "marker or host access")
    flags = {0x3ac: 0x00082383, 0x3dc: 0x00a82023, 0x3e4: 0x00b82223, 0x3f0: 0x00082383,
             0x458: 0x0008a423, 0x6d8: 0x00a8a423, 0x6e8: 0x00882503, 0x6ec: 0x00c82583,
             0x718: 0x00a82223, 0x724: 0x00482503}
    require(all(code[pc] == word for pc, word in flags.items()), "shared flags")
    require(code[0x1e0] == 0xfc010113 and code[0x2928] == 0xfe010113, "stack frames")
    return dict(markers={hex(i): ENTRY+pc for i, pc in enumerate(MARKERS, 0x51)},
                waits=waits, dma=[ENTRY+i for i in dma], stripe=stripe(code),
                csr=[[ENTRY+i, op >> 20, op >> 12 & 7] for i, op in csr.items()],
                flags=[[ENTRY+i, word] for i, word in flags.items()],
                barriers=[ENTRY+i for i in BARRIERS], descriptor_load=ENTRY+0x3d0,
                completion_store=ENTRY+0x798, layout_error_store=ENTRY+0x300,
                tohost_store=ENTRY+0x2d1c)


def inspect(data):
    require(len(data) >= 244 and data[:16] == b"\x7fELF\1\1\1" + bytes(9), "expected ELF32 LE")
    header = struct.unpack_from("<HHIIIII6H", data, 16)
    require(header[:5] == (2, 243, 1, ENTRY, 52) and header[6:] == (4, 52, 32, 6, 40, 18, 16),
            "wrong RV32 entry, ABI or header")
    digest = sha256()
    for i, (start, addr, size, flags) in enumerate(LOADS):
        ph = data[52+32*i:84+32*i]
        require(struct.unpack("<8I", ph) == (1, start, addr, addr, size, size, flags, 4096)
                and start+size <= len(data), "wrong PT_LOAD layout")
        digest.update(ph)
        digest.update(data[start:start+size])
    require(struct.unpack_from("<8I", data, 148) == (7, 0x4048, ENTRY+0x3048, ENTRY+0x3048, 0, 8, 4, 4),
            "wrong TLS layout")
    require(struct.unpack_from("<8I", data, 180) == (0x6474e551, 0, 0, 0, 0, 0, 6, 0)
            and struct.unpack_from("<8I", data, 212) == (0x70000003, 0x417a, 0, 0, 102, 102, 4, 1),
            "wrong stack or attributes layout")
    sites = inspect_sites(data[0x1000:0x3d38])
    require(digest.hexdigest() == LOAD_SHA256, "PT_LOAD content drift")
    sym = symbols(data, header[5])
    # Pinned CRT reserves 16 CLS bytes, 8 spare bytes, 8 TLS bytes per
    # hart and staggered 1024-byte stacks. Main uses 64 bytes atop 32 in SNRT.
    cls = 0x10020000 - sym["_cls"][1]
    slots = []
    for hart in (0, 1):
        tp = cls - 8 - hart*(1024+8) - 8
        require(0x10008b00 <= tp-1024, "scratch overlaps stack")
        slots.append(dict(hart=hart, stack=[tp-1024, tp], tls=[tp, tp+8], main_sp=tp-96))
    runtime = dict(scratch=[0x10000000, 0x10008b00], cls=[cls, 0x10020000], harts=slots)
    return dict(elf_sha256=sha256(data).hexdigest(), load_sha256=LOAD_SHA256, entry=ENTRY,
                host=[0x81000000, 0x81006800], loads=[list(row) for row in LOADS],
                symbols=sym, sites=sites, runtime=runtime,
                tohost=sym["tohost"][0], fromhost=sym["fromhost"][0])


def verify(elf: Path) -> dict:
    return inspect(elf.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    print(json.dumps(verify(parser.parse_args().elf), indent=2, sort_keys=True))
