// Exhaustive 65,536-input testbench; requires Icarus Verilog.
module tb_adder8;
  reg [7:0] a, b;
  wire [8:0] ref_sum, ripple_sum;
  integer i, j;
  adder8_reference reference_dut(.a(a), .b(b), .sum(ref_sum));
  adder8_ripple ripple_dut(.a(a), .b(b), .sum(ripple_sum));
  initial begin
    for (i = 0; i < 256; i = i + 1)
      for (j = 0; j < 256; j = j + 1) begin
        a = i; b = j; #1;
        if (ref_sum !== (i+j) || ripple_sum !== ref_sum) begin
          $display("FAIL a=%0d b=%0d ref=%0d ripple=%0d", i,j,ref_sum,ripple_sum);
          $fatal(1);
        end
      end
    $display("PASS: all 65536 input pairs");
    $finish;
  end
endmodule
