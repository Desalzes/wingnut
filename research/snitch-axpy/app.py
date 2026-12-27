"""Build fixed-workload Snitch AXPY ELFs. Run inside the pinned Snitch build environment."""

import argparse
import hashlib
import itertools
import json
import re
from pathlib import Path
import struct
import subprocess

PIN = "8142c0f2da6b08dd60f2169d15fb4079a9f44a76"
CONFIG = "cfg/default.json"
SRC = "sw/kernels/blas/axpy/src"
PINS = {
    CONFIG: "40323b21011798199565b441bec9848c47ccbdf594b3c8c795a063fae6d09cc1",
    "Bender.lock": "1b428b39f2cb8245eb2ead955f023871b60e7d501a36c668aa536e1f29877560",
    f"{SRC}/axpy.h": "2bc82ba649bb75a4e46de2223f52cc7aac445d25c215acf14bfefe921468db35",
    f"{SRC}/args.h": "87a45f8016278dfab1729413f070a4088c6a7b4ffbeb8c4c12953cb426d6dbab",
}
N = 2560
TILES = (128, 256, 512)
KERNELS = ("fma", "opt")
BUFFERS = (1, 2)
X = [(2*i + 1) / 8192 for i in range(N)]
Y = [-(N - i) / 8192 for i in range(N)]
Z = [(8*i + 3 - 2*N) / 16384 for i in range(N)]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_source(src):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=src, text=True).strip()
    if head != PIN:
        raise ValueError(f"Unexpected Snitch revision {head}")
    for name, expected in PINS.items():
        if digest(src / name) != expected:
            raise ValueError(f"Unexpected file contents: {name}")
    subprocess.run(["git", "diff", "--exit-code", "--quiet", "HEAD", "--"], cwd=src, check=True)


def overlay(src, out, tile, kernel, buffers):
    if tile not in TILES or kernel not in KERNELS or buffers not in BUFFERS:
        raise ValueError("Unsupported variant")
    # Keep the upstream driver and both kernels. Adjust only the fixed switch.
    header = (src / SRC / "axpy.h").read_text()
    switch = "#define DOUBLE_BUFFER 1"
    if header.count(switch) != 1:
        raise ValueError("Missing or ambiguous buffering switch")
    (out / "axpy.h").write_text(header.replace(switch, f"#define DOUBLE_BUFFER {buffers-1}"))
    (out / "app.mk").write_text(f"""APP := axpy
axpy_BUILD_DIR := {out}
axpy_INCDIRS := $(SN_ROOT)/{SRC}
SRCS := $(axpy_BUILD_DIR)/main.cc
include $(SN_ROOT)/sw/kernels/common.mk
""")
    arrays = "".join(f"alignas(4096) double {name}[{N}] = {{{','.join(map(float.hex, values))}}};\n"
                     for name, values in (("x", X), ("y", Y)))
    (out / "main.cc").write_text(f"""#include "snrt.h"
#include "args.h"
static inline void axpy_{kernel}(uint32_t, double, double*, double*, double*) asm("axpy_{kernel}");
#include "axpy.h"
extern "C" {{
#if defined(JOB_ARGS_PRELOADED) || !defined(SNRT_SUPPORTS_SSR) || !defined(SNRT_SUPPORTS_FREP)
#error "Need argument DMA and both stream extensions"
#endif
extern const unsigned wingnut_buffers = DOUBLE_BUFFER + 1;
extern const double a = 1.5;
{arrays}alignas(4096) double z[{N}];
axpy_args_t args = {{{N}, a, x, y, z, {N//tile}, axpy_{kernel}}};
}}

int main() {{
    uint32_t stamp;
    asm volatile("csrr zero, barrier\\n.globl wingnut_start\\nwingnut_start: csrr %0, mcycle" : "=r"(stamp) :: "memory");
    axpy_job(&args);
    asm volatile(".globl wingnut_stop\\nwingnut_stop: csrr %0, mcycle" : "=r"(stamp) :: "memory");
    return 0;
}}
""")


