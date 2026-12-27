"""Synthetic stock-shaped ELF, issue streams and negative controls. No model needed."""

import struct
import unittest

import linked


def words(sequence):
    return struct.pack(f"<{len(sequence)}I", *sequence)


def fixture():
    # Two segments. MODE is in zero-filled space at the end of the writable one.
    text = words(linked.COMPARE + linked.DMA)
    data = struct.pack("<302Q", 100, 25, *([2] * 100 + [3] * 100 + [5] * 100))
    blob = bytearray(128)
    struct.pack_into("<7s9xHHI4xI10xHH", blob, 0, b"\x7fELF\1\1\1", 2, 243, 1, 52, 32, 2)
    struct.pack_into("<8I", blob, 52, 1, 128, 4096, 4096, len(text), len(text), 5, 4)
    struct.pack_into("<8I", blob, 84, 1, 128+len(text), 8192, 8192, len(data), len(data)+16, 6, 4)
    symbols = [f" 1: 00001000 {len(text)} FUNC GLOBAL DEFAULT 1 main",
               " 2: 00002978 0 NOTYPE GLOBAL DEFAULT 2 tohost"]
    addr = dict(DATA_LEN=8192, LOOP_ITER=8200, A=8208, B=9008, OUT=9808, MODE=10608)
    vectors = dict(DATA_LEN=[100], LOOP_ITER=[25], MODE=[0], A=[2]*100, B=[3]*100, OUT=[5]*100)
    for i, (name, values) in enumerate(vectors.items(), 3):
        symbols.append(f"{i}: {addr[name]:08x} {len(values)*8} OBJECT GLOBAL DEFAULT 2 {name}")
    return bytes(blob) + text + data, "\n".join(symbols), vectors


def line(cycle, pc, insn, **values):
    fields = dict(source=0, stall=0, exception=0, is_store=0, is_load=0, gpr_rdata_1=0,
                  opa=0, opb=0, alu_result=0, writeback=0)
    fields.update(values)
    body = "".join(f"'{key}': {hex(value)}, " for key, value in fields.items())
    return f" {1000*cycle} {cycle} 3 {pc:#x} DASM({insn:08x}) #; {{{body}}}\n"


def streams():
    compute, dma = [], []
    base = 0x10000000
    for j, instr in enumerate(linked.DMA):
        value = {0: 8208, 2: base, 3: 800, 4: 9008, 6: base+800, 7: 800}.get(j, 0)
        dma.append(line(j+1, 4096+4*(len(linked.COMPARE)+j), instr, opa=value))
    for i in range(100):
        local, out = base+1600+8*i, 9808+8*i
        for j, instr in enumerate(linked.COMPARE):
            values = {}
            if j < 4:
                values = dict(is_load=1, alu_result=[local+4, out+4, out, local][j])
            if j == 9:
                values = dict(opa=5, opb=5)
            compute.append(line(len(compute)+100, 4096+4*j, instr, **values))
    compute.append(line(2000, 0x3000, 0x2023, is_store=1, alu_result=10616, gpr_rdata_1=1))
    return compute, dma


class Linked(unittest.TestCase):
    def test_loaded_vectors_and_code(self):
        data, symbols, values = fixture()
        linked.image(data, symbols, values)
        for wrong in (dict(values, A=[3]*100, B=[2]*100), dict(values, MODE=[1])):
            with self.assertRaisesRegex(ValueError, "ELF mismatch"):
                linked.image(data, symbols, wrong)
        for offset in (4, 5, 18, 42, 84+12, 128):
            bad = bytearray(data)
            bad[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                linked.image(bytes(bad), symbols, values)
        for bad in (symbols + "\n" + symbols, symbols.replace("800 OBJECT", "792 OBJECT"),
                    symbols.replace("00002978", "00002979"), symbols.replace("GLOBAL", "LOCAL"),
                    symbols.replace("00002978", "00002970")):
            with self.assertRaises(ValueError):
                linked.image(data, bad, values)
        with self.assertRaises(ValueError):
            linked.image(data[:-1], symbols, values)

    def test_order_and_operands(self):
        data, symbols, values = fixture()
        layout = linked.image(data, symbols, values)
        compute, dma = streams()
        linked.observed(layout, values["OUT"], compute, dma)
        edits = [
            (compute[15:], dma), (compute[:-1], dma), (compute, dma[:1]),
            (compute, dma[:-1]), (compute, dma + dma), (compute, compute),
            (compute, dma + compute[-1:]), (compute, [dma[0].replace("'opa'", "'typo'")] + dma[1:]),
            (compute[:1] + compute, dma), (compute, [dma[0].replace("0x2010", "0x2018")] + dma[1:]),
        ]
        for j, before, after in [(0, "0x10000644", "0x1000064c"), (4, "'opa': 0x0", "'opa': 0x1"),
                                 (9, "'opb': 0x5", "'opb': 0x4"), (12, "'writeback': 0x0", "'writeback': 0x1"),
                                 (1499, "'stall': 0x0", "'stall': 0x1"), (1500, "\n", "")]:
            changed = compute.copy()
            changed[j] = changed[j].replace(before, after)
            self.assertNotEqual(changed, compute)
            edits.append((changed, dma))
        for i, (c, d) in enumerate(edits):
            with self.subTest(edit=i), self.assertRaises(ValueError):
                linked.observed(layout, values["OUT"], c, d)

    def test_host_exit_after_printf(self):
        def store(cycle, value):
            return line(cycle, 0x1000, 0x2023, is_store=1, gpr_rdata_1=value, alu_result=0x3000)
        linked.exit_store(linked.issued([store(1, 8), store(3, 1)]), 0x3000, 2)
        for trace in [[], [store(3, 8)], [store(3, 1), store(4, 1)], [store(3, 3)],
                      [store(3, 1).rstrip()], [store(3, 1).replace("'stall': 0x0", "'stall': 0x1")],
                      [store(1, 1)]]:
            with self.assertRaises(ValueError):
                linked.exit_store(linked.issued(trace), 0x3000, 2)
