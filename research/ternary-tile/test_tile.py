"""Exhaust the byte decoder and check frame turnover in the source RTL."""

import unittest

from amaranth.sim import Simulator

from tile import LutGemvTile, VARIANTS


def signed_group(code, x):
    return sum(a * (((code >> i) & 1) - ((code >> (i+4)) & 1)) for i, a in enumerate(x))


class TileTests(unittest.TestCase):
    def test_full_frames(self):
        for variant in VARIANTS:
            with self.subTest(variant=variant):
                self.exercise(variant)

    def exercise(self, variant):
        dut = LutGemvTile(variant)
        sim = Simulator(dut)
        sim.add_clock(1e-6)

        async def frame(ctx, x, codes):
            header = int.from_bytes(bytes(a & 255 for a in x), "little")
            expected = [64 * signed_group(code, x) for code in codes]
            words = [header] + [int.from_bytes(codes[i:i+8], "little") for i in range(0, 256, 8)]
            data = words * 64
            accepted = 0
            results = []
            ctx.set(dut.o_ready, 1)
            for cycle in range(1, 4097):
                active = accepted < len(data)
                ctx.set(dut.i_valid, active)
                ctx.set(dut.i_data, data[accepted] if active else 0)
                _, _, ready, valid, value = await ctx.tick().sample(dut.i_ready, dut.o_valid, dut.o_data)
                if active and ready:
                    accepted += 1
                if valid:
                    self.assertEqual(accepted, len(data))
                    self.assertFalse(ready)
                    results.append(value)
                    if len(results) == 256:
                        break
            self.assertEqual(results, expected)
            # One activation and 32 packed words per group, two drain
            # clocks, then one result per row. Only the serial build stalls.
            self.assertEqual(cycle, (33 + 16*(variant == "table")) * 64 + 2 + 256)

        async def bench(ctx):
            await frame(ctx, [-128, 127, -5, 6], bytes(range(256)))
            await frame(ctx, [-128]*4, bytes([0xf0, 0x0f, 0x00, 0xff])*64)

        sim.add_testbench(bench)
        sim.run()
