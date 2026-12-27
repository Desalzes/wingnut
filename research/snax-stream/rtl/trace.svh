// SPDX-License-Identifier: Apache-2.0
// Simulation only. Include inside the accelerator wrapper, never the DUT.
// Every sample observes pre-update values. Count *all* posedges from 1.
// The simulation driver must call final() for the end-of-trace footer.
integer wn_trace_fd;
integer wn_trace_edge = 0;
integer wn_trace_rows = 0;
logic [31:0] wn_trace_status = 0;
logic wn_trace_reset_n = 0;
logic wn_trace_follow = 0;

initial begin
    wn_trace_fd = $fopen("logs/wn.trace", "w");
    if (wn_trace_fd == 0) $fatal(1, "cannot create logs/wn.trace");
    $fdisplay(wn_trace_fd, "WN1");
end

always @(posedge clk_i) begin
    wn_trace_edge = wn_trace_edge + 1;
    if (wn_trace_edge == 1 || rst_ni !== wn_trace_reset_n ||
        i_wn.status !== wn_trace_status || wn_trace_follow ||
        (i_wn.status[0] && !i_wn.status[1]) ||
        i_wn.mode_we || i_wn.start || i_wn.mover_busy ||
        i_wn.rd_valid || i_wn.rd_q_valid || i_wn.rd_q_ready || i_wn.rd_rsp ||
        i_wn.wr_valid || i_wn.wr_rsp || i_wn.in_ready || i_wn.in_valid || i_wn.out_valid ||
        tcdm_req_o[0].q_valid || tcdm_req_o[1].q_valid ||
        tcdm_rsp_i[0].p_valid || tcdm_rsp_i[1].p_valid) begin
        wn_trace_rows = wn_trace_rows + 1;
        $fdisplay(wn_trace_fd,
            "E %0d %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h",
            wn_trace_edge,
            {rst_ni, i_wn.mode_we, i_wn.mode_we && i_wn.mode, i_wn.start, i_wn.mover_busy},
            i_wn.status,
            {i_wn.rd_valid, i_wn.rd_q_ready, i_wn.rd_q_valid, i_wn.rd_ready, i_wn.rd_rsp},
            i_wn.rd_valid ? i_wn.rd_addr : 17'b0,
            i_wn.rd_valid ? i_wn.rd_strb : 8'b0,
            {i_wn.wr_valid, i_wn.wr_ready, i_wn.wr_rsp},
            i_wn.wr_valid ? i_wn.wr_addr : 17'b0,
            i_wn.wr_valid ? i_wn.wr_strb : 8'b0,
            i_wn.wr_valid ? i_wn.wr_data : 64'b0,
            {tcdm_req_o[0].q_valid, tcdm_rsp_i[0].q_ready,
             tcdm_req_o[0].q_valid && tcdm_req_o[0].q.write, tcdm_rsp_i[0].p_valid},
            tcdm_req_o[0].q_valid ? tcdm_req_o[0].q.addr : 17'b0,
            tcdm_req_o[0].q_valid ? tcdm_req_o[0].q.strb : 8'b0,
            tcdm_req_o[0].q_valid ? tcdm_req_o[0].q.data : 64'b0,
            tcdm_rsp_i[0].p_valid ? tcdm_rsp_i[0].p.data : 64'b0,
            {tcdm_req_o[1].q_valid, tcdm_rsp_i[1].q_ready,
             tcdm_req_o[1].q_valid && tcdm_req_o[1].q.write, tcdm_rsp_i[1].p_valid},
            tcdm_req_o[1].q_valid ? tcdm_req_o[1].q.addr : 17'b0,
            tcdm_req_o[1].q_valid ? tcdm_req_o[1].q.strb : 8'b0,
            tcdm_req_o[1].q_valid ? tcdm_req_o[1].q.data : 64'b0,
            {i_wn.in_valid, i_wn.in_ready, i_wn.out_valid, i_wn.out_ready},
            i_wn.in_valid ? i_wn.in_data : 64'b0,
            i_wn.out_valid ? i_wn.out_data : 64'b0);
    end
    wn_trace_follow = i_wn.mode_we || i_wn.start;
    wn_trace_status = i_wn.status;
    wn_trace_reset_n = rst_ni;
end

final begin
    $fdisplay(wn_trace_fd, "END %0d %0d %h", wn_trace_edge, wn_trace_rows, i_wn.status);
    $fclose(wn_trace_fd);
end
