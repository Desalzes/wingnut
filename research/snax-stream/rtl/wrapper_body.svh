  // EXP-070. Preserve the generated port types and the common streamer.
  // Core CSR addresses arrive already rebased by 960. Only CSR reads reply.
  logic [31:0] status, status_data, stream_rsp;
  logic status_pending, stream_ready, stream_valid, busy, fire;
  wire local_select = snax_req_addr_i >= 13;
  wire local_ready = !status_pending && !stream_valid;
  assign snax_req_ready_o = local_select ? local_ready : stream_ready && !status_pending;
  wire accepted = snax_req_valid_i && snax_req_ready_o;
  wire write_csr = accepted && snax_req_write_i;
  wire mode_we = write_csr && snax_req_addr_i == 13;
  assign snax_rsp_valid_o = status_pending || stream_valid;
  assign snax_rsp_data_o = status_pending ? status_data : stream_rsp;
  assign snax_barrier_o = 0;

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      status_pending <= 0;
      status_data <= 0;
    end else begin
      if (status_pending && snax_rsp_ready_i) status_pending <= 0;
      if (accepted && local_select && !snax_req_write_i) begin
        status_pending <= 1;
        status_data <= status;
      end
    end
  end

  logic [63:0] to_tile, from_tile;
  logic to_valid, to_ready, from_valid, from_ready;
  tcdm_req_t [1:0] mover_req;
  tcdm_rsp_t [1:0] mover_rsp;
  wire gate_valid, gate_ready;
  wire tcdm_req_t [1:0] tcdm_req_o = snax_tcdm_req_o;
  wire tcdm_rsp_t [1:0] tcdm_rsp_i = snax_tcdm_rsp_i;

  always_comb begin
    snax_tcdm_req_o = mover_req;
    snax_tcdm_req_o[0].q_valid = gate_valid;
    mover_rsp = snax_tcdm_rsp_i;
    mover_rsp[0].q_ready = gate_ready;
  end

  snax_alu_streamer_wrapper #(
    .tcdm_req_t(tcdm_req_t), .tcdm_rsp_t(tcdm_rsp_t),
    .TCDMDataWidth(DataWidth), .TCDMNumPorts(SnaxTcdmPorts), .TCDMAddrWidth(TCDMAddrWidth)
  ) i_stream (
    .clk_i, .rst_ni, .wn_busy_o(busy), .wn_fire_o(fire),
    .acc2stream_0_data_i(from_tile), .acc2stream_0_valid_i(from_valid),
    .acc2stream_0_ready_o(from_ready), .stream2acc_0_data_o(to_tile),
    .stream2acc_0_valid_o(to_valid), .stream2acc_0_ready_i(to_ready),
    .tcdm_req_o(mover_req), .tcdm_rsp_i(mover_rsp),
    .csr_req_bits_data_i(snax_req_data_i), .csr_req_bits_addr_i(snax_req_addr_i),
    .csr_req_bits_write_i(snax_req_write_i),
    .csr_req_valid_i(snax_req_valid_i && !local_select && !status_pending),
    .csr_req_ready_o(stream_ready), .csr_rsp_bits_data_o(stream_rsp),
    .csr_rsp_valid_o(stream_valid), .csr_rsp_ready_i(snax_rsp_ready_i && !status_pending)
  );

  wn_attachment i_wn (
    .clk_i, .rst_ni, .mode_we, .mode(snax_req_data_i[0]), .start(fire),
    .mover_busy(busy), .status,
    .rd_valid(mover_req[0].q_valid), .rd_ready(tcdm_rsp_i[0].q_ready),
    .rd_rsp(tcdm_rsp_i[0].p_valid), .rd_addr(mover_req[0].q.addr),
    .rd_strb(mover_req[0].q.strb), .rd_q_valid(gate_valid), .rd_q_ready(gate_ready),
    .wr_valid(mover_req[1].q_valid), .wr_ready(tcdm_rsp_i[1].q_ready),
    .wr_rsp(tcdm_rsp_i[1].p_valid), .wr_addr(mover_req[1].q.addr),
    .wr_strb(mover_req[1].q.strb), .wr_data(mover_req[1].q.data),
    .in_valid(to_valid), .in_data(to_tile), .in_ready(to_ready),
    .out_valid(from_valid), .out_data(from_tile), .out_ready(from_ready)
  );

  integer csr_log, csr_edge = 0;
  initial begin
    if (SnaxTcdmPorts != 2 || DataWidth != 64 || TCDMAddrWidth != 17)
      $fatal(1, "Unexpected attachment geometry");
    csr_log = $fopen("logs/wn_csr.trace", "w");
    if (!csr_log) $fatal(1, "missing CSR log");
  end
  always @(posedge clk_i) begin
    csr_edge = csr_edge + 1;
    if (rst_ni) begin
      if (fire != (write_csr && snax_req_addr_i == 10 && snax_req_data_i == 1))
        $fatal(1, "Start and config fire disagree");
      if (status[2] || (write_csr && status[0]) || (mode_we && snax_req_data_i > 1))
        $fatal(1, "invalid mode, status or reconfiguration");
      if (accepted && (snax_req_addr_i > 14 ||
          (local_select && (snax_req_write_i != (snax_req_addr_i == 13)))))
        $fatal(1, "unexpected CSR");
      if (accepted) $fdisplay(csr_log, "Q %0d %0d %0d %08x", csr_edge,
          snax_req_addr_i + 960, snax_req_write_i, snax_req_write_i ? snax_req_data_i : 0);
      if (snax_rsp_valid_o && snax_rsp_ready_i)
        $fdisplay(csr_log, "R %0d %08x", csr_edge, snax_rsp_data_o);
      for (int port = 0; port < 2; ++port)
        if (tcdm_req_o[port].q_valid &&
           (tcdm_req_o[port].q.write != (port == 1) ||
            tcdm_req_o[port].q.amo != reqrsp_pkg::AMONone || tcdm_req_o[port].q.user != '0))
          $fatal(1, "invalid direction, priority or AMO");
    end
  end
  final begin
    $fdisplay(csr_log, "END %0d", csr_edge);
    $fclose(csr_log);
  end
