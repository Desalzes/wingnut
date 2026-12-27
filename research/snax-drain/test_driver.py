"""Exercise only isolated C++ snippets and tiny synthetic link receipts."""

from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import driver


# No Verilator, DUT, firmware, FESVR, timers or real transport. Compile the
# exact added C++ against a counter, a byte array and two termination flags.
STUB = r"""
#include <cassert>
#include <cstdint>
#include <iostream>
#include <vector>
constexpr int HTIFTimeInterval = 200;
static uint64_t TIME, start_ticks;
static int fault, steps, reads;
struct Verilated {
    static bool gotFinish() { return fault == 1 && steps == 117; }
    static bool gotError() { return fault == 2 && steps == 200; }
};
struct Counter {
    bool clk_i, rst_ni;
    void eval() {
        assert(TIME == start_ticks + steps && rst_ni && clk_i == !(steps % 2));
        ++steps;
    }
};
struct Window {
    void read(uint32_t addr, size_t size, uint8_t *data) {
        assert(addr == 0x81000000 && size == 0x6800);
        assert(steps == (reads ? 200 : 0));
        data[size-1] = ++reads == 2 && fault == 3 ? 1 : 2;
    }
} MEM;
int run(int rc, Counter *model) {
""" + driver.DRAIN + r"""
    std::vector<uint8_t> image(0x6800);
    MEM.read(0x81000000, image.size(), image.data());
""" + driver.GUARD + driver.REPORT + r"""
    return rc;
}
int main(int argc, char **argv) {
    assert(argc == 4);
    fault = std::stoi(argv[1]);
    start_ticks = TIME = std::stoull(argv[2]);
    Counter c{fault == 4, fault != 5};
    int result = run(std::stoi(argv[3]), &c);
    std::cerr << steps << ' ' << reads;
    return result;
}
"""


class HalfSteps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "counter"
        subprocess.run(["c++", "-std=c++20", "-x", "c++", "-", "-o", cls.exe],
                       input=STUB, text=True, check=True)

    def counter(self, fault, ticks, rc, expected, calls, text=""):
        result = subprocess.run([self.exe, str(fault), str(ticks), str(rc)], timeout=5,
                                text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stderr, result.stdout), (expected, calls, text))

    def test_original_exit_and_one_more_interval(self):
        for rc, ticks in ((0, 400), (3, 9999800)):
            self.counter(0, ticks, rc, rc, "200 2",
                         f"WN_EXIT {rc} TIME {ticks}\nWN_DRAIN 200 TIME {ticks+200}\n")

    def test_invalid_start(self):
        for fault, ticks, rc in ((0, 0, 0), (0, 401, 0), (0, 10000000, 0),
                                 (0, 400, 1), (4, 400, 0), (5, 400, 0)):
            self.counter(fault, ticks, rc, 125, "0 0")

    def test_stop_on_finish_error_or_changed_last_byte(self):
        for fault, calls in ((1, "117 1"), (2, "200 1"), (3, "200 2")):
            self.counter(fault, 400, 0, 125, calls)


class Binding(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name) / "work"
        self.out = self.work.parent / "out"
        self.out.mkdir()
        target = self.work / "snax_cluster/target"
        src = target / "common/test" / driver.SOURCE
        src.parent.mkdir(parents=True)
        end = '    model->final();\n'
        write = '    std::ofstream output("final.bin");\n'
        original = (end + write + driver.EXIT).encode()
        changed = (driver.DRAIN + end + driver.GUARD + write + driver.REPORT).encode()
        src.write_bytes(original)
        self.enterContext(patch.object(driver, "ORIGINAL", sha256(original).hexdigest()))
        self.enterContext(patch.object(driver, "CHANGED", sha256(changed).hexdigest()))
        self.assertEqual(driver.patched(original), changed)
        self.objects = target / "snitch_cluster/work-vlt"
        for name in driver.LINK:
            path = self.objects / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
        exe = target / "snitch_cluster/bin/snitch_cluster.vlt"
        exe.parent.mkdir()
        exe.write_bytes(b"original")
        (self.out / driver.SOURCE).write_bytes(changed)
        (self.out / driver.OBJECT).write_bytes(b"replacement")
        (self.out / driver.MODEL).write_bytes(b"executable fixture")
        (self.out / driver.MODEL).chmod(0o700)
        self.record = driver.artifacts(self.work, self.out)
        (self.out / "driver.json").write_bytes(driver.encode(self.record))

    def test_original_and_patch_pins(self):
        with self.assertRaisesRegex(ValueError, "original"):
            driver.patched(b"not the pinned input")
        with patch.object(driver, "DRAIN", driver.DRAIN.replace("++TIME", "--TIME")):
            with self.assertRaisesRegex(ValueError, "patch"):
                driver.verify(self.work, self.out)

    def test_changed_artifacts_and_link_inputs(self):
        self.assertEqual(driver.verify(self.work, self.out), self.record)
        for path in [*self.out.iterdir(), *(self.objects / name for name in driver.LINK)]:
            raw = path.read_bytes()
            path.write_bytes(raw + b"x")
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                driver.verify(self.work, self.out)
            path.write_bytes(raw)
        (self.out / "extra").touch()
        with self.assertRaisesRegex(ValueError, "inventory"):
            driver.verify(self.work, self.out)

    def test_no_outputs_inside_work(self):
        with self.assertRaisesRegex(ValueError, "separate"):
            driver.build(self.out, self.work, self.work / "overwrite")
        self.assertFalse((self.work / "overwrite").exists())


if __name__ == "__main__":
    unittest.main()
