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
    fields = dict(source=0, pc_d=pc+4, stall=0, exception=0, is_store=0, is_load=0, gpr_rdata_1=0,
                  opa=0, opb=0, alu_result=0, writeback=0)
    fields.update(values)
    body = "".join(f"'{key}': {hex(value)}, " for key, value in fields.items())
    return f" {1000*cycle} {cycle} 3 {pc:#x} DASM({insn:08x}) #; {{{body}}}\n"


def streams():
    boot = (0, 0xf1402573, {})
    park = (0x3010, 0x10500073, {})
    compute, dma = [boot], [boot]
    base = 0x10000000
    for j, instr in enumerate(linked.DMA):
        value = {0: 8208, 2: base, 3: 800, 4: 9008, 6: base+800, 7: 800}.get(j, 0)
        dma.append((4096+4*(len(linked.COMPARE)+j), instr, dict(opa=value)))
    dma.extend([(0x2000, 0x082002ab, {}), (0x2004, 0x7c202073, {}), park])
    config = [v for n in range(3) for v in (base+800*n, 0, 8, 25, 32)]
    for addr, value in [*enumerate(config, 960), (978, 0), (979, 25), (975, 1), (980, 1)]:
        opcode = 0xd073 if value == 1 else 0x51073
        compute.append((4*len(compute), addr << 20 | opcode, dict(opa=value, opb=addr)))
    for addr in (981, 981, 976):
        compute.append((4*len(compute), addr << 20 | 0x2573, dict(opb=addr)))
    for i in range(100):
        local, out = base+1600+8*i, 9808+8*i
        for j, instr in enumerate(linked.COMPARE):
            values = {}
            if j < 4:
                values = dict(is_load=1, alu_result=[local+4, out+4, out, local][j])
            if j == 9:
                values = dict(opa=5, opb=5)
            compute.append((4096+4*j, instr, values))
    compute.extend([(0x2ffc, 0x3d602473, dict(opb=982)),
                    (0x3000, 0x2023, dict(is_store=1, alu_result=10616, gpr_rdata_1=1)), park])

    def render(events, start):
        return [line(i+start, pc, insn, pc_d=nxt[0], **fields)
                for i, ((pc, insn, fields), nxt) in enumerate(zip(events, events[1:] + [park]))]
    return render(compute, 100), render(dma, 1)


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
        first = next(i for i, s in enumerate(compute) if "0x1000 DASM" in s)
        edits = [
            (compute[15:], dma), (compute[:-1], dma), (compute, dma[:1]),
            (compute[:-2] + compute[-1:], dma), (compute, dma[:-3]),
            (compute, dma[:-1]), (compute, dma + dma), (compute, compute),
            (compute, dma[:-1] + compute[-2:]), (compute, [dma[0].replace("'opa'", "'typo'")] + dma[1:]),
            (compute[:1] + compute, dma), (compute, dma[:1] + [dma[1].replace("0x2010", "0x2018")] + dma[2:]),
        ]
        for j, before, after in [(0, "0x10000644", "0x1000064c"), (4, "'opa': 0x0", "'opa': 0x1"),
                                 (9, "'opb': 0x5", "'opb': 0x4"), (12, "'writeback': 0x0", "'writeback': 0x1"),
                                 (1499, "'stall': 0x0", "'stall': 0x1"), (1500, "\n", "")]:
            changed = compute.copy()
            changed[first+j] = changed[first+j].replace(before, after)
            self.assertNotEqual(changed, compute)
            edits.append((changed, dma))
        for i, (c, d) in enumerate(edits):
            with self.subTest(edit=i), self.assertRaises(ValueError):
                linked.observed(layout, values["OUT"], c, d)

    def test_control_flow(self):
        data, symbols, vectors = fixture()
        layout = linked.image(data, symbols, vectors)
        compute, dma = streams()
        bubble = line(99, 0, 0, stall=1, exception=1)
        linked.observed(layout, vectors["OUT"], [bubble] + compute, dma)
        for trace, i, old, new in [
            *((dma, i, "'opb': 0x0", "'opb': 0x1") for i in (1, 3, 5, 7)),
            (dma, -3, "082002ab", "00000013"), (dma, -2, "7c202073", "00000013"),
            (compute, 0, "'exception': 0x0", "'exception': 0x1"),
            (compute, 0, "'pc_d': 0x4", "'pc_d': 0x8"),
            (compute, 1, "'opa': 0x10000000", "'opa': 0x10000008"),
            (compute, 19, "3d40d073", "00000013"),
            (compute, 19, "3d40d073", "3d415073"),
            (compute, 22, "3d002573", "00000013"),
            (compute, -3, "3d602473", "00000013"),
        ]:
            with self.subTest(row=i, field=old):
                changed = trace.copy()
                changed[i] = changed[i].replace(old, new)
                self.assertNotEqual(changed, trace)
                with self.assertRaises(ValueError):
                    linked.observed(layout, vectors["OUT"], changed if trace is compute else compute,
                                    changed if trace is dma else dma)

    def test_host_exit_after_printf(self):
        def store(cycle, value):
            return line(cycle, 0x1000, 0x2023, pc_d=0x1000, is_store=1, gpr_rdata_1=value, alu_result=0x3000)
        linked.exit_store(linked.issued([store(1, 8), store(3, 1)]), 0x3000, 2)
        for trace in [[], [store(3, 8)], [store(3, 1), store(4, 1)], [store(3, 3)],
                      [store(3, 1).rstrip()], [store(3, 1).replace("'stall': 0x0", "'stall': 0x1")],
                      [store(1, 1)]]:
            with self.assertRaises(ValueError):
                linked.exit_store(linked.issued(trace), 0x3000, 2)
