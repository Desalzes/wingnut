"""Eight streamed ternary dot products per beat with a shared 256-row accumulator."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import amaranth
from amaranth import Array, Const, Elaboratable, Module, Mux, ResetSignal, Signal, signed
from amaranth.back import rtlil
from amaranth.lib.memory import Memory

VARIANTS = ("tree", "table", "parallel")
LOAD, BUILD, ISSUE, FLUSH, OUTPUT = range(5)


def subset(xs, mask):
    terms = [Mux(mask[i], x, 0) for i, x in enumerate(xs)]
    return (terms[0] + terms[1]) + (terms[2] + terms[3])


def term(x, positive, negative):
    # The ninth bit is needed for -(-128). Overlapping masks cancel.
    return Mux(positive == negative, 0, Mux(positive, x, -x))


class LutGemvTile(Elaboratable):
    def __init__(self, variant):
        if variant not in VARIANTS:
            raise ValueError(f"Unknown tile variant {variant}")
        self.variant = variant
        self.i_valid = Signal(name="i_valid")
        self.i_ready = Signal(name="i_ready")
        self.i_data = Signal(64, name="i_data")
        self.o_valid = Signal(name="o_valid")
        self.o_ready = Signal(name="o_ready")
        self.o_data = Signal(signed(18), name="o_data")

    @property
    def ports(self):
        return [self.i_valid, self.i_ready, self.i_data, self.o_valid, self.o_ready, self.o_data]

    def elaborate(self, platform):
        m = Module()
        state = Signal(range(5), init=LOAD)
        group, block = Signal(6), Signal(5)
        entry, row = Signal(4), Signal(8)
        m.d.comb += [
            self.i_ready.eq(((state == LOAD) | (state == ISSUE)) & ~ResetSignal()),
            self.o_valid.eq((state == OUTPUT) & ~ResetSignal()),
        ]
        take = self.i_ready & self.i_valid
        load = (state == LOAD) & take
        issue = (state == ISSUE) & take
        last = (group == 63) & (block == 31)

        # No next frame can overwrite an accumulator while results are stalled.
        with m.If(load):
            m.d.sync += state.eq(BUILD if self.variant == "table" else ISSUE)
        with m.Elif(state == BUILD):
            m.d.sync += entry.eq(entry + 1)
            with m.If(entry == 15):
                m.d.sync += state.eq(ISSUE)
        with m.Elif(issue):
            m.d.sync += block.eq(block + 1)
            with m.If(block == 31):
                m.d.sync += [group.eq(group + 1), state.eq(Mux(last, FLUSH, LOAD))]
        with m.Elif(self.o_valid & self.o_ready):
            m.d.sync += row.eq(row + 1)
            with m.If(row == 255):
                m.d.sync += state.eq(LOAD)

        # Carry the row address and initialize flag alongside two registered
        # arithmetic stages. Each block is revisited only after a full group.
        v1, v2 = Signal(), Signal()
        b1, b2 = Signal(5), Signal(5)
        first1, first2 = Signal(), Signal()
        last1, last2 = Signal(), Signal()
        m.d.sync += [
            v1.eq(issue), v2.eq(v1), b1.eq(block), b2.eq(b1),
            first1.eq(group == 0), first2.eq(first1),
            last1.eq(last), last2.eq(last1),
        ]
        with m.If(v2 & last2):
            m.d.sync += state.eq(OUTPUT)

        xs = [self.i_data.word_select(i, 8).as_signed() for i in range(4)]
        acts = [Signal(signed(9), name=f"x{i}", reset_less=True) for i in range(4)]
        with m.If(load):
            m.d.sync += [x.eq(d) for x, d in zip(acts, xs)]
        if self.variant == "parallel":
            sums = Array(Signal(signed(16), name=f"sum{i}", reset_less=True) for i in range(16))
            with m.If(load):
                m.d.sync += [s.eq(subset(xs, Const(i, 4))) for i, s in enumerate(sums)]

        def lookup(addr, idx):
            if self.variant == "parallel":
                return sums[addr]
            # One asynchronous read address per distributed table copy.
            mem = Memory(shape=signed(16), depth=16, init=[], attrs={"ram_style": "distributed"})
            m.submodules[f"table{idx}"] = mem
            wr, rd = mem.write_port(), mem.read_port(domain="comb")
            m.d.comb += [wr.addr.eq(entry), wr.data.eq(subset(acts, entry)),
                         wr.en.eq((state == BUILD) & ~ResetSignal()), rd.addr.eq(addr)]
            return rd.data

        output = Array()
        for lane in range(8):
            w = self.i_data.word_select(lane, 8)
            left = Signal(signed(16), name=f"left{lane}", reset_less=True)
            right = Signal(signed(16), name=f"right{lane}", reset_less=True)
            delta = Signal(signed(16), name=f"delta{lane}", reset_less=True)
            if self.variant == "tree":
                t = [term(acts[i], w[i], w[4+i]) for i in range(4)]
                a, b = t[0] + t[1], t[2] + t[3]
                contribution = left + right
            else:
                a, b = lookup(w[:4], 2*lane), lookup(w[4:], 2*lane+1)
                contribution = left - right
            with m.If(issue):
                m.d.sync += [left.eq(a), right.eq(b)]
            with m.If(v1):
                m.d.sync += delta.eq(contribution)

            # The first column group replaces stale memory, including after
            # reset. No implicit clearing cycles or external bias memory.
            acc = Memory(shape=signed(18), depth=32, init=[], attrs={"ram_style": "distributed"})
            m.submodules[f"bank{lane}"] = acc
            wr, rd = acc.write_port(), acc.read_port(domain="comb")
            m.d.comb += [
                rd.addr.eq(Mux(state == OUTPUT, row[3:], b2)),
                wr.addr.eq(b2), wr.en.eq(v2 & ~ResetSignal()),
                wr.data.eq(Mux(first2, 0, rd.data) + delta),
            ]
            output.append(rd.data)
        m.d.comb += self.o_data.eq(output[row[:3]])
        return m


def emit(out):
    if amaranth.__version__ != "0.5.10":
        raise ValueError("Use the registered Amaranth version")
    out.mkdir(parents=True)
    for variant in VARIANTS:
        folder = out / variant
        folder.mkdir()
        dut = LutGemvTile(variant)
        il = rtlil.convert(dut, name="ternary_tile", ports=dut.ports, emit_src=False)
        (folder / "ternary_tile.il").write_text(il)
        with (folder / "export.log").open("x") as log:
            subprocess.run(["yosys", "-p", "read_rtlil ternary_tile.il; proc; check -assert; "
                            "write_verilog -noattr ternary_tile.v"], cwd=folder,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in folder.glob("ternary_tile.*")}
        module = (folder / "ternary_tile.v").read_text().split("module ternary_tile(", 1)[1]
        ports = {name.strip() for name in module.split(");", 1)[0].split(",")}
        if ports != {"clk", "rst", "i_data", "i_ready", "i_valid", "o_data", "o_ready", "o_valid"}:
            raise ValueError(f"Unexpected Verilog ports {ports}")
        (folder / "source.json").write_text(json.dumps(hashes, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    emit(parser.parse_args().out)
