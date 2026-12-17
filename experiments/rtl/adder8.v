// Issue #11: two unsigned 8-bit adders with 9-bit sums.
// No clock: these are combinational examples, not cycle-accurate pipelines.
module adder8_reference(input [7:0] a, input [7:0] b, output [8:0] sum);
  assign sum = {1'b0, a} + {1'b0, b};
endmodule

module adder8_ripple(input [7:0] a, input [7:0] b, output [8:0] sum);
  wire [8:0] carry;
  assign carry[0] = 1'b0;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin: bit_stage
      assign sum[i] = a[i] ^ b[i] ^ carry[i];
      assign carry[i+1] = (a[i] & b[i]) | (carry[i] & (a[i] ^ b[i]));
    end
  endgenerate
  assign sum[8] = carry[8];
endmodule
