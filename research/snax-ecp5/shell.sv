// SPDX-License-Identifier: Apache-2.0
// One job per reset. Only the installed B wrapper implements CSR 15 and 16.
module wn_shell (
    input logic clk_i, rst_ni,
    input logic [63:0] req_data_i,
    input logic req_valid_i,
    output logic req_ready_o,
    output logic [63:0] rsp_data_o,
    output logic rsp_valid_o, rsp_error_o,
    input logic rsp_ready_i,
    input logic allow_read_i, allow_write_i
);
`ifdef WN_PACKER
    localparam bit HAS_PACKER = 1;
`else
    localparam bit HAS_PACKER = 0;
`endif
    typedef enum logic [3:0] {
        BOOT, IDLE, DECODE, PAYLOAD, STORE, FETCH, WORD, SEND, WAIT_CSR, REPLY
    } bus_state_t;
    typedef enum logic [3:0] {
        LOAD, ARMED, PACK, PACKED_OK, CHECK_BUSY, PROGRAM, MODE, START,
        ACTIVE, CHECK_DONE, COMPLETE, REJECTED
    } job_state_t;
    bus_state_t state;
    job_state_t phase;
    logic [3:0] step;
    logic [63:0] header, payload, returned;
    logic allow_r, allow_w, fault;

    wire [1:0] op = header[14:13];
    wire [12:0] index = header[12:0];
    wire [31:0] value = header[63:32];
    wire csr_write = op == 3;
    wire reserved = header[31:15] != 0 || (!csr_write && value != 0);
    assign req_ready_o = state == IDLE || state == PAYLOAD;
    assign rsp_valid_o = state == REPLY;

    // Only the fixed test program may control the mover.
    function automatic logic [31:0] setting(input logic [3:0] idx);
        case (idx)
            0: setting = 32'h10004100;
            1, 6: setting = 0;
            3: setting = 2112;
            5: setting = 32'h10008300;
            8: setting = 256;
            default: setting = 8;
        endcase
    endfunction
    logic permitted;
    always_comb begin
        case (phase)
            LOAD: permitted = !csr_write && (index == 14 || (HAS_PACKER && index == 16));
            ARMED: permitted = csr_write && index == 15 && value == 1;
            PACK: permitted = !csr_write && index == 16;
            PACKED_OK: permitted = !csr_write && index == 14;
            CHECK_BUSY, CHECK_DONE: permitted = !csr_write && index == 11;
            PROGRAM: permitted = csr_write && index == {9'b0, step} && value == setting(step);
            MODE: permitted = csr_write && index == 13 && value == 1;
            START: permitted = csr_write && index == 10 && value == 1;
            ACTIVE: permitted = !csr_write && index == 14;
            default: permitted = 0;
        endcase
    end

    wn_types::req_t [1:0] requests;
    wn_types::rsp_t [1:0] responses;
    wire device_ready, result_valid;
    wire [31:0] result;
    wire issuing = state == SEND;
    wire take_reply = state == WAIT_CSR || (issuing && !csr_write && device_ready);
    snax_alu_wrapper #(
        .tcdm_req_t(wn_types::req_t), .tcdm_rsp_t(wn_types::rsp_t),
        .DataWidth(64), .SnaxTcdmPorts(2), .TCDMAddrWidth(17)
    ) device (
        .clk_i, .rst_ni, .snax_req_data_i(value), .snax_req_addr_i({19'b0, index}),
        .snax_req_write_i(csr_write), .snax_req_valid_i(issuing),
        .snax_req_ready_o(device_ready), .snax_rsp_ready_i(take_reply),
        .snax_rsp_valid_o(result_valid), .snax_rsp_data_o(result),
        .snax_barrier_o(), .snax_tcdm_req_o(requests), .snax_tcdm_rsp_i(responses)
    );

    wn_scratch store (
        .clk_i, .rst_ni, .packing(phase == PACK), .running(phase == ACTIVE),
        .allow_read(allow_r), .allow_write(allow_w),
        .host_read(state == FETCH), .host_write(state == STORE),
        .host_word(index), .host_data(payload), .read_data(returned),
        .requests, .responses, .fault
    );

    task automatic reply(input logic [63:0] data, input logic error);
        begin
            rsp_data_o <= data;
            rsp_error_o <= error;
            state <= REPLY;
        end
    endtask

    // The generated busy CSR can reply on the accepting edge. The two
    // local status CSRs instead reply from a registered pending slot.
    task automatic capture_status(input logic [31:0] status);
        begin
            reply({32'd0, status}, 0);
            case (phase)
                LOAD, PACKED_OK: begin
                    if (status != 0) phase <= REJECTED;
                    else if (index == 16) phase <= ARMED;
                    else phase <= CHECK_BUSY;
                end
                PACK: begin
                    if (status == 3) phase <= PACKED_OK;
                    else if (status != 1) phase <= REJECTED;
                end
                CHECK_BUSY: phase <= status == 0 ? PROGRAM : REJECTED;
                ACTIVE: begin
                    if (status == 11) phase <= CHECK_DONE;
                    else if (status != 8 && status != 9) phase <= REJECTED;
                end
                CHECK_DONE: phase <= status == 0 ? COMPLETE : REJECTED;
                default: phase <= REJECTED;
            endcase
        end
    endtask

    wire readable = phase == LOAD || phase == COMPLETE || phase == PACKED_OK || phase == REJECTED;
    always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) begin
            state <= BOOT;
            phase <= LOAD;
            step <= 0;
            rsp_data_o <= 0;
            rsp_error_o <= 0;
            header <= 0;
            payload <= 0;
            allow_r <= 0;
            allow_w <= 0;
        end else begin
            allow_r <= allow_read_i;
            allow_w <= allow_write_i;
            case (state)
                BOOT: state <= IDLE;
                IDLE: if (req_valid_i) begin
                    header <= req_data_i;
                    state <= DECODE;
                end
                DECODE: begin
                    if (fault || reserved) reply(0, 1);
                    else if (op[1]) begin
                        if (permitted) state <= SEND;
                        else reply(0, 1);
                    end else if (index >= 4448) reply(0, 1);
                    else if (op == 0 && readable) state <= FETCH;
                    else if (op == 1 && phase == LOAD) state <= PAYLOAD;
                    else reply(0, 1);
                end
                PAYLOAD: if (req_valid_i) begin
                    payload <= req_data_i;
                    state <= STORE;
                end
                STORE: reply(0, fault);
                FETCH: state <= WORD;
                WORD: reply(returned, fault);
                SEND: if (device_ready) begin
                    if (csr_write) begin
                        reply(0, 0);
                        case (phase)
                            ARMED: phase <= PACK;
                            PROGRAM: begin
                                if (step == 9) phase <= MODE;
                                else step <= step + 1'b1;
                            end
                            MODE: phase <= START;
                            START: phase <= ACTIVE;
                            default: phase <= REJECTED;
                        endcase
                    end else if (result_valid) capture_status(result);
                    else state <= WAIT_CSR;
                end
                WAIT_CSR: if (result_valid) capture_status(result);
                REPLY: if (rsp_ready_i) state <= IDLE;
                default: state <= BOOT;
            endcase
        end
    end
endmodule
