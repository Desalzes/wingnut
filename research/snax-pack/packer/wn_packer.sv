// SPDX-License-Identifier: Apache-2.0
// EXP-073. Port 0 reads, port 1 writes. Every grant, including a write,
// requires its response on precisely the next edge. No response backpressure.
module wn_packer (
    input  logic clk_i, rst_ni, start,
    output logic active, error,
    output logic [31:0] status,
    output logic [1:0] valid,
    input  logic [1:0] ready, reply,
    output logic [16:0] addr,
    output logic [63:0] data,
    input  logic [63:0] rdata
);
    logic started, done, illegal, pending, header, writing;
    logic [4:0] block_row; // Also the X pair index during the header pass.
    logic [2:0] block_group, lane;
    logic [63:0] stage [0:7];

    assign active = started && !done;
    assign status = {29'b0, done && illegal, done, started};
    wire [1:0] port = writing ? 2'b10 : 2'b01;
    assign valid = active && !pending && !error ? port : 2'b00;
    wire [1:0] due = pending ? port : 2'b00;

    wire [5:0] group_idx = header ? {block_row, lane[0]} : {block_group, lane};
    wire [16:0] base = 17'h04100 + {3'b0, group_idx, 8'b0} + {8'b0, group_idx, 3'b0};
    wire [16:0] weight = {3'b0, block_row, lane, block_group, 3'b0};
    wire [16:0] mask = base + 17'd8 + {9'b0, block_row, 3'b0};
    wire [16:0] x_pair = 17'h04000 + {9'b0, block_row, 3'b0};
    assign addr = writing ? (header ? base : mask) : (header ? x_pair : weight);

    wire [63:0] converted, column;
    for (genvar i = 0; i < 8; i++) begin : transpose
        wire [7:0] b = rdata[8*i +: 8];
        assign converted[8*i +: 8] = {b[7], b[5], b[3], b[1], b[6], b[4], b[2], b[0]};
        assign column[8*i +: 8] = stage[i][8*lane +: 8];
    end
    wire [31:0] x = lane[0] ? stage[0][63:32] : stage[0][31:0];
    assign data = header ? {32'b0, x} : column;
    wire bad = |(rdata & (rdata >> 1) & 64'h5555555555555555);

    // Stage needs no reset. All eight rows are replaced before reading a
    // column, and each header pair replaces row zero before either write.
    always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) begin
            started <= 0;
            done <= 0;
            illegal <= 0;
            pending <= 0;
            error <= 0;
            header <= 0;
            writing <= 0;
            block_row <= 0;
            block_group <= 0;
            lane <= 0;
        end else if (reply != due || (start && started)) begin
            error <= 1;
        end else if (!error) begin
            if (start) started <= 1;
            pending <= |(valid & ready);
            // Advance exclusively on a matching reply. A stalled offer
            // cannot mutate the block, address, port or selected lane.
            if (pending) begin
                if (!writing) begin
                    stage[lane] <= header ? rdata : converted;
                    if (!header && bad) illegal <= 1;
                    writing <= header || lane == 7;
                    if (!header) lane <= lane + 1'b1;
                end else if (!header) begin
                    lane <= lane + 1'b1;
                    if (lane == 7) begin
                        writing <= 0;
                        block_group <= block_group + 1'b1;
                        if (block_group == 7) begin
                            block_row <= block_row + 1'b1;
                            header <= block_row == 31;
                        end
                    end
                end else begin
                    lane <= lane ^ 3'b001;
                    if (lane[0]) begin
                        writing <= 0;
                        block_row <= block_row + 1'b1;
                        done <= block_row == 31;
                    end
                end
            end
        end
    end
endmodule
