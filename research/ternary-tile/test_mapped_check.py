"""Offline tests for the independent mapped-netlist checker. No simulator."""
import struct
import unittest

import mapped_check as check


class MappedControl(unittest.TestCase):
    def test_wire_order_and_exact_signed_dots(self):
        for extrema in (True, False):
            beats, dots = check.fixture(extrema)
            self.assertEqual((len(beats), len(dots)), (2112, 256))
            self.assertEqual(dots[:2] if extrema else dots[:1],
                             [32768, -32768] if extrema else [-260])
            sums = [0] * 256
            seen = set()
            # Decode the actual wire format independently, charging each
            # subset's contributions including bits appearing in both.
            for g in range(64):
                base = g * 33
                x = struct.unpack("<4b", beats[base].to_bytes(4, "little"))
                for row in range(256):
                    word = beats[base + 1 + row // 8]
                    code = word.to_bytes(8, "little")[row % 8]
                    seen.add(code)
                    for j, value in enumerate(x):
                        if code & (1 << j):
                            sums[row] += value
                        if code & (16 << j):
                            sums[row] -= value
            self.assertEqual(seen, set(range(256)))
            self.assertEqual(sums, dots)

    def test_schedule_counts_and_backpressure(self):
        for variant, cycles in (("table", 3394), ("tree", 2370), ("parallel", 2370)):
            steps, frames = check.schedule(variant, smoke=False)
            self.assertEqual([len(f) for f in frames], [cycles, cycles + 112])
            samples = [s.observed() for s in steps]
            sizes = check.measurements(frames, samples)
            self.assertEqual([f["cycles"] for f in sizes], [cycles, cycles + 112])
            samples[-2] = "00 00000"
            with self.assertRaisesRegex(ValueError, "transfer counts"):
                check.measurements(frames, samples)
            for f in frames:
                self.assertEqual(sum(e.i_ready and e.offer is not None for e in f), 2112)
                self.assertEqual(sum(e.o_ready and e.result is not None for e in f), 256)
            for a, b in zip(steps, steps[1:]):
                if a.reset:
                    self.assertFalse(a.i_ready or a.result is not None)
                elif not b.reset and a.offer is not None and not a.i_ready:
                    self.assertEqual(a.offer, b.offer)
                if not a.o_ready:
                    self.assertEqual(a.result, b.result)
            prefix, partial = check.schedule(variant, smoke=True)
            self.assertFalse(partial)
            self.assertFalse(any(e.result is not None for e in prefix))

    def test_reject_corruption_extra_and_unknown(self):
        steps = [check.Edge(i_ready=True), check.Edge(result=-32768)]
        trace = ["10 00000", "01 38000"]
        check.verify(steps, trace)
        self.assertIn("38001", check.fault_control(steps, trace))
        for bad in (trace[:-1], trace * 2, ["00 00000", trace[1]], [trace[0], "01 x8000"]):
            with self.assertRaises(ValueError):
                check.verify(steps, bad)


if __name__ == "__main__":
    unittest.main()
