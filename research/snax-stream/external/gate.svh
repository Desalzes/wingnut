  // EXP-070. Hold the AXI adapter and the DPI side effects at the same boundary.
  // Reads are combinational. The native memory writes on valid alone.
  int unsigned wn_gap;
  int unsigned wn_edge = 0;
  int unsigned wn_left;
  int wn_fd;
  logic wn_held;
  req_t wn_saved;

  initial begin
    string token;
    if ((WnWide && DataWidth != 512) || (!WnWide && DataWidth != 64))
      $fatal(1, "Unexpected external memory width");
    wn_gap = 0;
    if (WnWide) begin
      if (!$value$plusargs("wn_gap=%d", wn_gap) || !$value$plusargs("wn_gap=%s", token))
        $fatal(1, "Missing +wn_gap");
      if (!(token == "0" || token == "1" || token == "4" || token == "16") ||
          token != $sformatf("%0d", wn_gap))
        $fatal(1, "Invalid +wn_gap");
      wn_fd = $fopen("logs/wn_wide.trace", "w");
    end else begin
      wn_fd = $fopen("logs/wn_narrow.trace", "w");
    end
    if (wn_fd == 0) $fatal(1, "Cannot open external memory trace");
    $fdisplay(wn_fd, "CONFIG %0d %0d", DataWidth, wn_gap);
    $fflush(wn_fd);
  end

  if (WnWide) begin : gen_wn_wide
    // Zero is the native bypass. Gap one permits every non-reset edge.
    wire allow = (wn_gap == 0) || (rst_ni && wn_left == 0);
    assign regb.addr  = req_i.addr;
    assign regb.write = req_i.write;
    assign regb.wdata = req_i.wdata;
    assign regb.wstrb = req_i.wstrb;
    assign regb.valid = req_i.valid && allow;
    assign regb.ready = allow;
  end else begin : gen_wn_narrow
    `REG_BUS_ASSIGN_FROM_REQ(regb, req_i)
    assign regb.ready = 1;
  end

  always_ff @(posedge clk_i) begin
    wn_edge <= wn_edge + 1;
    if (!rst_ni) begin
      wn_left <= 0;
      wn_held <= 0;
      $fdisplay(wn_fd, "RESET %0d", wn_edge + 1);
      $fflush(wn_fd);
    end else begin
      if (regb.valid !== (req_i.valid && regb.ready))
        $fatal(1, "External memory grant disagreement");
      if (wn_held && (req_i.valid !== 1'b1 || req_i.addr !== wn_saved.addr ||
                      req_i.write !== wn_saved.write ||
                      (wn_saved.write && (req_i.wstrb !== wn_saved.wstrb ||
                                          req_i.wdata !== wn_saved.wdata))))
        $fatal(1, "External memory request changed under stall");
      wn_held <= req_i.valid && !regb.ready;
      if (req_i.valid && !regb.ready) wn_saved <= req_i;
      if (regb.valid && wn_gap != 0) wn_left <= wn_gap - 1;
      else if (wn_left != 0) wn_left <= wn_left - 1;
      if (req_i.valid) begin
        // REQ edge write ready commit address wstrb wdata rdata.
        // Use the actual valid seen by both original DPI branches as commit.
        $fdisplay(wn_fd, "REQ %0d %0d %0d %0d %h %h %h %h", wn_edge + 1,
                  regb.write, regb.ready, regb.valid, regb.addr, regb.wstrb,
                  regb.wdata, (regb.valid && !regb.write) ? regb.rdata : '0);
        $fflush(wn_fd);
      end
    end
  end

  final $fclose(wn_fd);