def compile_app(src, out):
    command = ["make", "-j1", "axpy", "DEBUG=ON", f"CFG_OVERRIDE={CONFIG}",
               f"SN_APPS={out}", f"SN_RUNTIME_BUILDDIR={out.parent}/runtime"]
    with (out / "build.log").open("w") as log:
        subprocess.run(command, cwd=src, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    return command


def check_kernel(instructions, kernel):
    if instructions.count("fmadd.d") != 1:
        raise ValueError("Expected one fused operation in kernel body")
    if kernel == "opt":
        if (instructions.count("scfgwi") != 5 or instructions.count("frep.o") != 1
                or "csrsi\tssr" not in instructions or "csrci\tssr" not in instructions):
            raise ValueError("Missing SSR or FREP support")
    elif any(op in instructions for op in ("scfgwi", "frep.", "ssr")):
        raise ValueError("Unexpected streaming operation in baseline")


def inspect_elf(out, tile, kernel, buffers):
    from elftools.elf.elffile import ELFFile

    function = "axpy_" + kernel
    with (out / "axpy.elf").open("rb") as f:
        elf = ELFFile(f)
        if elf.elfclass != 32 or not elf.little_endian or elf["e_machine"] != "EM_RISCV":
            raise ValueError("Expected little-endian RV32")
        table = elf.get_section_by_name(".symtab")
        entries = {}
        names = ["x", "y", "z", "a", "args", "wingnut_buffers", "wingnut_start",
                 "wingnut_stop", "main", function]
        for name in names:
            hits = table.get_symbol_by_name(name) or []
            if len(hits) != 1:
                raise ValueError(f"Expected unique ELF symbol {name}")
            entries[name] = hits[0]
        pc = {name: sym["st_value"] for name, sym in entries.items()}

        def data(name, size=None, delta=0):
            sym = entries[name]
            section = elf.get_section(sym["st_shndx"])
            pos = pc[name] - section["sh_addr"] + delta
            return section.data()[pos:pos+(size or sym["st_size"])]

        # Verify the actual RV32 argument block including the dispatch address.
        args = struct.pack("<I4xdIIIII4x", N, 1.5, pc["x"], pc["y"], pc["z"],
                           N // tile, pc[function])
        if data("args") != args or data("wingnut_buffers") != struct.pack("<I", buffers):
            raise ValueError("Wrong job arguments or buffer count")
        if any(pc[k] % 4096 for k in "xyz") or entries["z"]["st_size"] != N*8:
            raise ValueError("Incorrect vector layout")
        for name, values in (("x", X), ("y", Y), ("a", [1.5])):
            if data(name) != struct.pack(f"<{len(values)}d", *values):
                raise ValueError(f"Unexpected fixture bytes for {name}")
        if not pc["main"] < pc["wingnut_start"] < pc["wingnut_stop"] < pc["main"] + entries["main"]["st_size"]:
            raise ValueError("Markers outside main or out of order")
        if int.from_bytes(data("wingnut_start", 4, -4), "little") != 0x7C202073:
            raise ValueError("Missing entry barrier")
        for name in ("wingnut_start", "wingnut_stop"):
            word = int.from_bytes(data(name, 4), "little")
            if word & ~0xF80 != 0xB0002073 or not word & 0xF80:
                raise ValueError(f"{name} is not a cycle read")
        end = pc[function] + entries[function]["st_size"]
    body = []
    with (out / "axpy.dump").open() as dump:
        for line in dump:
            match = re.match(r"^([0-9a-f]+):\s+[0-9a-f]+\s+(.*)", line)
            if match and pc[function] <= int(match[1], 16) < end:
                body.append(match[2])
    check_kernel("\n".join(body), kernel)
    return pc


def build(src, root, tile, kernel, buffers):
    out = root / f"t{tile}-{kernel}-b{buffers}"
    out.mkdir()
    overlay(src, out, tile, kernel, buffers)
    command = compile_app(src, out)
    symbols = inspect_elf(out, tile, kernel, buffers)
    flags = ("-O3", "-mabi=ilp32d", "+xssr", "+xfrep", "+xdma")
    if not any(all(flag in line.split() for flag in flags) and "main.cc -o" in line
               for line in (out / "build.log").read_text().splitlines()):
        raise ValueError("Expected compiler flags not found")
    files = ("main.cc", "axpy.h", "app.mk", "axpy.elf", "axpy.dump", "build.log",
             "../runtime/libsnRuntime.a")
    manifest = dict(snitch=PIN, source_sha256=PINS, command=command, n=N, tile=tile,
                    kernel=kernel, buffers=buffers, symbols=symbols,
                    sha256={name: digest(out / name) for name in files})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(out / "axpy.elf", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tile", type=int, choices=TILES)
    parser.add_argument("--kernel", choices=KERNELS)
    parser.add_argument("--buffers", type=int, choices=BUFFERS)
    args = parser.parse_args()
    src, root = args.source.resolve(), args.out.resolve()
    if root.is_relative_to(src) or not all(re.fullmatch(r"[A-Za-z0-9_./+-]+", str(p)) for p in (src, root)):
        parser.error("Use simple paths and a fresh output directory outside Snitch")
    check_source(src)
    root.mkdir(parents=True, exist_ok=False)
    for case in itertools.product([args.tile] if args.tile else TILES,
                                  [args.kernel] if args.kernel else KERNELS,
                                  [args.buffers] if args.buffers else BUFFERS):
        build(src, root, *case)
    check_source(src)


if __name__ == "__main__":
    main()
