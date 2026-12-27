  // Passive simulation diagnostic in testharness, alongside banks.svh.
  // Pre-edge state S precedes any receipts on that edge. Data fields are hex.
`define WN_DMA i_snax_alu_cluster.i_cluster.gen_core[1].i_snitch_cc.gen_dma.i_idma_inst64_top
  integer wn_dma_log, wn_dma_edge = 0;
  wire [64:0] wn_dma_state = {`WN_DMA.next_id[0], `WN_DMA.completed_id[0], `WN_DMA.busy_o[0]};
  logic [64:0] wn_dma_prev = 0;

  initial begin
    wn_dma_log = $fopen("logs/wn_dma.trace", "w");
    if (!wn_dma_log) $fatal(1, "missing DMA log");
    if ($bits(`WN_DMA.axi_req_o[0].w.data) != 512 ||
        $bits(`WN_DMA.completed_id[0]) != 32 || $bits(`WN_DMA.next_id[0]) != 32 ||
        $bits(`WN_DMA.busy_o) != 1) $fatal(1, "unexpected DMA configuration");
    $fdisplay(wn_dma_log, "DMA1");
  end

  always @(posedge clk_i) begin
    wn_dma_edge = wn_dma_edge + 1;
    if (!rst_ni) begin
      wn_dma_prev <= 0;
      $fdisplay(wn_dma_log, "RESET %0d", wn_dma_edge);
    end else begin
      if (wn_dma_state != wn_dma_prev)
        $fdisplay(wn_dma_log, "S %0d %x %x %x", wn_dma_edge,
                  `WN_DMA.next_id[0], `WN_DMA.completed_id[0], `WN_DMA.busy_o[0]);
      wn_dma_prev <= wn_dma_state;
      if (`WN_DMA.acc_req_valid_i && `WN_DMA.acc_req_ready_o)
        $fdisplay(wn_dma_log, "Q %0d %x %x %x %x", wn_dma_edge, `WN_DMA.acc_req_i.data_op,
                  `WN_DMA.acc_req_i.id, `WN_DMA.acc_req_i.data_arga, `WN_DMA.acc_req_i.data_argb);
      if (`WN_DMA.acc_res_valid_o && `WN_DMA.acc_res_ready_i)
        $fdisplay(wn_dma_log, "R %0d %x %x %x", wn_dma_edge,
                  `WN_DMA.acc_res_o.id, `WN_DMA.acc_res_o.data, `WN_DMA.acc_res_o.error);
      if (`WN_DMA.idma_fe_req_valid[0] && `WN_DMA.idma_fe_req_ready[0])
        $fdisplay(wn_dma_log, "F %0d %x %x %x", wn_dma_edge,
                  `WN_DMA.idma_fe_req.burst_req.src_addr, `WN_DMA.idma_fe_req.burst_req.dst_addr,
                  `WN_DMA.idma_fe_req.burst_req.length);
      if (`WN_DMA.issue_id[0])
        $fdisplay(wn_dma_log, "N %0d %x %x %x", wn_dma_edge,
                  `WN_DMA.idma_nd_req[0].burst_req.src_addr, `WN_DMA.idma_nd_req[0].burst_req.dst_addr,
                  `WN_DMA.idma_nd_req[0].burst_req.length);
      if (`WN_DMA.axi_req_o[0].aw_valid && `WN_DMA.axi_res_i[0].aw_ready)
        $fdisplay(wn_dma_log, "A %0d %x %x %x %x %x", wn_dma_edge,
                  `WN_DMA.axi_req_o[0].aw.addr, `WN_DMA.axi_req_o[0].aw.id,
                  `WN_DMA.axi_req_o[0].aw.len, `WN_DMA.axi_req_o[0].aw.size, `WN_DMA.axi_req_o[0].aw.burst);
      if (`WN_DMA.axi_req_o[0].w_valid && `WN_DMA.axi_res_i[0].w_ready)
        $fdisplay(wn_dma_log, "W %0d %x %x", wn_dma_edge,
                  `WN_DMA.axi_req_o[0].w.last, `WN_DMA.axi_req_o[0].w.strb);
      if (`WN_DMA.axi_res_i[0].b_valid && `WN_DMA.axi_req_o[0].b_ready)
        $fdisplay(wn_dma_log, "B %0d %x %x", wn_dma_edge,
                  `WN_DMA.axi_res_i[0].b.id, `WN_DMA.axi_res_i[0].b.resp);
      if (`WN_DMA.retire_id[0])
        $fdisplay(wn_dma_log, "T %0d %x %x", wn_dma_edge,
                  `WN_DMA.idma_nd_rsp[0].last, `WN_DMA.idma_nd_rsp[0].error);
    end
  end
  final begin
    $fdisplay(wn_dma_log, "END %0d", wn_dma_edge);
    $fclose(wn_dma_log);
  end
`undef WN_DMA
