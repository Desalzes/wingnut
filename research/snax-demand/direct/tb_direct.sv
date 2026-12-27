// SPDX-License-Identifier: Apache-2.0
// Wrapper component only. Synthetic CSR host and one-edge scratchpad ports.
// No cluster, firmware, DMA, packing job or performance measurement.
package reqrsp_pkg;
    localparam logic [3:0] AMONone = 0;
endpackage

module tb_direct;
    typedef struct packed {
        logic [16:0] addr;
        logic write;
        logic [3:0] amo;
        logic [2:0] user;
        logic [7:0] strb;
        logic [63:0] data;
    } payload_t;
    typedef struct packed {logic q_valid; payload_t q;} req_t;
    typedef struct packed {logic [63:0] data;} word_t;
    typedef struct packed {logic q_ready, p_valid; word_t p;} rsp_t;
    req_t [1:0] req;
    rsp_t [1:0] rsp;
    logic clk = 0, rst_n = 0;
    logic [31:0] addr, data, answer;
    logic write, valid, ready, response, barrier;
    snax_alu_wrapper #(.tcdm_req_t(req_t), .tcdm_rsp_t(rsp_t)) dut (
        .clk_i(clk), .rst_ni(rst_n),
        .snax_req_valid_i(valid), .snax_req_ready_o(ready),
        .snax_req_data_i(data), .snax_req_addr_i(addr), .snax_req_write_i(write),
        .snax_rsp_data_o(answer), .snax_rsp_valid_o(response), .snax_rsp_ready_i(1'b1),
        .snax_barrier_o(barrier), .snax_tcdm_req_o(req), .snax_tcdm_rsp_i(rsp)
    );

    logic [63:0] operands [0:2111], expected [0:255];
    string fault;
    integer chain;
    task automatic tick;
        #2 clk = 1;
        #2 clk = 0;
    endtask

    task automatic csr(input int index, input logic wr, input int value);
        addr = index;
        data = wr ? value : 0;
        write = wr;
        valid = 1;
        #1;
        if (!ready || response != (!wr && index < 13) ||
            (response && answer !== value) || dut.fire != (index == 10))
            $fatal(1, "CSR handshake");
        tick();
        valid = 0;
        #1;
        if (!wr && index >= 13) begin
            if (!response || answer !== value) $fatal(1, "local reply");
            tick();
        end else if (response) $fatal(1, "unexpected reply");
    endtask

    task automatic program_tile;
        csr(14,0,0);
        csr(11,0,0);
        csr(0,1,32'h10004100);
        csr(1,1,0);
        csr(2,1,fault == "spatial" ? 4 : 8);
        csr(3,1,fault == "count" ? 2111 : 2112);
        csr(4,1,8);
        csr(5,1,fault == "address" ? 32'h20008300 : 32'h10008300);
        csr(6,1,0);
        csr(7,1,8);
        csr(8,1,256);
        csr(9,1,fault == "stride" ? 16 : 8);
        csr(13,1,fault == "mode" ? 0 : 1);
        if (fault == "none" && (dut.status !== 8 || dut.busy)) $fatal(1, "mode status");
        csr(10,1,1);
    endtask

    // The model predicts offers from accepted requests, independent of the DUT cursor.
    task automatic transfer;
        int nr, nw, consumed, setup, setup_total, drain;
        int r_hold, w_hold, r_held, w_held;
        logic pr, pw, ir, ov, offer, grant_r, grant_w, last_ack, bad_reply;
        nr=0; nw=0; consumed=0; setup=0; setup_total=0; drain=0;
        r_hold=0; w_hold=0; r_held=0; w_held=0;
        pr=0; pw=0; last_ack=0;
        for (int edge_no=0; edge_no<10000 && !last_ack; edge_no++) begin
            ir = setup == 0 && (consumed < 2112 || nw == 256);
            ov = drain >= 3 && nw < 256;
            offer = ir && nr < 2112 && (!pr || (chain == 1 && consumed % 33 != 0));
            rsp = '0;
            // Include the replacement before a middle header, the header itself,
            // and the last data word. Hold through three consecutive denials.
            rsp[0].q_ready = !((nr == 0 || nr == 1055 || nr == 1056 || nr == 2111) && r_hold < 3);
            rsp[1].q_ready = !((nw == 0 || nw == 128 || nw == 255) && w_hold < 3);
            rsp[0].p_valid = pr;
            rsp[1].p_valid = pw;
            if (pr) rsp[0].p.data = operands[consumed];
            if (fault == "missing" && pr && consumed == 33) rsp[0].p_valid = 0;
            if (fault == "early" && nr == 0) rsp[0].p_valid = 1;
            if (fault == "ack" && nw == 256) rsp[1].p_valid = 0;
            bad_reply = rsp[0].p_valid != pr || rsp[1].p_valid != pw;
            if (fault == "payload" && pr && consumed == 0) rsp[0].p.data ^= 1;
            #1;
            if (bad_reply) begin
                tick();
                if (!dut.status[2] || dut.status[1]) $fatal(1, "accepted invalid reply");
                tick();
                $fatal(1, "missing wrapper alarm");
            end
            if (dut.status !== 9 || !dut.busy || dut.pack_active || barrier)
                $fatal(1, "active status");
            if (dut.i_wn.rd_q_valid !== offer || dut.i_wn.rd_valid !== offer ||
                req[0].q_valid !== offer || dut.i_wn.rd_q_ready !== (offer && rsp[0].q_ready))
                $fatal(1, "read schedule");
            if (dut.i_wn.in_ready !== ir || dut.i_wn.in_valid !== pr ||
                (pr && (!ir || dut.i_wn.in_data !== operands[consumed])))
                $fatal(1, "input reply");
            if (offer && (int'(req[0].q.addr) != 'h4100+nr*8 || req[0].q.strb != 255 ||
                          req[0].q.data != 0 || req[0].q.write))
                $fatal(1, "read request");
            if (dut.i_wn.out_ready !== rsp[1].q_ready || dut.i_wn.out_valid !== ov ||
                req[1].q_valid !== ov || dut.i_wn.wr_valid !== ov)
                $fatal(1, "write schedule");
            if (ov && (int'(req[1].q.addr) != 'h8300+nw*8 || req[1].q.strb != 255 ||
                       !req[1].q.write || req[1].q.data !== expected[nw]))
                $fatal(1, "write request");
            grant_r = offer && rsp[0].q_ready;
            grant_w = ov && rsp[1].q_ready;
            last_ack = pw && nw == 256;
            tick();
            if (offer && !grant_r) begin r_hold++; r_held++; end
            if (ov && !grant_w) begin w_hold++; w_held++; end
            if (grant_r) begin nr++; r_hold=0; end
            if (grant_w) begin nw++; w_hold=0; end
            if (setup != 0) begin setup--; setup_total++; end
            if (pr) begin
                if (consumed % 33 == 0) setup=16;
                consumed++;
            end
            if (consumed == 2112) drain++;
            pr=grant_r;
            pw=grant_w;
        end
        rsp = '0;
        #1;
        if (!last_ack || !dut.status[1] || dut.status !== 11 || dut.busy ||
            nr != 2112 || consumed != 2112 || setup_total != 1024 || nw != 256 ||
            r_held != 12 || w_held != 9) $fatal(1, "terminal accounting");
        csr(14,0,11);
        csr(11,0,0);
        repeat (4) begin
            if (req[0].q_valid || req[1].q_valid || dut.i_wn.in_ready ||
                dut.i_wn.out_ready || dut.status !== 11) $fatal(1, "post-completion");
            tick();
        end
    endtask

    initial begin
        if (!$value$plusargs("fault=%s", fault) || !$value$plusargs("chain=%d", chain))
            $fatal(1, "arguments");
        $readmemh("operands.hex", operands);
        $readmemh("expected.hex", expected);
        valid=0; write=0; data=0; addr=0; rsp='0;
        repeat (2) tick();
        rst_n=1;
        tick();
        program_tile();
        transfer();
        $display("PASS direct component");
        $finish;
    end
endmodule
