"""Pure-Python exhaustive arithmetic oracle and optional RTL simulator test."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


def ripple_add(a, b):
    carry = 0
    total = 0
    for i in range(8):
        ai, bi = (a >> i) & 1, (b >> i) & 1
        total |= (ai ^ bi ^ carry) << i
        carry = (ai & bi) | (carry & (ai ^ bi))
    return total | (carry << 8)


class Adder8Test(unittest.TestCase):
    def test_exhaustive_python_oracle(self):
        for a in range(256):
            for b in range(256):
                self.assertEqual(ripple_add(a, b), a + b, (a, b))

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                         "Icarus Verilog (iverilog/vvp) unavailable")
    def test_exhaustive_rtl(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = str(pathlib.Path(tmp) / "adder8_sim")
            subprocess.run(["iverilog", "-g2012", "-s", "tb_adder8",
                            "-o", binary, str(ROOT / "adder8.v"),
                            str(ROOT / "tb_adder8.v")], check=True)
            result = subprocess.run(["vvp", binary], capture_output=True,
                                    text=True, check=True)
            self.assertIn("PASS: all 65536 input pairs", result.stdout)


if __name__ == "__main__":
    unittest.main()
