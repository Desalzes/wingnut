  // EXP-077. Preserve the physical port mux and the pre-edge trace taps.
  wire [16:0] rd_addr, wr_addr;
  wire [7:0] rd_strb, wr_strb;
  wire rd_valid, wr_valid;
  wire [63:0] wr_data;
  assign to_tile = tcdm_rsp_i[0].p.data;
  always_comb begin
    mover_req = '0;
    mover_req[0].q_valid = rd_valid;
    mover_req[0].q.addr = rd_addr;
    mover_req[0].q.strb = rd_strb;
    mover_req[0].q.amo = reqrsp_pkg::AMONone;
    mover_req[1].q_valid = wr_valid;
    mover_req[1].q.addr = wr_addr;
    mover_req[1].q.strb = wr_strb;
    mover_req[1].q.amo = reqrsp_pkg::AMONone;
    mover_req[1].q.write = 1;
    mover_req[1].q.data = wr_data;
  end

  wn_direct #(.CHAIN(1'b@CHAIN@)) i_wn (
    .clk_i, .rst_ni, .mode_we, .mode(snax_req_data_i[0]), .start(fire),
    .mover_busy(busy), .status,
    .csr_addr(snax_req_addr_i), .csr_data(snax_req_data_i), .csr_write(snax_req_write_i),
    .csr_valid(snax_req_valid_i && tile_allowed && !local_select && !status_pending),
    .csr_ready(stream_ready), .rsp_data(stream_rsp), .rsp_valid(stream_valid),
    .rsp_ready(snax_rsp_ready_i && !status_pending),
    .rd_valid, .rd_addr, .rd_strb, .rd_q_valid(gate_valid), .rd_q_ready(gate_ready),
    .rd_ready(tcdm_rsp_i[0].q_ready), .rd_rsp(tcdm_rsp_i[0].p_valid),
    .wr_valid, .wr_addr, .wr_strb, .wr_data,
    .wr_ready(tcdm_rsp_i[1].q_ready), .wr_rsp(tcdm_rsp_i[1].p_valid),
    .in_valid(to_valid), .in_data(to_tile), .in_ready(to_ready),
    .out_valid(from_valid), .out_data(from_tile), .out_ready(from_ready)
  );
