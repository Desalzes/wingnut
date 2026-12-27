  // EXP-073, passive pre-edge taps inside testharness. IDs 0/1 are the two
  // CPU masters, 2/3 physical accelerator, 4 narrow SoC, 5 wide DMA.
`define WNO_C i_snax_alu_cluster.i_cluster
`define WNO_A i_snax_alu_cluster.i_snax_core_0_acc_0_snax_alu
`define WNO_TAP(ID, REQ, RSP) \
    if (REQ.q_valid) \
      $fdisplay(wno_fd, "Q %0d %0d %0d %05x %0d %x %x %0d %0d", wno_edge, ID, \
                RSP.q_ready, REQ.q.addr, REQ.q.write, REQ.q.strb, REQ.q.data, \
                REQ.q.amo, REQ.q.user); \
    if (RSP.p_valid) \
      $fdisplay(wno_fd, "P %0d %0d %x", wno_edge, ID, RSP.p.data);

  integer wno_fd, wno_edge = 0;
  wire [34:0] wno_state = {`WNO_A.pack_status, `WNO_A.pack_start,
                           `WNO_A.pack_active, `WNO_A.pack_error};
  logic [34:0] wno_prev = '1;
  initial begin
    wno_fd = $fopen("logs/wn_owners.trace", "w");
    if (wno_fd == 0) $fatal(1, "missing owner log");
    if ($size(`WNO_C.tcdm_req) != 2 || $size(`WNO_C.snax_tcdm_req_i) != 2 ||
        $bits(`WNO_C.tcdm_req[0].q.user) != 3 || $bits(`WNO_C.tcdm_req[0].q.addr) != 17 ||
        $bits(`WNO_C.tcdm_req[0].q.data) != 64 || $bits(`WNO_C.ext_dma_req.q.data) != 512)
      $fatal(1, "unexpected TCDM geometry");
    $fdisplay(wno_fd, "OWN1");
  end

  always @(posedge clk_i) begin
    wno_edge = wno_edge + 1;
    if (!rst_ni) begin
      $fdisplay(wno_fd, "RESET %0d", wno_edge);
      wno_prev <= '1;
    end else begin
      if (wno_state != wno_prev || `WNO_A.pack_active || `WNO_A.pack_start || `WNO_A.pack_error)
        $fdisplay(wno_fd, "S %0d %08x %0d %0d %0d", wno_edge, `WNO_A.pack_status,
                  `WNO_A.pack_start, `WNO_A.pack_active, `WNO_A.pack_error);
      wno_prev <= wno_state;
      // Compare selected requests and responses all the way to the interconnect.
      // No inactive offer, grant or response is allowed, even on a stall.
      for (int p = 0; p < 2; ++p) begin
        if (`WNO_A.pack_active) begin
          if (`WNO_C.snax_tcdm_req_i[p] !== `WNO_A.pack_req[p] ||
              `WNO_C.snax_tcdm_rsp_o[p] !== `WNO_A.pack_rsp[p] ||
              `WNO_A.mover_req[p].q_valid || `WNO_A.tcdm_req_o[p].q_valid ||
              `WNO_A.tcdm_rsp_i[p] !== '0 || `WNO_A.mover_rsp[p] !== '0)
            $fdisplay(wno_fd, "X %0d %0d pack", wno_edge, p);
        end else begin
          if (`WNO_C.snax_tcdm_req_i[p] !== `WNO_A.tcdm_req_o[p] ||
              `WNO_C.snax_tcdm_rsp_o[p] !== `WNO_A.tcdm_rsp_i[p] ||
              `WNO_A.pack_req[p].q_valid || `WNO_A.pack_rsp[p] !== '0)
            $fdisplay(wno_fd, "X %0d %0d mover", wno_edge, p);
        end
      end
      `WNO_TAP(0, `WNO_C.tcdm_req[0], `WNO_C.tcdm_rsp[0])
      `WNO_TAP(1, `WNO_C.tcdm_req[1], `WNO_C.tcdm_rsp[1])
      `WNO_TAP(2, `WNO_C.snax_tcdm_req_i[0], `WNO_C.snax_tcdm_rsp_o[0])
      `WNO_TAP(3, `WNO_C.snax_tcdm_req_i[1], `WNO_C.snax_tcdm_rsp_o[1])
      `WNO_TAP(4, `WNO_C.axi_soc_req, `WNO_C.axi_soc_rsp)
      `WNO_TAP(5, `WNO_C.ext_dma_req, `WNO_C.ext_dma_rsp)
    end
  end
  final begin
    $fdisplay(wno_fd, "END %0d", wno_edge);
    $fclose(wno_fd);
  end
`undef WNO_TAP
`undef WNO_A
`undef WNO_C
