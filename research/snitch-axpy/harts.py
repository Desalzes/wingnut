"""Check the pinned Snitch DASM format and the executed AXPY job on nine harts."""

from collections import Counter
import json
from pathlib import Path
import re
import struct

import app

# Trace only observed events. A silent cycle need not be a stall. The pinned
# simulator has a 1 ns clock and starts its tracer counter at 3 ns.
PS = 1000
BARRIER = 0x7C202073
ENABLE, DISABLE = 0x7C00E073, 0x7C00F073


def schema(source, fields, capture):
    # Restrict the grammar to the tracer's data fields. No expression evaluation.
    pattern = "{'source': '" + source + "', "
    for field in fields.split():
        kind = "'[A-Za-z0-9_]+'" if field.endswith("_select") else "0x[0-9a-f]+"
        if field in capture.split():
            kind = f"(?P<{field}>{kind})"
        pattern += f"'{field}': {kind}, "
    return re.compile((pattern + "}\n").encode())


CORE = schema("SrcSnitch", """
    stall exception rs1 rs2 rd is_load is_store is_branch pc_d opa opb opa_select
    opb_select opc_select write_rd csr_addr writeback gpr_rdata_1 ls_size ld_result_32
    lsu_rd retire_load alu_result ls_amo retire_acc acc_pid acc_pdata_32 fpu_offload is_seq_insn
""", "stall exception pc_d opa opb writeback fpu_offload is_seq_insn")
FPU = schema("SrcFpu", """
    acc_q_hs fpu_out_hs lsu_q_hs op_in rs1 rs2 rs3 rd op_sel_0 op_sel_1 op_sel_2
    src_fmt dst_fmt int_fmt acc_qdata_0 acc_qdata_1 acc_qdata_2 op_0 op_1 op_2
    use_fpu fpu_in_rd fpu_in_acc ls_size is_load is_store lsu_qaddr lsu_rd
    fpu_out_acc fpr_waddr fpr_wdata fpr_we
""", "acc_q_hs op_in op_0 op_1 op_2 use_fpu")
SEQ = schema("SrcFpuSeq", "cbuf_push max_inst max_iter stg_max stg_mask",
             "cbuf_push max_inst max_iter stg_max stg_mask")
PREFIX = re.compile(rb" *(\d+) +(\d+) +3 0x([0-9a-f]{8}|z{8}) DASM\(([0-9a-fz]+)\) #; ")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load_job(run, directory):
    from elftools.elf.elffile import ELFFile

    m = json.loads((directory / "manifest.json").read_text())
    request = json.loads((run / "request.json").read_text())
    require(m["snitch"] == app.PIN and m["source_sha256"] == app.PINS
            and m["n"] == app.N and m["tile"] in app.TILES and m["kernel"] in app.KERNELS
            and m["buffers"] in app.BUFFERS, "unexpected build settings")
    for name in ("axpy.elf", "axpy.dump"):
        require(app.digest(directory / name) == m["sha256"][name], f"changed {name}")
    require(m["sha256"]["axpy.elf"] == request["elf_sha256"], "wrong executable")
    symbols = app.inspect_elf(directory, m["tile"], m["kernel"], m["buffers"])
    require(symbols == m["symbols"], "ELF symbols differ from manifest")
    with (directory / "axpy.elf").open("rb") as f:
        section = ELFFile(f).get_section_by_name(".text")
        code = {section["sh_addr"] + 4*i: word for i, (word,) in
                enumerate(struct.iter_unpack("<I", section.data()))}
    return m, code


def events(lines, start, stop):
    # Outside the timed interval look only for the entry barrier and markers.
    markers = tuple(f" 0x{pc:08x} DASM(".encode() for pc in (start - 4, start, stop))
    active = finished = False
    previous = -1
    seen = set()
    next_pc = start - 4
    for raw in lines:
        if not active and not any(key in raw for key in markers):
            continue
        header = PREFIX.match(raw)
        require(header, "bad trace header")
        time, cycle, address, bits = header.groups()
        time, cycle = int(time), int(cycle)
        require(time == PS * (cycle + 3) and time >= previous, "invalid clock")
        if time != previous:
            seen.clear()
        previous = time
        if address == b"zzzzzzzz":
            fmt = SEQ if bits == b"z"*16 else FPU
            require(len(bits) == 16, "bad FPU instruction")
            pc = None
        else:
            fmt, pc = CORE, int(address, 16)
            require(len(bits) == 8, "bad core instruction")
        require(fmt not in seen, "duplicate source within one clock")
        seen.add(fmt)
        fields = fmt.fullmatch(raw, header.end())
        require(fields, "malformed event")
        word = None if fmt is SEQ else int(bits, 16)
        if fmt is CORE:
            # A stalled frontend can show a zero word with its exception
            # bit set. Like gen_trace.py, reject exceptions only on issue.
            if fields["stall"] == b"0x1":
                continue
            require(fields["exception"] == b"0x0", "core exception")
            require(fields["stall"] == b"0x0" and not finished and pc == next_pc,
                    "missing or duplicate instruction")
            next_pc = int(fields["pc_d"], 16)
            if not active:
                require(word == BARRIER and next_pc == start, "missing entry barrier")
                active = True
            if pc == stop:
                active, finished = False, True
        yield time, pc, word, fields
    require(finished, "missing job markers")


