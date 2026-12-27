// Optional read-only observer for Snitch 8142c0f, cfg/default.json.
// Compile as one additional source in a separate model. No DUT writes.
module wingnut_tcdm_observer #(
  parameter type Req = logic, Rsp = logic, BankReq = logic, BankRsp = logic,
                 WideReq = logic, WideRsp = logic
) (
  input logic clk_i, rst_ni,
  input Req [25:0] req,
  input Rsp [25:0] rsp,
  input logic [25:0][4:0] selected,
  input BankReq [3:0][7:0] narrow_req,
  input BankRsp [3:0][7:0] narrow_rsp, downstream_rsp,
  input WideReq [3:0] dma_req, ext_req,
  input WideRsp [3:0] dma_rsp,
  input logic [24:0] delayed_valid, delayed_blocked,
  input logic [4:0] delayed_valid_count, delayed_blocked_count
);
  integer fd;
  initial begin
    fd = $fopen("wingnut-tcdm.log", "w");
    if (fd == 0) $fatal(1, "Cannot open wingnut-tcdm.log");
    $fwrite(fd, "wingnut-tcdm-v1\n");
  end

  // Sample the pre-NBA edge. Port 25 is the extra narrow SoC request.
  always @(posedge clk_i) begin
    automatic logic [25:0] valid, granted;
    automatic logic [25:0][4:0] banks;
    automatic logic [31:0] demand, ready, downstream;
    automatic logic [3:0] dma, dma_grant, external;
    if (!rst_ni) begin
      $fwrite(fd, "R %0t\n", $time);
    end else begin
      for (int p = 0; p < 26; p++) begin
        valid[p] = req[p].q_valid;
        granted[p] = valid[p] && rsp[p].q_ready;
        banks[p] = valid[p] ? req[p].q.addr[7:3] : '0;
        if (valid[p] && banks[p] !== selected[p])
          $fatal(1, "Unexpected TCDM bank select on port %0d", p);
      end
      for (int g = 0; g < 4; g++) begin
        dma[g] = dma_req[g].q_valid;
        dma_grant[g] = dma[g] && dma_rsp[g].q_ready;
        external[g] = ext_req[g].q_valid;
        for (int j = 0; j < 8; j++) begin
          demand[8*g+j] = narrow_req[g][j].q_valid;
          ready[8*g+j] = narrow_rsp[g][j].q_ready;
          downstream[8*g+j] = downstream_rsp[g][j].q_ready;
        end
      end
      $fwrite(fd, "T %0t %h %h %h %h %h %h %h %h %h %h %h %h %h\n",
              $time, valid, granted, banks, demand, ready, downstream, dma, dma_grant,
              external, delayed_valid, delayed_blocked, delayed_valid_count, delayed_blocked_count);
    end
    $fflush(fd);
  end
endmodule

bind snitch_cluster wingnut_tcdm_observer #(
  .Req(tcdm_req_t), .Rsp(tcdm_rsp_t),
  .BankReq(mem_req_t), .BankRsp(mem_rsp_t),
  .WideReq(mem_dma_req_t), .WideRsp(mem_dma_rsp_t)
) i_wingnut_tcdm_observer (
  .clk_i(clk_i), .rst_ni(rst_ni),
  .req({soc_tcdm_req_resized, tcdm_req}),
  .rsp({soc_tcdm_rsp_resized, tcdm_rsp}),
  .selected(i_tcdm_interconnect.i_tcdm_internal_interconnect.bank_select),
  .narrow_req(ic_req), .narrow_rsp(ic_rsp),
  .downstream_rsp({gen_tcdm_super_bank[3].amo_rsp, gen_tcdm_super_bank[2].amo_rsp,
                   gen_tcdm_super_bank[1].amo_rsp, gen_tcdm_super_bank[0].amo_rsp}),
  .dma_req(sb_dma_req), .dma_rsp(sb_dma_rsp), .ext_req(sb_ext_req),
  .delayed_valid(flat_acc), .delayed_blocked(flat_con),
  .delayed_valid_count(tcdm_events.inc_accessed), .delayed_blocked_count(tcdm_events.inc_congested)
);
