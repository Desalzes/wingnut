"""Install and inspect the EXP-071 completed-ID waits in a fresh external lab."""

import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct


APP = Path("snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream")
SOURCE_SHA256 = "3204943a98d263887f3a9b6d20d6d79f93e9d576e7813ebebe2c7a4b71df4118"


def install(work: Path) -> Path:
    app = work.resolve(strict=True) / APP
    source = app / "wingnut-stream.c"
    if app.resolve(strict=True) != app or source.is_symlink() or not source.is_file():
        raise ValueError("expected a regular external wingnut-stream.c")
    if source.stat().st_nlink != 1 or {p.name for p in app.iterdir()} != {
        "Makefile", "wingnut-stream.c", "control.h", "pack.h"
    }:
        raise ValueError("expected the freshly installed EXP-070 application")
    data = source.read_bytes()
    old = b"snrt_dma_wait_all();"
    if sha256(data).hexdigest() != SOURCE_SHA256 or data.count(old) != 2:
        raise ValueError("unexpected EXP-070 source or already installed")
    # DMSTATI t0, 0 reads channel zero's completed ID. Only the read repeats.
    for expected in (3, 4):
        wait = (
            f'asm volatile("li t1, {expected}\\n\\t"\n'
            '                     "1: .word 0x080002ab\\n\\t"\n'
            '                     "bne t0, t1, 1b" ::: "t0", "t1", "memory");'
        )
        data = data.replace(old, wait.encode("ascii"), 1)
    source.write_bytes(data)
    return source


