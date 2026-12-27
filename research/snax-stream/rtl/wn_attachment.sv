// SPDX-License-Identifier: Apache-2.0
// EXP-070. One job per global reset. Only the read Q handshake is qualified.
// Connect both P channels, the write Q channel and all Q payloads straight
// through. Observe actual SRAM writes separately, since P is a delayed grant.
module wn_attachment (
    input  logic clk_i, rst_ni,
    input  logic mode_we, mode, start, mover_busy,
    output logic [31:0] status,

    input  logic rd_valid, rd_ready, rd_rsp,
    input  logic [16:0] rd_addr,
    input  logic [7:0] rd_strb,
    output logic rd_q_valid, rd_q_ready,

    input  logic wr_valid, wr_ready, wr_rsp,
    input  logic [16:0] wr_addr,
    input  logic [7:0] wr_strb,
    input  logic [63:0] wr_data,

    input  logic in_valid,
    input  logic [63:0] in_data,
    output logic in_ready,
    output logic out_valid,
    output logic [63:0] out_data,
    input  logic out_ready
);
    localparam logic [11:0] INPUTS = 12'd2112;
    localparam logic [8:0] OUTPUTS = 9'd256;

    logic configured, streaming, started, done, error, saw_busy;
    logic [11:0] reads, takes;
    logic [8:0] puts, writes;
    logic [5:0] slot;
    logic rd_locked, wr_locked, rd_pending, wr_pending;
    logic [63:0] held_write;
    logic tile_ready, tile_valid;
    logic signed [17:0] result;

    assign status = {28'b0, streaming, error, done, started};
    wire live = started && !done;
    ternary_tile i_tile (
        .clk(clk_i), .rst(!live),
        .i_valid(in_valid && live), .i_data(in_data), .i_ready(tile_ready),
        .o_valid(tile_valid), .o_data(result), .o_ready(out_ready && live)
    );
    assign in_ready = live && tile_ready;
    assign out_valid = live && tile_valid;
    assign out_data = {{46{result[17]}}, result};

    wire take = in_ready && in_valid;
    wire put = out_ready && out_valid;
    // Includes the last read granted, whose response arrives on this edge.
    // With a shared fall-through FIFO, take can retire that response now.
    wire [11:0] owed = reads - takes;
    wire [8:0] buffered = puts - writes;
    wire [11:0] limit = streaming ? 12'd8 : 12'd1;
    // Slot tracks the next request. While slot 1's header is owed, the
    // tile is still ready on the header retirement edge. Do not replace it.
    wire header_owed = slot == 6'd1 && owed != 0;
    wire permit = live && !error && reads < INPUTS && (owed < limit || take)
                  && (streaming || (in_ready && !header_owed));
    wire expose = rd_locked || permit;
    assign rd_q_valid = rd_valid && expose;
    assign rd_q_ready = rd_ready && expose;
    wire read_fire = rd_q_valid && rd_ready;
    wire write_fire = wr_valid && wr_ready;

    // No configurable channels, repeats, data extensions or extra cuts.
    // The writer FIFO is registered. Count both port responses, including
    // the delayed write pulse, before publishing completion.
    wire [16:0] expect_r = 17'h04100 + {2'b0, reads, 3'b0};
    wire [16:0] expect_w = 17'h08300 + {5'b0, writes, 3'b0};
    wire invalid = (mode_we && (configured || started || mover_busy))
        || (start && (!configured || started || mover_busy || mode_we))
        || (!live && (rd_valid || wr_valid || in_valid || mover_busy))
        || (rd_rsp != rd_pending) || (wr_rsp != wr_pending)
        || (rd_locked && !rd_valid)
        || (wr_locked && (!wr_valid || wr_data != held_write))
        || (rd_valid && (reads == INPUTS || rd_addr != expect_r || rd_strb != 8'hff))
        || (wr_valid && (writes == OUTPUTS || wr_addr != expect_w || wr_strb != 8'hff
                         || buffered == 0 || wr_data[63:18] != {46{wr_data[17]}}))
        || (in_valid != (owed != 0)) || (owed > limit)
        || (rd_locked && owed >= limit)
        || (out_valid && (takes != INPUTS || puts == OUTPUTS))
        || (buffered > 9'd8) || (put && buffered == 9'd8);
    wire drained = live && saw_busy && !mover_busy
        && reads == INPUTS && takes == INPUTS && puts == OUTPUTS && writes == OUTPUTS
        && !rd_pending && !wr_pending && !rd_locked && !wr_locked
        && !rd_valid && !wr_valid && !in_valid && !out_valid;

    always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) begin
            configured <= 0;
            streaming <= 0;
            started <= 0;
            done <= 0;
            error <= 0;
            saw_busy <= 0;
            reads <= 0;
            takes <= 0;
            puts <= 0;
            writes <= 0;
            slot <= 0;
            rd_locked <= 0;
            wr_locked <= 0;
            rd_pending <= 0;
            wr_pending <= 0;
            held_write <= 0;
        end else begin
            if (invalid) error <= 1;
            if (mode_we && !configured && !invalid && !error) begin
                configured <= 1;
                streaming <= mode;
            end
            if (start && !invalid && !error) started <= 1;
            if (live && mover_busy) saw_busy <= 1;
            if (drained && !invalid && !error) done <= 1;
            rd_locked <= rd_q_valid && !rd_ready;
            wr_locked <= wr_valid && !wr_ready;
            if (wr_valid && !wr_ready) held_write <= wr_data;
            rd_pending <= read_fire;
            wr_pending <= write_fire;
            if (read_fire) begin
                reads <= reads + 1'b1;
                slot <= slot == 6'd32 ? 6'd0 : slot + 1'b1;
            end
            if (take) takes <= takes + 1'b1;
            if (put) puts <= puts + 1'b1;
            if (write_fire) writes <= writes + 1'b1;
        end
    end
endmodule
