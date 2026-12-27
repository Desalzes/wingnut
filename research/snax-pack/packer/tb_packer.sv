// SPDX-License-Identifier: Apache-2.0
// Component-only test. Real wrapper body, packer, attachment and trace.
// The streamer and tile are idle stand-ins. No cluster or firmware.
package reqrsp_pkg;
    localparam logic [3:0] AMONone = 0;
endpackage

module tb_packer;
    localparam SnaxTcdmPorts = 2, DataWidth = 64, TCDMAddrWidth = 17;
    typedef struct packed {
        logic [16:0] addr;
        logic write;
        logic [3:0] amo, user;
        logic [7:0] strb;
        logic [63:0] data;
    } payload_t;
    typedef struct packed {logic q_valid; payload_t q;} tcdm_req_t;
    typedef struct packed {logic [63:0] data;} response_t;
    typedef struct packed {logic q_ready, p_valid; response_t p;} tcdm_rsp_t;
    tcdm_req_t [1:0] snax_tcdm_req_o;
    tcdm_rsp_t [1:0] snax_tcdm_rsp_i;
    logic clk_i = 0, rst_ni = 0;
    logic [31:0] snax_req_data_i, snax_req_addr_i, snax_rsp_data_o;
    logic snax_req_write_i, snax_req_valid_i, snax_req_ready_o;
    logic snax_rsp_ready_i, snax_rsp_valid_o, snax_barrier_o;
    `include "wrapper_body.svh"
    `include "trace.svh"

    logic [81:0] plan [0:4191]; // port, address, data
    logic [8:0] codes [0:255];  // illegal, converted byte
    string fault;
    integer log_fd;

    task automatic tick;
        #2 clk_i = 1;
        #2 clk_i = 0;
    endtask

    task automatic reset_job;
        rst_ni = 0;
        snax_tcdm_rsp_i = '0;
        snax_req_valid_i = 0;
        snax_rsp_ready_i = 0;
        tick();
        rst_ni = 1;
        tick();
        if (pack_status != 0 || pack_error || pack_active || snax_rsp_valid_o ||
            snax_tcdm_req_o[0].q_valid || snax_tcdm_req_o[1].q_valid)
            $fatal(1, "stale reset");
    endtask

    task automatic request(input logic [31:0] local_addr, input logic wr);
        snax_req_addr_i = local_addr;
        snax_req_valid_i = 1;
        snax_req_write_i = wr;
        snax_req_data_i = wr ? 1 : 0;
        #1;
        tick();
        if (wr && snax_rsp_valid_o) $fatal(1, "unexpected write reply");
        snax_req_valid_i = 0;
    endtask

    task automatic receive(input logic [31:0] expected);
        repeat (3) begin
            #1;
            if (!snax_rsp_valid_o || snax_rsp_data_o !== expected || snax_req_ready_o)
                $fatal(1, "status hold");
            tick();
        end
        snax_rsp_ready_i = 1;
        tick();
        snax_rsp_ready_i = 0;
        if (snax_rsp_valid_o) $fatal(1, "duplicate CSR response");
    endtask

    task automatic launch;
        reset_job();
        if (fault != "preflight") begin
            request(16, 0);
            receive(0);
        end
        request(15, 1);
        if (fault == "restart") request(15, 1);
        if (fault == "early") request(13, 1);
        if (!pack_active || pack_status != 1 || !snax_tcdm_req_o[0].q_valid)
            $fatal(1, "start");
    endtask

    task automatic owned;
        if (!pack_active || pack_error || pack_status != 1 ||
            mover_rsp !== '0 || tcdm_rsp_i !== '0 || tcdm_req_o !== '0 ||
            pack_rsp !== snax_tcdm_rsp_i || pack_req !== snax_tcdm_req_o)
            $fatal(1, "wrong owner");
    endtask

    task automatic run_job(input logic [7:0] code, input logic last);
        logic wr;
        logic [16:0] addr;
        logic [63:0] data;
        logic [31:0] expected;
        integer delay;
        expected = codes[code][8] ? 7 : 3;
        launch();
        for (int n = 0; n < 4192; n++) begin
            {wr, addr, data} = plan[n];
            if (!last && n == 0) data[7:0] = code;
            if (!last && n == 8) data[7:0] = codes[code][7:0];
            if (last && n == 4087) data[63:56] = code;
            if (last && n == 4095) data[63:56] = codes[code][7:0];
            delay = code == 0 ? 0 : (n == 4191 ? 5 : (n % 13 == 0 ? 2 : 0));
            for (int t = 0; t <= delay; t++) begin
                snax_tcdm_rsp_i = '0;
                snax_tcdm_rsp_i[wr].q_ready = t == delay;
                snax_tcdm_rsp_i[!wr].q_ready = 1;
                if (fault == "duplicate" && n == 1) snax_tcdm_rsp_i[0].p_valid = 1;
                #1;
                owned();
                if (snax_tcdm_req_o[!wr].q_valid || !snax_tcdm_req_o[wr].q_valid ||
                    snax_tcdm_req_o[wr].q.write != wr || snax_tcdm_req_o[wr].q.strb != 8'hff ||
                    snax_tcdm_req_o[wr].q.addr !== addr ||
                    snax_tcdm_req_o[wr].q.data !== (wr ? data : 64'b0))
                    $fatal(1, "offer %0d code %h", n, code);
                if (code == 0 && t == delay)
                    $fdisplay(log_fd, "%h %h %h %h", pack_status, wr, snax_tcdm_req_o[wr].q.addr,
                              wr ? snax_tcdm_req_o[wr].q.data : data);
                tick();
                if (pack_error) tick(); // expose a latched protocol fault to the wrapper
            end
            snax_tcdm_rsp_i = '0;
            snax_tcdm_rsp_i[wr].p_valid = 1;
            snax_tcdm_rsp_i[wr].p.data = wr ? '1 : data;
            if (fault == "missing" && n == 4191) snax_tcdm_rsp_i[1].p_valid = 0;
            if (fault == "wrong_port" && n == 0) begin
                snax_tcdm_rsp_i[0].p_valid = 0;
                snax_tcdm_rsp_i[1].p_valid = 1;
            end
            #1;
            owned();
            if (snax_tcdm_req_o[0].q_valid || snax_tcdm_req_o[1].q_valid)
                $fatal(1, "request on reply edge");
            if (n == 4191) request(16, 0); // sample running on the final return
            else tick();
            snax_tcdm_rsp_i = '0;
            if (pack_error) tick();
        end
        #1;
        if (pack_status !== expected || pack_active || pack_error || pack_rsp !== '0)
            $fatal(1, "terminal status code %h", code);
        receive(1);
        request(16, 0);
        receive(expected);
        if (code == 0) $fdisplay(log_fd, "END %h", pack_status);
        if (expected == 3 || fault == "after_bad") request(13, 1);
        if (fault == "late_start") request(15, 1);
        tick();
        if (pack_req !== '0 || pack_rsp !== '0 || pack_active || pack_error || status[2])
            $fatal(1, "post-completion");
    endtask

    initial begin
        if (!$value$plusargs("fault=%s", fault)) fault = "none";
        $readmemh("plan.hex", plan);
        $readmemh("codes.hex", codes);
        log_fd = $fopen("sample.log", "w");
        if (log_fd == 0) $fatal(1, "sample log");
        if (fault == "none") begin
            reset_job();
            request(13, 1); // software arm
            tick();
            if (pack_status != 0 || pack_req !== '0 || status != 8) $fatal(1, "software");
            reset_job();
            request(16, 0); // reset an unconsumed status snapshot
            launch(); // reset a stalled request
            tick();
            launch(); // reset with a return pending
            snax_tcdm_rsp_i[0].q_ready = 1;
            tick();
            for (int i = 0; i < 256; i++) run_job(i[7:0], 0);
            run_job(8'hc0, 1);
            $display("PASS 256 first bytes and illegal final byte");
        end else begin
            run_job(fault == "after_bad" ? 8'h03 : 8'h00, 0);
            $fatal(1, "undetected fault");
        end
        $fclose(log_fd);
        $finish;
    end
endmodule

module snax_alu_streamer_wrapper #(
    parameter type tcdm_req_t = logic, tcdm_rsp_t = logic,
    parameter int TCDMDataWidth = 64, TCDMNumPorts = 2, TCDMAddrWidth = 17
) (
    input logic clk_i, rst_ni,
    output logic wn_busy_o, wn_fire_o,
    input logic [63:0] acc2stream_0_data_i,
    input logic acc2stream_0_valid_i, stream2acc_0_ready_i,
    output logic acc2stream_0_ready_o, stream2acc_0_valid_o,
    output logic [63:0] stream2acc_0_data_o,
    output tcdm_req_t [1:0] tcdm_req_o,
    input tcdm_rsp_t [1:0] tcdm_rsp_i,
    input logic [31:0] csr_req_bits_data_i, csr_req_bits_addr_i,
    input logic csr_req_bits_write_i, csr_req_valid_i, csr_rsp_ready_i,
    output logic csr_req_ready_o, csr_rsp_valid_o,
    output logic [31:0] csr_rsp_bits_data_o
);
    assign wn_busy_o = 0;
    assign wn_fire_o = 0;
    assign acc2stream_0_ready_o = 0;
    assign stream2acc_0_valid_o = 0;
    assign stream2acc_0_data_o = 0;
    assign tcdm_req_o = '0;
    assign csr_req_ready_o = 1;
    assign csr_rsp_valid_o = 0;
    assign csr_rsp_bits_data_o = 0;
endmodule

module ternary_tile (
    input logic clk, rst, i_valid, o_ready,
    input logic [63:0] i_data,
    output logic i_ready, o_valid,
    output logic signed [17:0] o_data
);
    assign i_ready = 0;
    assign o_valid = 0;
    assign o_data = 0;
endmodule
