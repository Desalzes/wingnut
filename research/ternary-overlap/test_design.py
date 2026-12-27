"""Check both pair builders, cancellation, extreme signs and the independent driver."""
import unittest

from amaranth import Module, Mux, Signal, signed
from amaranth.sim import Simulator

from design import combinations, pair_index
from stimulus import NAMES, SPEC, frame, stalls, validate_trace


class PairTests(unittest.TestCase):
    def test_pairs(self):
        m = Module()
        x, y, mask = Signal(signed(9)), Signal(signed(9)), Signal(4)
        output = Signal(signed(10))
        valid, index = pair_index(mask[:2], mask[2:])
        m.d.comb += output.eq(Mux(valid, combinations(x, y)[index], 0))
        sim = Simulator(m)

        async def check(ctx):
            values = (-128, -127, -1, 0, 1, 126, 127)
            for a in values:
                for b in values:
                    ctx.set(x, a)
                    ctx.set(y, b)
                    for word in range(16):
                        ctx.set(mask, word)
                        direct = sum(z * (((word >> i) & 1) - ((word >> (i+2)) & 1))
                                     for i, z in enumerate((a, b)))
                        self.assertEqual(ctx.get(output), direct, (a, b, word))

        sim.add_testbench(check)
        sim.run()

    def test_stalls_by_index(self):
        self.assertEqual(len(NAMES), 5)
        for seed in [None, *SPEC["stall_seeds"]]:
            gaps, holds = stalls(seed)
            self.assertEqual((len(gaps), len(holds), gaps[0]), (2112, 256, 0))
            self.assertEqual((gaps, holds), stalls(seed))
            self.assertEqual((any(gaps), any(holds)), (seed is not None,) * 2)

    def test_bad_responses(self):
        with self.assertRaisesRegex(ValueError, "Truncated"):
            validate_trace("pairs", [], [])
        with self.assertRaisesRegex(ValueError, "Handshake"):
            validate_trace("pairs", ["700000000deadbeef\n"], ["10 00000\n"])
        with self.assertRaisesRegex(ValueError, "stimulus"):
            validate_trace("tree", ["00000000000000000\n"], ["00 00000\n"])
        with self.assertRaisesRegex(ValueError, "lengths"):
            validate_trace("tree", [], ["00 00000\n"])
        early = frame([0]*2112, [0]*256)
        next(early)
        with self.assertRaisesRegex(ValueError, "before final"):
            early.send((1, 1, 0))

    def test_withdrawn_output(self):
        driver = frame([0]*2112, [0]*256, abort="output_hold")
        next(driver)
        for _ in range(2112):
            driver.send((1, 0, 0))
        driver.send((0, 1, 0))
        with self.assertRaisesRegex(ValueError, "Offered output"):
            driver.send((0, 0, 0))