def f64(value):
    return struct.unpack("<Q", struct.pack("<d", value))[0]


def phases(tiles, buffers, dma):
    if not dma:
        return ["compute"] * tiles
    if buffers == 1:
        return ["dma_in", "dma_out"] * tiles
    # The DMA hart loads tile i before writing tile i-2, including fill/drain.
    return [kind for i in range(tiles+2) for kind, valid in
            (("dma_in", i < tiles), ("dma_out", i >= 2)) if valid]


def stream_layout(x0, tile, buffers):
    """Reconstruct the three-vector tile offsets from the pinned driver."""
    base = 0x10000000
    require(x0 >= base and (x0-base) % 192 == 0, "misaligned first stream")
    pos = x0 - base
    addresses = []
    for shift in (0, 64, 128)*buffers:
        start = ((pos + 191)//192)*192 + shift
        addresses.append(base + start)
        pos = start + tile*8
    require(pos <= 128*1024, "stream outside TCDM")
    return addresses


def analyze_hart(lines, hart, m, code):
    syms = m["symbols"]
    start, stop = syms["wingnut_start"], syms["wingnut_stop"]
    kernel = syms["axpy_" + m["kernel"]]
    dma = hart == 8
    streamed = m["kernel"] == "opt" and not dma
    tile = m["tile"]
    tiles, each = app.N // tile, tile // 8
    expected = phases(tiles, m["buffers"], dma)
    counts = Counter()
    phase = None
    entry = last_barrier = begin = end = None
    enabled = False
    issued_fma = None
    layout = []
    for time, pc, word, fields in events(lines, start, stop):
        if fields.re is SEQ:
            require(streamed and phase == "compute" and tuple(int(x, 16) for x in fields.groups())
                    == (1, 0, each-1, 0, 0), "wrong sequencer configuration")
            counts["sequence"] += 1
            continue
        if fields.re is FPU:
            require(int(fields["op_in"], 16) == word, "wrong FPU opcode")
            if fields["acc_q_hs"] == b"0x1" and word in (ENABLE, DISABLE):
                counts["enabled_fpu" if word == ENABLE else "disabled_fpu"] += 1
            if fields["acc_q_hs"] == b"0x1" and word & 0x600007F == 0x2000043:
                index = hart + 8*counts["fpu_fmas"]
                require(word == issued_fma and phase == "compute" and index < app.N
                        and fields["use_fpu"] == b"0x1"
                        and tuple(int(fields[k], 16) for k in ("op_0", "op_1", "op_2"))
                        == (f64(1.5), f64(app.X[index]), f64(app.Y[index])), "wrong FMA operands")
                counts["fpu_fmas"] += 1
            continue
        require(code.get(pc) == word, "core event disagrees with ELF")
        if word == BARRIER:
            if pc == start - 4:
                entry = time
            else:
                counts["barriers"] += 1
                last_barrier = time
        if pc == kernel:
            require(phase == "compute", "unexpected kernel invocation")
            counts["kernel_calls"] += 1
        if word & ~0xF80 == 0xF1402073:
            require(int(fields["writeback"], 16) == hart, "hart ID mismatch")
            counts["hart_reads"] += 1
        if word & ~0xF80 == 0xB0002073:
            require(int(fields["opb"], 16) == int(fields["writeback"], 16) == time//PS - 4,
                    "inconsistent mcycle read")
            if pc == start:
                require(begin is None, "duplicate start")
                begin = time
            elif pc == stop:
                end = time
            elif phase is None:
                require(counts["windows"] < len(expected), "extra phase")
                phase = expected[counts["windows"]]
                opened = time
                transfers = 0
            else:
                require(transfers == {"compute": 0, "dma_in": 2, "dma_out": 1}[phase],
                        "wrong DMA phase")
                counts[phase+"_cycles"] += (time - opened)//PS
                counts["windows"] += 1
                if not dma:
                    k = counts["windows"]
                    require(counts["kernel_calls"] == k and counts["fpu_fmas"] == k*each
                            and counts["fmadd_issued"] == (k if streamed else k*each),
                            "incomplete FMA tile")
                    if streamed:
                        require(not enabled and counts["sequence"] == counts["frep"] == k
                                and counts["ssr_setup"] == 5*k and counts["ssr_disable"] == k,
                                "incomplete streaming tile")
                phase = None
        if word & 0xFE00707F == 0x0600002B:  # dmcpy
            require(dma and int(fields["opa"], 16) == (8*tile if phase else 40), "wrong DMA size")
            if phase:
                transfers += 1
            else:
                counts["arg_dma"] += 1
        if word & 0x707F == 0x202B:  # scfgwi
            pos = counts["ssr_setup"] % 5
            require(streamed and phase == "compute" and not enabled
                    and word >> 20 == (0x5F, 0xDF, 0x300, 0x301, 0x382)[pos], "wrong SSR setup")
            operand = int(fields["opa"], 16)
            if pos < 2:
                require(operand == (each - 1, 64)[pos], "wrong SSR bound or stride")
            else:
                if not layout:
                    layout = stream_layout(operand - 8*hart, tile, m["buffers"])
                slot = 3*(counts["windows"] % m["buffers"]) + pos - 2
                require(operand == layout[slot] + 8*hart, "wrong stream address")
            counts["ssr_setup"] += 1
        if word in (ENABLE, DISABLE):
            require(streamed and phase == "compute" and enabled == (word == DISABLE),
                    "unexpected SSR toggle")
            enabled = not enabled
            counts["ssr_enable" if enabled else "ssr_disable"] += 1
        if word & 0x7F == 0x0B:
            require(enabled and fields["is_seq_insn"] == b"0x1"
                    and int(fields["opa"], 16) == each - 1, "wrong FREP operand")
            counts["frep"] += 1
        if word & 0x600007F == 0x2000043:
            require(phase == "compute" and fields["fpu_offload"] == b"0x1" and enabled == streamed,
                    "unexpected fused instruction")
            issued_fma = word
            counts["fmadd_issued"] += 1
    calls = 0 if dma else tiles
    bursts = tiles if streamed else 0
    totals = dict(kernel_calls=calls, frep=bursts, sequence=bursts, ssr_setup=5*bursts,
                  ssr_enable=bursts, ssr_disable=bursts, enabled_fpu=bursts, disabled_fpu=bursts,
                  fmadd_issued=calls if streamed else calls*each,
                  fpu_fmas=calls*each, windows=len(expected), arg_dma=int(dma),
                  barriers=1+(tiles+2 if m["buffers"] == 2 else 3*tiles))
    for key, count in totals.items():
        require(counts[key] == count, f"{key}: expected {count}, got {counts[key]}")
    require(None not in (entry, begin, last_barrier, end), "missing job boundary")
    require(counts["hart_reads"] and not enabled and phase is None and entry < begin < last_barrier < end,
            "incomplete job")
    return dict(hart=hart, start_ps=begin, stop_ps=end, cycles=(end-begin)//PS,
                ssr_layout=layout, entry_barrier_ps=entry, final_barrier_ps=last_barrier, **totals,
                compute_cycles=counts["compute_cycles"], dma_in_cycles=counts["dma_in_cycles"],
                dma_out_cycles=counts["dma_out_cycles"])


def analyze(run_dir: Path, app_dir: Path) -> dict:
    m, code = load_job(run_dir, app_dir)
    paths = [run_dir / "logs" / f"trace_hart_{h:05d}.dasm" for h in range(9)]
    require(set(paths) == set((run_dir / "logs").glob("trace_hart_*.dasm")), "wrong hart set")
    harts = []
    for h, path in enumerate(paths):
        with path.open("rb") as lines:
            try:
                harts.append(analyze_hart(lines, h, m, code))
            except ValueError as exc:
                raise ValueError(f"hart {h}: {exc}") from exc
    require(all(row["ssr_layout"] == harts[0]["ssr_layout"] for row in harts[:8]),
            "inconsistent stream bases")
    start = min(row["start_ps"] for row in harts)
    stop = max(row["stop_ps"] for row in harts)
    require(max(row["entry_barrier_ps"] for row in harts) < start
            and max(row["final_barrier_ps"] for row in harts) < min(row["stop_ps"] for row in harts),
            "unsynchronized harts")
    return dict(job_cycles=(stop-start)//PS, start_ps=start, stop_ps=stop, harts=harts)
