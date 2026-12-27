"""EXP-069 pair LUT implementation. Keep the external interface identical to EXP-068."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import amaranth
from amaranth import Array, Cat, Elaboratable, Module, Mux, ResetSignal, Signal, signed
from amaranth.back import rtlil
from amaranth.lib.memory import Memory

HERE = Path(__file__).resolve().parent
REFERENCE = HERE.parent / "ternary-tile"
SPEC = json.loads((HERE / "protocol.json").read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reference_tree():
    if sha(REFERENCE / "tile.py") != SPEC["reference_rtl_sha256"]:
        raise ValueError("Changed reference source")
    sys.path.insert(0, str(REFERENCE))
    import tile
    if Path(tile.__file__).resolve() != REFERENCE / "tile.py":
        raise ValueError("Wrong tree implementation")
    return tile.LutGemvTile("tree")


def pair_index(positive, negative):
    """Return the nonzero flag and index, with overlapping mask bits cancelled."""
    x, y = (positive ^ negative)
    minus_x, minus_y = negative
    index = Cat(Mux(x, minus_x, minus_y), y & (~x | (minus_x ^ minus_y)), x & y)
    return x | y, index


def combinations(x, y):
    return Array((x, -x, y, -y, x + y, -(x + y), x - y, -(x - y)))


HEADER, WEIGHTS, DRAIN, OUTPUT = range(4)


class PairTile(Elaboratable):
    # Pre-edge probes are internal signals, never added to the common top-level ports.
    probes = ("load", "push", "issue", "issue_word", "issue_group", "issue_block",
              "build", "build_group", "entry", "count", "rptr", "wptr", "read_bank", "write_bank")

    def __init__(self):
        widths = dict(i_valid=1, i_ready=1, i_data=64, o_valid=1, o_ready=1, o_data=signed(18),
                      load=1, push=1, issue=1, issue_word=64, issue_group=6, issue_block=5,
                      build=1, build_group=6, entry=3, count=4, rptr=4, wptr=4, read_bank=1, write_bank=1)
        for name, shape in widths.items():
            setattr(self, name, Signal(shape, name=name))

    @property
    def ports(self):
        return [self.i_valid, self.i_ready, self.i_data, self.o_valid, self.o_ready, self.o_data]

    def elaborate(self, platform):
        m = Module()
        state, row = Signal(2, init=HEADER), Signal(8)
        group, block = Signal(6), Signal(5)
        rst = ResetSignal()
        # Input and issue have independent positions. A header may arrive before
        # the previous group has finished consuming its opposite bank.
        m.d.comb += [
            self.read_bank.eq(self.issue_group[0]), self.write_bank.eq(self.build_group[0]),
            self.issue.eq(~rst & (self.count != 0)
                          & (~self.build | (self.read_bank != self.write_bank))),
            self.i_ready.eq(~rst & ((state == HEADER) |
                                    ((state == WEIGHTS) & ((self.count < 8) | self.issue)))),
            self.load.eq(self.i_valid & self.i_ready & (state == HEADER)),
            self.push.eq(self.i_valid & self.i_ready & (state == WEIGHTS)),
            self.o_valid.eq((state == OUTPUT) & ~rst),
        ]
        with m.If(self.load):
            m.d.sync += [self.build.eq(1), self.entry.eq(0), self.build_group.eq(group),
                         state.eq(WEIGHTS)]
        with m.Elif(self.build):
            m.d.sync += self.entry.eq(self.entry + 1)
            with m.If(self.entry == 7):
                m.d.sync += self.build.eq(0)
        with m.If(self.push):
            m.d.sync += [block.eq(block + 1), self.wptr.eq(self.wptr + 1)]
            with m.If(block == 31):
                m.d.sync += [group.eq(group + 1), state.eq(Mux(group == 63, DRAIN, HEADER))]
        with m.If(self.issue):
            m.d.sync += [self.issue_block.eq(self.issue_block + 1), self.rptr.eq(self.rptr + 1)]
            with m.If(self.issue_block == 31):
                m.d.sync += self.issue_group.eq(self.issue_group + 1)
        with m.If(self.push != self.issue):
            m.d.sync += self.count.eq(Mux(self.push, self.count + 1, self.count - 1))

        # There are at most eight pending beats. The 16-word ring keeps read
        # and write addresses distinct even when a full queue turns over.
        ring = Memory(shape=64, depth=16, init=[], attrs={"ram_style": "distributed"})
        m.submodules.ring = ring
        put, get = ring.write_port(), ring.read_port(domain="comb")
        m.d.comb += [put.addr.eq(self.wptr), put.data.eq(self.i_data), put.en.eq(self.push),
                     get.addr.eq(self.rptr), self.issue_word.eq(get.data)]

        # Each 10-bit entry includes the -(-128 + -128) endpoint.
        acts = [Signal(signed(9), reset_less=True, name=f"x{i}") for i in range(4)]
        with m.If(self.load):
            m.d.sync += [x.eq(self.i_data.word_select(i, 8).as_signed()) for i, x in enumerate(acts)]
        builders = [Signal(signed(10), name=f"entry_value{p}") for p in range(2)]
        for pair in range(2):
            values = combinations(*acts[2*pair:2*pair+2])
            m.d.comb += builders[pair].eq(values[self.entry])

        def read(lane, pair, mask):
            valid, index = pair_index(mask[2*pair:2*pair+2], mask[4+2*pair:6+2*pair])
            mem = Memory(shape=signed(10), depth=16, init=[], attrs={"ram_style": "distributed"})
            m.submodules[f"table{pair}_lane{lane}"] = mem
            wr, rd = mem.write_port(), mem.read_port(domain="comb")
            m.d.comb += [
                wr.addr.eq(Cat(self.entry, self.write_bank)), wr.en.eq(self.build & ~rst),
                wr.data.eq(builders[pair]), rd.addr.eq(Cat(index, self.read_bank)),
            ]
            return Mux(valid, rd.data, 0)

        # Same arithmetic staging, first-group replacement and serialized drain as the tree.
        v1, v2 = Signal(), Signal()
        b1, b2 = Signal(5), Signal(5)
        first1, first2, last1, last2 = Signal(), Signal(), Signal(), Signal()
        last = (self.issue_group == 63) & (self.issue_block == 31)
        m.d.sync += [v1.eq(self.issue), v2.eq(v1), b1.eq(self.issue_block), b2.eq(b1),
                     first1.eq(self.issue_group == 0), first2.eq(first1),
                     last1.eq(last), last2.eq(last1)]
        with m.If(v2 & last2):
            m.d.sync += state.eq(OUTPUT)
        with m.If(self.o_valid & self.o_ready):
            m.d.sync += row.eq(row + 1)
            with m.If(row == 255):
                m.d.sync += state.eq(HEADER)

        output = Array()
        for lane in range(8):
            mask = self.issue_word.word_select(lane, 8)
            left = Signal(signed(16), name=f"left{lane}", reset_less=True)
            right = Signal(signed(16), name=f"right{lane}", reset_less=True)
            delta = Signal(signed(16), name=f"delta{lane}", reset_less=True)
            a, b = read(lane, 0, mask), read(lane, 1, mask)
            with m.If(self.issue):
                m.d.sync += [left.eq(a), right.eq(b)]
            with m.If(v1):
                m.d.sync += delta.eq(left + right)
            acc = Memory(shape=signed(18), depth=32, init=[], attrs={"ram_style": "distributed"})
            m.submodules[f"bank{lane}"] = acc
            wr, rd = acc.write_port(), acc.read_port(domain="comb")
            m.d.comb += [rd.addr.eq(Mux(state == OUTPUT, row[3:], b2)), wr.addr.eq(b2),
                         wr.en.eq(v2 & ~rst), wr.data.eq(Mux(first2, 0, rd.data) + delta)]
            output.append(rd.data)
        m.d.comb += self.o_data.eq(output[row[:3]])
        return m


def emit(out):
    if amaranth.__version__ != SPEC["amaranth"]:
        raise ValueError("Wrong Amaranth version")
    out.mkdir(parents=True)
    for name, dut in (("tree", reference_tree()), ("pairs", PairTile())):
        folder = out / name
        folder.mkdir()
        source = rtlil.convert(dut, name="ternary_tile", ports=dut.ports, emit_src=False)
        (folder / "ternary_tile.il").write_text(source)
        with (folder / "export.log").open("x") as log:
            subprocess.run(["yosys", "-p", "read_rtlil ternary_tile.il; proc; check -assert; "
                            "write_verilog -noattr ternary_tile.v"], cwd=folder, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        hashes = {p.name: sha(p) for p in folder.glob("ternary_tile.*")}
        if name == "tree":
            expected = json.loads((REFERENCE / "evidence/mapped.json").read_text())["tree"]["sha256"]
            if any(hashes[key] != expected[key] for key in ("ternary_tile.v", "ternary_tile.il")):
                raise ValueError("Tree differs from the frozen reference")
        (folder / "source.json").write_text(json.dumps(hashes, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    emit(parser.parse_args().out)