def _reference():
    # The prior parser embeds the old image. Reuse only its compatible pieces.
    path = Path(__file__).resolve().parents[1] / "snax-stream/sw/verify_elf.py"
    if sha256(path.read_bytes()).hexdigest() != "6f041ec88a425a2c33bb9a3541dacea7ff03c87e7f0cb721d54cb5f0d940736a":
        raise ValueError("EXP-070 ELF reader changed")
    spec = importlib.util.spec_from_file_location("exp070_elf", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prior = _reference()
ENTRY = prior.ENTRY
require = prior.require
LOAD_SHA256 = "77bebd85822186d25616452299b94035b1e6bd16c3623ac3396ad2c413ea4693"
LOADS = ((0x1000, ENTRY, 0x2b20, 5), (0x3b20, ENTRY+0x2b20, 0x2ac, 4), prior.LOADS[2])
SYMBOLS = dict(prior.SYMBOLS, main=(ENTRY+0x1e0, 1176), snrt_main=(ENTRY+0x2710, 1040))
WAITS = ((0x3ec, 3), (0x610, 4))
DMSTATI = 0x080002ab


def _shift(offset):
    # Each new wait adds one instruction before the old status-read position.
    return offset + 4 * ((offset >= 0x3e8) + (offset >= 0x608))


CONTROL = {_shift(pc): word for pc, word in prior.CONTROL.items()}
DMA = {_shift(pc): DMSTATI if pc in (0x3e8, 0x608) else word for pc, word in prior.DMA.items()}


def _wait(app, pc, expected):
    require(app[pc-4] == (expected << 20 | 6 << 7 | 0x13), "wrong completed-ID operand")
    require(app[pc] == DMSTATI, "wrong DMSTATI selector or destination")
    branch = app[pc+4]
    require(branch & 0x01fff07f == (6 << 20 | 5 << 15 | 1 << 12 | 0x63),
            "expected dependent bne t0, t1")
    # Sign-extend the B-type displacement and require a back edge to DMSTATI.
    delta = (-(branch >> 31) << 12 | (branch >> 7 & 1) << 11 |
             (branch >> 25 & 63) << 5 | (branch >> 8 & 15) << 1)
    require(pc + 4 + delta == pc, "wrong wait branch target")
    require((app[pc+8], app[pc+12]) == (0x0330000f, 0x7c202073), "missing exit fence or barrier")
    return {"setup": ENTRY+pc-4, "poll": ENTRY+pc, "branch": ENTRY+pc+4, "exit": ENTRY+pc+8,
            "expected": expected}


def _sites(text):
    main, length = SYMBOLS["main"]
    start = main - ENTRY
    app = {i: struct.unpack_from("<I", text, i)[0] for i in range(start, start+length, 4)}
    waits = [_wait(app, pc, value) for pc, value in WAITS]
    dma = {i: op for i, op in app.items() if op & 127 == 0x2b}
    csr = {i: op for i, op in app.items() if op & 127 == 0x73 and
           (960 <= op >> 20 < 1024 or op >> 20 == 1989)}
    require(dma == DMA and csr == CONTROL, "unexpected main DMA or CSR instruction")
    markers = {}
    for pc, value in ((0x374, 0x51), (0x518, 0x52), (0x670, 0x53)):
        reg = (csr[pc] >> 15) & 31
        require(app[pc-4] == (value << 20 | reg << 7 | 0x13), "wrong marker immediate")
        markers[hex(value)] = ENTRY+pc
    for off, word in ((0x384, 0x00052883), (0x640, 0x04b62023),
                      (0x2e0, 0x04a5a023), (0x2b04, 0x30a5a023)):
        require(struct.unpack_from("<I", text, off)[0] == word, "wrong host access")
    return {"markers": markers, "waits": waits, "dma": [ENTRY+i for i in dma],
            "csr": [[ENTRY+i, op >> 20, (op >> 12) & 7] for i, op in csr.items()],
            "descriptor_load": ENTRY+0x384, "completion_store": ENTRY+0x640,
            "layout_error_store": ENTRY+0x2e0, "tohost_store": ENTRY+0x2b04}


def _symbols(data, shoff):
    # FESVR uses the named symbol and string tables outside the load image.
    require(shoff >= 0x3e8c and shoff + 18*40 == len(data), "invalid section table")
    sections = list(struct.iter_unpack("<10I", data[shoff:]))

    def body(index, kind):
        _, tag, _, _, start, size, *_ = sections[index]
        require(tag == kind and start + size <= shoff, "invalid ELF table")
        return data[start:start+size]

    def name(table, off):
        end = table.find(b"\0", off)
        require(end >= 0, "invalid ELF name")
        return table[off:end].decode("ascii")

    labels = body(16, 3)
    names = [name(labels, row[0]) for row in sections]
    require(names[15:] == [".symtab", ".shstrtab", ".strtab"] and len(set(names)) == 18,
            "changed or duplicate section name")
    records, strings = body(15, 2), body(17, 3)
    require(sections[15][6] == 17 and sections[15][9] == 16 and len(records) % 16 == 0,
            "wrong ELF32 symbol layout")
    by_section = {1: ("main", "_start", "snrt_main"), 3: ("tohost", "fromhost"),
                  4: ("__tdata_start", "__tdata_end"), 5: ("__tbss_start", "__tbss_end", "_cls_ptr"),
                  7: ("__cdata_start", "__cdata_end"), 8: ("__cbss_start", "__cbss_end", "_cls"),
                  11: ("job_error", "invalid"), 12: ("_edram",)}
    found = {}
    for off, addr, size, info, vis, section in struct.iter_unpack("<IIIBBH", records):
        key = name(strings, off)
        if key in SYMBOLS:
            kind = {"job_error": 1, "invalid": 1, "_cls_ptr": 0x16, "_cls": 0x11,
                    "main": 0x12, "snrt_main": 0x12}.get(key, 0x10)
            require(key not in found and (addr, size) == SYMBOLS[key] and info == kind and
                    vis == 0 and key in by_section.get(section, ()),
                    f"changed or duplicate symbol {key}")
            found[key] = [addr, size]
    require(found.keys() == SYMBOLS.keys(), "missing reviewed symbol")
    return found


def _inspect(data):
    require(len(data) >= 52 + 6*32 and data[:16] == b"\x7fELF\1\1\1" + bytes(9), "expected ELF32 LE")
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
    require(struct.unpack_from("<8I", data, 148) == (7, 0x3e48, ENTRY+0x2e48, ENTRY+0x2e48, 0, 8, 4, 4),
            "wrong TLS layout")
    require(struct.unpack_from("<8I", data, 180) == (0x6474e551, 0, 0, 0, 0, 0, 6, 0),
            "wrong stack layout")
    require(struct.unpack_from("<8I", data, 212) == (0x70000003, 0x3f6e, 0, 0, 102, 102, 4, 1),
            "wrong attributes header")
    sites = _sites(data[LOADS[0][0]:LOADS[1][0]])
    require(digest.hexdigest() == LOAD_SHA256, "PT_LOAD content drift")
    symbols = _symbols(data, header[5])
    addresses = {key: value[0] for key, value in symbols.items()}
    return {"elf_sha256": sha256(data).hexdigest(), "load_sha256": LOAD_SHA256,
            "entry": ENTRY, "host": list(prior.HOST), "loads": [list(row) for row in LOADS],
            "runtime": prior.reservation(addresses), "symbols": symbols, "sites": sites,
            "tohost": addresses["tohost"], "fromhost": addresses["fromhost"]}


def verify(elf: Path) -> dict:
    """Verify the registered load image and static sites. No execution claims."""
    return _inspect(elf.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "verify"])
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        print(install(args.path) if args.action == "install" else json.dumps(verify(args.path), indent=2))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
