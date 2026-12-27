// Standalone test of the patched DPI memory with the stock register interface.
module memory_test;
  `include "register_interface/typedef.svh"
  `REG_BUS_TYPEDEF_ALL(wide, logic [47:0], logic [511:0], logic [63:0])
  `REG_BUS_TYPEDEF_ALL(narrow, logic [47:0], logic [63:0], logic [7:0])
  import "DPI-C" function int count_writes(input int bytes);
  bit clk, rst_n;
  wide_req_t w;
  wide_rsp_t wr;
  narrow_req_t n;
  narrow_rsp_t nr;

  tb_memory_regbus #(.AddrWidth(48), .DataWidth(512), .WnWide(1),
                     .req_t(wide_req_t), .rsp_t(wide_rsp_t))
    wide_port(.clk_i(clk), .rst_ni(rst_n), .req_i(w), .rsp_o(wr));
  tb_memory_regbus #(.AddrWidth(48), .DataWidth(64), .WnWide(0),
                     .req_t(narrow_req_t), .rsp_t(narrow_rsp_t))
    narrow_port(.clk_i(clk), .rst_ni(rst_n), .req_i(n), .rsp_o(nr));

  int narrow_writes = 0;
  task automatic tick(input bit expect_ready, input int expected_writes);
    #1;
    if (rst_n && wr.ready !== expect_ready) $fatal(1, "wrong ready");
    if (!nr.ready || nr.error || wr.error) $fatal(1, "unexpected response");
    if (rst_n && n.valid && n.write) narrow_writes++;
    clk = 1;
    #1;
    if (count_writes(64) != expected_writes || count_writes(8) != narrow_writes)
      $fatal(1, "wrong number of DPI writes");
    clk = 0;
    n.wdata++;
  endtask

  initial begin
    int gap, distance;
    logic [511:0] expected;
    if (!$value$plusargs("wn_gap=%d", gap)) gap = 0;
    distance = gap == 0 ? 1 : gap;
    w = '{addr:48'h21, write:1, valid:1, wdata:{64{8'hf3}}, wstrb:64'h8000000000000001};
    n = '{addr:48'h100, write:1, valid:1, wdata:64'h1000, wstrb:'1};
    rst_n = 0;
    tick(0, 0);
    rst_n = 1;
    tick(1, 1);
    w.wdata = {64{8'h6c}};
    w.wstrb = 64'h4000000000000002;
    for (int i = 1; i < distance; i++) begin
      if (i == 2 && $test$plusargs("bad_hold")) w.wdata[0] = 1;
      if (i == 2 && $test$plusargs("drop_valid")) w.valid = 0;
      tick(0, 1);
    end
    tick(1, 2);
    w.write = 0;
    for (int i = 1; i < distance; i++) begin
      // These write FIFO fields are don't-care for a read.
      w.wdata++;
      w.wstrb++;
      tick(0, 2);
    end
    expected = {16'hf36c, 480'b0, 16'h6cf3};
    #1;
    if (wr.rdata !== expected) $fatal(1, "wrong sampled read");
    tick(1, 2);
    w.write = 1;
    w.valid = distance > 1;
    tick(distance == 1, 2);
    rst_n = 0;
    tick(0, 2);
    rst_n = 1;
    w = '{addr:48'h40, write:1, valid:1, wdata:'1, wstrb:'1};
    tick(1, 3);
    w.valid = 0;
    for (int i = 1; i <= 16; i++) tick(i >= distance, 3);
    w.valid = 1;
    w.write = 0;
    n.write = 0;
    #1;
    if (wr.rdata !== '1 || nr.rdata !== n.wdata - 1) $fatal(1, "wrong read after idle");
    tick(1, 3);
    $display("external port test passed");
    $finish;
  end
endmodule
