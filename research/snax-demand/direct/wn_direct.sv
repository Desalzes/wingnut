// SPDX-License-Identifier: Apache-2.0
// Fixed EXP-077 traversal. One command per reset, one edge per granted reply.
module wn_direct #(parameter bit CHAIN = 0) (
    input logic clk_i, rst_ni, mode_we, mode,
    output logic start, mover_busy,
    output logic [31:0] status,

    input logic [31:0] csr_addr, csr_data,
    input logic csr_write, csr_valid, rsp_ready,
    output logic csr_ready, rsp_valid,
    output logic [31:0] rsp_data,

    input logic rd_ready, rd_rsp, wr_ready, wr_rsp,
    output logic rd_valid, rd_q_valid, rd_q_ready, wr_valid,
    output logic [16:0] rd_addr, wr_addr,
    output logic [7:0] rd_strb, wr_strb,
    output logic [63:0] wr_data,

    input logic [63:0] in_data,
    output logic in_valid, in_ready, out_valid, out_ready,
    output logic [63:0] out_data
);
    logic configured, started, done, error, was_live;
    logic [31:0] elapsed;
    wire live = started && !done;
    assign status = {28'b0, configured, error, done, started};
    assign mover_busy = live;

    // Same generated manager, start handshake, busy and elapsed CSRs as S.
    wire [31:0] src, src_hi, inputs_n, src_step, dst, dst_hi, outputs_n, dst_step;
    wire config_valid;
    snax_alu_ReqRspManager csrManager (
        .clock(clk_i), .reset(!rst_ni),
        .io_reqRspIO_req_ready(csr_ready), .io_reqRspIO_req_valid(csr_valid),
        .io_reqRspIO_req_bits_addr(csr_addr), .io_reqRspIO_req_bits_data(csr_data),
        .io_reqRspIO_req_bits_write(csr_write), .io_reqRspIO_req_bits_strb('1),
        .io_reqRspIO_rsp_ready(rsp_ready), .io_reqRspIO_rsp_valid(rsp_valid),
        .io_reqRspIO_rsp_bits_data(rsp_data),
        .io_readWriteRegIO_ready(!live), .io_readWriteRegIO_valid(config_valid),
        .io_readWriteRegIO_bits_0(src), .io_readWriteRegIO_bits_1(src_hi),
        .io_readWriteRegIO_bits_3(inputs_n), .io_readWriteRegIO_bits_4(src_step),
        .io_readWriteRegIO_bits_5(dst), .io_readWriteRegIO_bits_6(dst_hi),
        .io_readWriteRegIO_bits_8(outputs_n), .io_readWriteRegIO_bits_9(dst_step),
        .io_readOnlyReg_0({31'b0,live}), .io_readOnlyReg_1(elapsed)
    );
    assign start = !live && config_valid;

    // Spatial strides (2,7) are programmed but have no output on this
    // single-lane manager. Check them at acceptance along with the sequence.
    logic [3:0] programmed;
    wire command = csr_valid && csr_ready && csr_write;
    wire setup = command && csr_addr < 10;
    wire geometry = src == 32'h10004100 && src_hi == 0 && inputs_n == 2112 && src_step == 8
                 && dst == 32'h10008300 && dst_hi == 0 && outputs_n == 256 && dst_step == 8;

    wire tile_ready, tile_valid;
    wire signed [17:0] result;
    ternary_tile i_tile (
        .clk(clk_i), .rst(!live),
        .i_valid(in_valid && live), .i_data(in_data), .i_ready(tile_ready),
        .o_valid(tile_valid), .o_data(result), .o_ready(out_ready && live)
    );
    assign in_valid = rd_rsp;
    assign in_ready = live && tile_ready;
    assign out_valid = live && tile_valid;
    assign out_data = {{46{result[17]}}, result};
    assign out_ready = live && wr_ready;

    logic [11:0] takes;
    logic [5:0] slot;
    logic [8:0] writes;
    logic rd_pending, wr_pending;
    wire take = in_valid && in_ready;
    // The cursor advances on consumption only. A stalled replacement
    // becomes an ordinary same-address offer on the next edge.
    wire replace_now = CHAIN && take && slot != 0;
    wire [11:0] cursor = takes + {11'b0, replace_now};
    assign rd_valid = in_ready && (!rd_pending || replace_now) && cursor < inputs_n[11:0];
    assign rd_q_valid = rd_valid;
    assign rd_q_ready = rd_ready && rd_valid;
    assign rd_addr = src[16:0] + cursor * src_step[16:0];
    assign rd_strb = 8'hff;

    assign wr_valid = out_valid;
    assign wr_data = out_data;
    assign wr_addr = dst[16:0] + writes * dst_step[16:0];
    assign wr_strb = 8'hff;

    wire invalid = (setup && (configured || csr_addr != {28'b0, programmed} ||
                     ((csr_addr == 2 || csr_addr == 7) && csr_data != 8)))
        || (command && !setup && (!start || csr_data != 1))
        || (mode_we && (!mode || configured || programmed != 10 || !geometry))
        || (start && (!configured || started || !geometry))
        || (rd_rsp != rd_pending) || (wr_rsp != wr_pending)
        || (rd_rsp && !in_ready)
        || (wr_valid && (takes != inputs_n[11:0] || writes >= outputs_n[8:0]));

    always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) begin
            configured <= 0;
            started <= 0;
            done <= 0;
            error <= 0;
            programmed <= 0;
            was_live <= 0;
            elapsed <= 0;
            takes <= 0;
            slot <= 0;
            writes <= 0;
            rd_pending <= 0;
            wr_pending <= 0;
        end else begin
            if (invalid) error <= 1;
            if (setup) programmed <= programmed + 1'b1;
            if (mode_we && !invalid && !error) configured <= mode;
            if (start && !invalid && !error) started <= 1;
            was_live <= live;
            if (live) elapsed <= was_live ? elapsed + 1'b1 : 0;
            rd_pending <= rd_q_ready;
            wr_pending <= wr_valid && wr_ready;
            if (take) begin
                takes <= takes + 1'b1;
                slot <= slot == 32 ? 0 : slot + 1'b1;
            end
            if (wr_valid && wr_ready) writes <= writes + 1'b1;
            if (live && wr_rsp && wr_pending && writes == outputs_n[8:0] && !invalid && !error)
                done <= 1;
        end
    end
endmodule
