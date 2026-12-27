"""Run with python3 -m unittest discover -s research/snitch-axpy -v.

Put iverilog and vvp on PATH. Set SNITCH_TB_MEMORY_AXI to the pinned SV
path to also exercise generation without vendoring upstream source.
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import port


@unittest.skipUnless(os.getenv("SNITCH_TB_MEMORY_AXI"), "set SNITCH_TB_MEMORY_AXI")
class TestOverlay(unittest.TestCase):
    def test_pinned_input_and_exclusive_output(self):
        original = Path(os.environ["SNITCH_TB_MEMORY_AXI"])
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "a.sv", Path(tmp) / "b.sv"
            port.generate(original, first)
            port.generate(original, second, 1)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with self.assertRaises(FileExistsError):
                port.generate(original, first, 32)
            with self.assertRaises(ValueError):
                port.generate(first, Path(tmp) / "changed.sv")
            with self.assertRaises(ValueError):
                port.generate(original, Path(tmp) / "bad.sv", 0)
            text = first.read_text()
            self.assertIn("AxiDataWidth == 512 ? 1 : 1", text)
            self.assertEqual(text.count("if (rst_ni && wingnut_accept)"), 2)
            self.assertIn("`FF(mem_req_q, wingnut_accept, '0)", text)
            self.assertIn(".mem_gnt_i   (wingnut_gnt)", text)
            self.assertIn(".mem_rvalid_i(wingnut_valid)", text)
            self.assertIn(".mem_rdata_i (wingnut_data)", text)
            self.assertNotIn("@DEPTH@", text)


# Abstract the DPI call with a distinct full-width read pattern per grant.
# Request is held until accepted. Idle bubbles probe partial and full recovery.
BENCH = r"""
module bench;
  parameter int AxiDataWidth = 512;
  logic clk_i = 0, rst_ni = 0, mem_req = 0, mem_req_q, mem_we;
  logic [39:0] mem_addr;
  logic [AxiDataWidth/8-1:0] mem_strb;
  logic [AxiDataWidth-1:0] mem_rdata_q;
  @FRAGMENT@
  always #5 clk_i = !clk_i;
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      mem_req_q <= 0;
      mem_rdata_q <= '0;
    end else begin
      mem_req_q <= wingnut_accept;
      mem_rdata_q <= wingnut_accept ? {(AxiDataWidth/8){mem_addr[13:6]}} : '0;
    end
  end
  always @(posedge clk_i) begin
    if (rst_ni && wingnut_accept) $display("GRANT %0d", $time);
    if (rst_ni && wingnut_valid) $display("DATA %0d %h", $time, wingnut_data);
  end
  initial begin
    repeat (2) @(negedge clk_i);
    rst_ni = 1;
    if ($test$plusargs("reset_case")) begin
      mem_req = 1;
      mem_we = 0;
      mem_addr = 40'h80;
      mem_strb = '1;
      repeat (2) @(negedge clk_i);
      rst_ni = 0;
      repeat (2) @(negedge clk_i);
      rst_ni = 1;
      mem_addr = 40'hc0;
      @(negedge clk_i);
      mem_req = 0;
      repeat (36) @(negedge clk_i);
      $finish;
    end
    for (int k=1; k<=45; k++) begin
      if (k == 5) repeat (2) @(negedge clk_i);
      if (k == 12) repeat (20) @(negedge clk_i);
      mem_req = 1;
      mem_we = k[0];
      mem_addr = 40'(k) << 6;
      mem_strb = k[0] ? 'h35 : '1;
      do @(posedge clk_i); while (!wingnut_gnt);
      @(negedge clk_i);
      mem_req = 0;
    end
    repeat (36) @(negedge clk_i);
    $finish;
  end
endmodule
"""


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
class TestTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        fragment = Path(port.__file__).with_name("port.svh").read_text()
        for width, depth in [(512, 1), (512, 32), (64, 32)]:
            src = cls.tmp / f"bench-{width}-{depth}.sv"
            src.write_text(BENCH.replace("@FRAGMENT@", fragment.replace("@DEPTH@", str(depth))))
            subprocess.run(["iverilog", "-g2012", f"-Pbench.AxiDataWidth={width}",
                            "-o", src.with_suffix(".vvp"), src], check=True)

    def run_case(self, *args, width=512, depth=32, valid=True):
        proc = subprocess.run(["vvp", self.tmp / f"bench-{width}-{depth}.vvp", *args],
                              text=True, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode == 0, valid, proc.stdout[-500:] + proc.stderr)
        return proc.stdout.splitlines()

    def verify(self, lines, width, depth, gap, latency):
        expected = []
        ready = start = 0
        for k in range(1, 46):
            start += {5: 2, 12: 20}.get(k, 0)
            cycle = max(ready, start)
            time = 25 + 10 * cycle
            strobe = 0x35 if k % 2 else (1 << (width // 8)) - 1
            expected.append((cycle, time, "W" if k % 2 else "R", k << 6, strobe, cycle - start))
            ready, start = cycle + gap, cycle + 1
        grants = [int(s.split()[1]) for s in lines if s.startswith("GRANT ")]
        data = [s.split()[1:] for s in lines if s.startswith("DATA ")]
        self.assertEqual(grants, [r[1] for r in expected])
        self.assertEqual(data, [[str(r[1]+10*latency), f"{k:02x}" * (width//8)]
                                for k, r in enumerate(expected, 1)])
        if width != 512:
            self.assertFalse(any(s.startswith("WINGNUT_") for s in lines))
            return
        self.assertIn(f"WINGNUT_CONFIG depth={depth} gap={gap} latency={latency}", lines)
        accepts = [s for s in lines if s.startswith("WINGNUT_ACCEPT ")]
        responses = [s for s in lines if s.startswith("WINGNUT_RESPONSE ")]
        self.assertEqual(accepts, [
            f"WINGNUT_ACCEPT cycle={c} time={t} rw={rw} addr={a:010x} strb={s:016x} "
            f"gap={gap} latency={latency} stalls={n}" for c,t,rw,a,s,n in expected])
        self.assertEqual(responses, [
            f"WINGNUT_RESPONSE cycle={r[0]+latency} time={r[1]+10*latency}" for r in expected])

    def test_all_operating_points(self):
        for gap in (1, 4, 16):
            for latency in (1, 8, 32):
                with self.subTest(gap=gap, latency=latency):
                    lines = self.run_case(f"+wingnut_gap={gap}", f"+wingnut_latency={latency}")
                    self.verify(lines, 512, 32, gap, latency)

    def test_stock_and_narrow(self):
        self.verify(self.run_case(depth=1), 512, 1, 1, 1)
        self.verify(self.run_case("+wingnut_gap=16", "+wingnut_latency=32", width=64),
                    64, 1, 1, 1)

    def test_reset_flushes_pending_response_and_cooldown(self):
        lines = self.run_case("+reset_case", "+wingnut_gap=16", "+wingnut_latency=32")
        self.assertEqual([s for s in lines if s.startswith("GRANT ")], ["GRANT 25", "GRANT 65"])
        self.assertEqual([s for s in lines if s.startswith("DATA ")], ["DATA 385 " + "03" * 64])
        self.assertIn("WINGNUT_RESPONSE cycle=32 time=385", lines)
        self.assertEqual(sum(s.endswith("stalls=0") for s in lines), 2)

    def test_invalid_controls(self):
        for arg in ("+wingnut_gap=0", "+wingnut_gap=4oops", "+wingnut_latency=2",
                    "+wingnut_latency", "+wingnut_latency=32"):
            with self.subTest(arg=arg):
                self.run_case(arg, depth=1, valid=False)
