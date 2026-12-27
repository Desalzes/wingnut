// SPDX-License-Identifier: Apache-2.0
// One logical read and write port shared by the host and accelerator.
// An accepted read word and both reply strobes arrive on the next edge.
module wn_scratch (
    input logic clk_i, rst_ni, running, packing, allow_read, allow_write,
    input logic host_read, host_write,
    input logic [12:0] host_word,
    input logic [63:0] host_data,
    output logic [63:0] read_data,
    input wn_types::req_t [1:0] requests,
    output wn_types::rsp_t [1:0] responses,
    output logic fault
);
    wire [16:0] ra = requests[0].q.addr;
    wire [16:0] wa = requests[1].q.addr;
    wire reading = requests[0].q_valid;
    wire writing = requests[1].q_valid;
    wire owner = packing || running;
    wire host = host_read || host_write;

    // Validate full byte addresses before truncating to local word indices.
    wire bad_read = reading && (requests[0].q.write || ra[2:0] != 0 ||
        requests[0].q.strb != 8'hff || requests[0].q.amo != 0 || requests[0].q.user != 0 ||
        (packing ? ra >= 17'h04100 : (ra < 17'h04100 || ra >= 17'h08300)));
    wire bad_write = writing && (!requests[1].q.write || wa[2:0] != 0 ||
        requests[1].q.strb != 8'hff || requests[1].q.amo != 0 || requests[1].q.user != 0 ||
        (packing ? (wa < 17'h04100 || wa >= 17'h08300) : (wa < 17'h08300 || wa >= 17'h08b00)));
    wire invalid = (host && (owner || host_word >= 4448 || (host_read && host_write))) ||
        (packing && running) || (!owner && (reading || writing)) ||
        (reading && writing && ra == wa) || bad_read || bad_write;

    wire serve = !fault && !invalid;
    wire accept_r = owner && reading && allow_read && serve;
    wire accept_w = owner && writing && allow_write && serve;
    wire [12:0] read_word = host_read ? host_word : ra[15:3];
    wire [12:0] write_word = host_write ? host_word : wa[15:3];
    wire [63:0] write_data = host_write ? host_data : requests[1].q.data;
    wire read_en = accept_r || (host_read && serve);
    wire write_en = accept_w || (host_write && serve);
    logic [63:0] mem [0:4447];
    always_ff @(posedge clk_i) begin
        if (read_en) read_data <= mem[read_word];
        if (write_en) mem[write_word] <= write_data;
    end

    logic return_r, return_w;
    always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) begin
            fault <= 0;
            return_r <= 0;
            return_w <= 0;
        end else begin
            fault <= fault || invalid;
            return_r <= accept_r;
            return_w <= accept_w;
        end
    end
    always_comb begin
        responses = '0;
        responses[0].q_ready = accept_r;
        responses[1].q_ready = accept_w;
        responses[0].p_valid = return_r;
        responses[1].p_valid = return_w;
        responses[0].p.data = read_data;
    end
endmodule
