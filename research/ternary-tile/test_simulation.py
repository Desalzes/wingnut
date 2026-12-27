"""Synthetic EXP-068 controls without HDL, cocotb or a simulator."""

from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import simulation as sim


class TestSimulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = sim.fixtures()

    def test_shapes_byte_order_overlap_and_endpoints(self):
        canonical, endpoints, masks = self.frames
        self.assertEqual((sim.SEED, sim.BEATS), (20261227, 2112))
        for words, dots in self.frames:
            self.assertEqual((len(words), len(dots)), (2112, 256))
            for activation in words[::33]:
                self.assertLess(activation, 1 << 32)
        self.assertEqual(masks[0][0], 0x00FF7F80)
        self.assertEqual(masks[0][1], 0x0706050403020100)
        self.assertEqual(endpoints[1][0], 32768)
        self.assertEqual(endpoints[1][80], -32768)

        def decode(words):
            return b"".join(w.to_bytes(8, "little") for w in words[1:33])

        self.assertEqual(set(decode(masks[0])), set(range(256)))
        encoding = {i for i in range(256) if not (i & (i >> 4))}
        self.assertEqual(set(decode(canonical[0])), encoding)
        self.assertEqual(len(encoding), 81)
        # Positive and negative masks on the same positions cancel.
        _, dots = sim.frame([-128] * 256, [[0xFF] * 64] * 256)
        self.assertEqual(dots, [0] * 256)

    def test_held_input_and_inclusive_cycle_count(self):
        for latency in (0, 1, 7):
            driver = sim.drive([42], [-5])
            self.assertEqual(next(driver), (0, 1, 42, 1))
            for _ in range(latency):
                self.assertEqual(driver.send((0, 0, 0)), (0, 1, 42, 1))
            self.assertEqual(driver.send((1, 0, 0)), (0, 0, 0, 1))
            with self.assertRaises(StopIteration) as done:
                driver.send((0, 1, -5))
            stats, outputs = done.exception.value
            self.assertEqual((stats["cycles"], outputs), (latency + 2, [-5]))

    def test_early_wrong_and_missing_outputs(self):
        driver = sim.drive([42], [-5])
        next(driver)
        with self.assertRaisesRegex(AssertionError, "before all inputs"):
            driver.send((1, 1, -5))
        driver = sim.drive([42], [-5])
        next(driver)
        driver.send((1, 0, 0))
        with self.assertRaisesRegex(AssertionError, "row 0"):
            driver.send((0, 1, 5))
        driver = sim.drive([42], [-5])
        next(driver)
        with self.assertRaisesRegex(AssertionError, "timeout"):
            for _ in range(50001):
                driver.send((1, 0, 0))

    def test_output_stability(self):
        for changed in ((0, 0, 0), (0, 1, 8)):
            driver = sim.drive([42], [7], stalls=True)
            next(driver)
            *_, ready = driver.send((1, 0, 0))
            while ready:
                *_, ready = driver.send((0, 0, 0))
            driver.send((0, 1, 7))
            with self.assertRaisesRegex(AssertionError, "backpressure"):
                driver.send(changed)

    def play(self, extra=False):
        # An ideal stream accepts every valid input and immediately drains.
        driver = sim.exercise()
        step = next(driver)
        index = sent = received = 0
        resets = []
        while True:
            rst, valid, word, ready = step
            if rst:
                resets.append(sent)
                sent = 0
                sample = (1, 0, 0)
            elif index == 3:
                sample = (0, int(extra), 0)
            elif sent < 2112:
                if valid:
                    reference = self.frames[1 if len(resets) == 2 else index][0]
                    self.assertEqual(word, reference[sent])
                sent += valid
                sample = (1, 0, 0)
            else:
                sample = (0, 1, self.frames[index][1][received])
                received += ready
                if received == 256:
                    index += 1
                    sent = received = 0
            try:
                step = driver.send(sample)
            except StopIteration as done:
                self.assertEqual(resets, [0, 0, 37])
                self.assertEqual(index, 3)
                return done.value

    def test_complete_sequence_hashes_and_negative_control(self):
        result = self.play()
        self.assertEqual(result["frame_cycles"], 2112 + 256)
        self.assertGreater(result["frames"][-1]["output_wait"], 0)
        self.assertTrue(result["negative_controls"][0]["expected_failure_detected"])
        inputs = b"".join(w.to_bytes(8, "little") for words, _ in self.frames for w in words)
        outputs = b"".join(y.to_bytes(4, "little", signed=True) for _, dots in self.frames for y in dots)
        self.assertEqual(result["input_sha256"], sha256(inputs).hexdigest())
        self.assertEqual(result["result_sha256"], sha256(outputs).hexdigest())
        with self.assertRaisesRegex(AssertionError, "extra output"):
            self.play(extra=True)
        with patch.object(sim, "check_row", return_value=None):
            with self.assertRaisesRegex(AssertionError, "escaped detection"):
                self.play()

    def test_does_not_reuse_a_capture_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "existing"
            marker.touch()
            with self.assertRaises(FileExistsError):
                sim.run(marker, tmp, "tree")


if __name__ == "__main__":
    unittest.main()
