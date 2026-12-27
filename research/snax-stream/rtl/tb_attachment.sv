// SPDX-License-Identifier: Apache-2.0
// Standalone interface test. The two elastic queues and one-edge bus here
// are fixtures. The actual SNAX queues and SRAM commits require separate checks.
module tb_attachment;
    logic clk_i = 0, rst_ni, mode_we, mode, start, mover_busy;
    logic [31:0] status;
    logic rd_valid, rd_ready, rd_rsp, rd_q_valid, rd_q_ready;
    logic wr_valid, wr_ready, wr_rsp;
    logic [16:0] rd_addr, wr_addr;
    logic [7:0] rd_strb, wr_strb;
    logic [63:0] wr_data, in_data, out_data;
    logic in_valid, in_ready, out_valid, out_ready;
    wn_attachment dut (.*);

    task automatic tick;
        #1 clk_i = 1;
        #1 clk_i = 0;
        #1;
    endtask

    task automatic init(input bit policy);
        rst_ni = 0;
        mode_we = 0; mode = policy; start = 0; mover_busy = 0;
        rd_valid = 0; rd_ready = 0; rd_rsp = 0; rd_addr = 'h4100; rd_strb = '1;
        wr_valid = 0; wr_ready = 0; wr_rsp = 0; wr_addr = 'h8300; wr_strb = '1;
        wr_data = 0; in_data = 0; in_valid = 0; out_ready = 0;
        tick();
        if (status !== 0 || rd_q_valid || out_valid || in_ready) $fatal(1, "reset");
        rst_ni = 1;
        mode_we = 1;
        tick();
        mode_we = 0;
        mode = !policy;
        start = 1;
        tick();
        start = 0;
        mover_busy = 1;
        if (status !== {28'b0, policy, 3'b001}) $fatal(1, "launch");
    endtask

    // All activations are -128. The first two lanes exercise both signed
    // dot endpoints. The other lanes vary by row block and by group.
    function automatic [63:0] word(input integer beat);
        if (beat % 33 == 0) word = 64'h0000_0000_8080_8080;
        else if (beat / 33 < beat % 33 - 1) word = 64'h7007_3003_1001_f00f;
        else word = 64'h0000_0000_0000_f00f;
    endfunction

    function automatic signed [63:0] dot(input integer row);
        case (row % 8)
            0: dot = -32768;
            1: dot = 32768;
            default: dot = (row[0] ? 64'sd128 : -64'sd128)
                           * {59'b0, row[7:3]} * {62'b0, row[2:1]};
        endcase
    endfunction

    task automatic frame(input bit policy, input bit stalls, input bit drop_last);
        integer n, granted, taken, sent, written, prev, start_stall, last_wait;
        integer max_owed, wait_done;
        logic [63:0] fifo[0:7];
        logic [63:0] last_value;
        bit grant, pop, push, store, output_held, request_held, last_seen;
        init(policy);
        granted=0; taken=0; sent=0; written=0; prev=0; max_owed=0;
        start_stall=0; last_wait=0; wait_done=0;
        output_held=0; request_held=0; last_seen=0;
        for (n=1; n<7000 && !status[1] && !status[2]; n=n+1) begin
            // Data is available on the first edge after a grant, even
            // without a previously buffered word. Hold a pending response.
            in_valid = taken < granted;
            in_data = word(taken);
            rd_addr = 17'h04100 + {2'b0, granted[11:0], 3'b0};
            rd_ready = !stalls || (n%7 != 1 && n%7 != 2);
            out_ready = (sent-written) < 8;
            wr_valid = written < sent;
            wr_addr = 17'h08300 + {5'b0, written[8:0], 3'b0};
            wr_data = wr_valid ? fifo[written%8] : 0;
            wr_ready = 1;
            if (stalls && wr_valid && written == 0 && start_stall < 12) begin
                wr_ready = 0;
                start_stall = start_stall + 1;
            end
            if (stalls && wr_valid && written == 255 && last_wait < 4) begin
                wr_ready = 0;
                last_wait = last_wait + 1;
            end
            if (written == 256) begin
                if (wr_rsp) last_seen = 1;
                if (drop_last) wr_rsp = 0;
                wait_done = wait_done + 1;
                mover_busy = (wait_done <= 3);
            end
            #1;
            pop = in_valid && in_ready;
            rd_valid = granted < 2112 && (granted-taken < 8 || pop);
            #1;
            grant = rd_q_valid && rd_ready;
            store = wr_valid && wr_ready;
            push = out_valid && out_ready;
            if (grant !== (rd_q_ready && rd_valid)) $fatal(1, "split handshake");
            if (request_held && !rd_q_valid) $fatal(1, "dropped request");
            if (output_held && (!out_valid || out_data !== last_value)) $fatal(1, "held output");
            request_held = rd_q_valid && !rd_ready;
            output_held = out_valid && !out_ready;
            last_value = out_data;
            if (!policy && rd_q_valid && (!in_ready || (in_valid && !pop)
                || (pop && taken%33 == 0))) $fatal(1, "illegal demand exposure");
            if (policy && rd_valid && !rd_q_valid) $fatal(1, "lost stream opportunity");
            if (pop) begin
                if (!stalls && taken > 0 && n-prev != (taken%33 == 1 ? (policy ? 17 : 18) : 1))
                    $fatal(1, "burst bubble or setup error at beat %0d", taken);
                prev = n;
            end
            if (store && wr_data !== dot(written)) $fatal(1, "wrong stored row %0d", written);
            if (push) begin
                if (out_data !== dot(sent)) $fatal(1, "wrong signed row %0d", sent);
                fifo[sent%8] = out_data;
            end
            tick();
            if (status[1] && (!last_seen || mover_busy || wr_rsp || drop_last))
                $fatal(1, "early done");
            rd_rsp = grant;
            wr_rsp = store;
            if (grant) granted = granted + 1;
            if (pop) taken = taken + 1;
            if (push) sent = sent + 1;
            if (store) written = written + 1;
            if (granted-taken > max_owed) max_owed = granted-taken;
            if (granted-taken > (policy ? 8 : 1)) $fatal(1, "credit overflow");
        end
        if (granted != 2112 || taken != 2112 || written != 256 || sent != 256)
            $fatal(1, "short job or timeout, status=%h", status);
        if (max_owed != (policy ? 8 : 1)) $fatal(1, "capacity not exercised");
        if (stalls && (start_stall != 12 || last_wait != 4)) $fatal(1, "writer stalls");
        repeat(3) tick();
        if (status !== {28'b0, policy, drop_last, !drop_last, 1'b1}) $fatal(1, "status");
        $display("frame PASS stream=%b stalls=%b dropped_last_p=%b", policy, stalls, drop_last);
    endtask

    task automatic expect_error;
        tick();
        if (!status[2] || status[1]) $fatal(1, "fault escaped");
        tick();
        if (!status[2]) $fatal(1, "lost error");
    endtask

    initial begin
        init(0); rd_rsp = 1; expect_error();
        init(0); start = 1; expect_error();
        init(1); mode_we = 1; expect_error();
        init(0); rd_valid = 1; rd_addr = 'h4108; expect_error();
        init(0); rd_valid = 1; rd_strb = 8'h7f; expect_error();
        init(1); rd_valid = 1; tick(); rd_valid = 0; expect_error();
        init(1); rd_valid = 1; rd_ready = 1; tick(); rd_valid = 0; expect_error();
        init(0); wr_valid = 1; expect_error();
        // Global reset cancels an in-flight grant on both sides.
        init(1); rd_valid = 1; rd_ready = 1; tick();
        frame(0,0,0);
        frame(1,0,0);
        frame(0,1,0);
        frame(1,1,0);
        frame(1,1,1);
        $display("PASS wn_attachment");
        $finish;
    end
endmodule
