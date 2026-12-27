// SPDX-License-Identifier: Apache-2.0
// Same external driver at both abstraction levels. No mapped hierarchy probes.
module tb;
    logic clk_i = 0;
    logic rst_ni = 0;
    logic [63:0] req_data_i = 0;
    logic req_valid_i = 0;
    wire req_ready_o;
    wire [63:0] rsp_data_o;
    wire rsp_valid_o, rsp_error_o;
    logic rsp_ready_i = 0;
    logic awaiting = 0;
    logic allow_read_i = 0, allow_write_i = 0;
    wn_shell dut(.*);

    integer tick = 0;
    integer frame = -1;
    integer script, log_fd;
    always #5 clk_i = !clk_i;
    always @(posedge clk_i) begin
        tick <= tick + 1;
        if (tick >= 2000000) $fatal(1, "edge watchdog");
        if (rst_ni) begin
            if ((req_ready_o !== 0 && req_ready_o !== 1) ||
                (rsp_valid_o !== 0 && rsp_valid_o !== 1))
                $fatal(1, "unknown handshake");
            if (rsp_valid_o && (!awaiting || req_ready_o))
                $fatal(1, "unexpected reply");
        end
    end
    always @(negedge clk_i) begin
        allow_read_i = !frame[0] || (tick % 7 >= 2);
        allow_write_i = !frame[0] || (tick % 11 >= 3);
    end

`ifdef WN_MONITOR
    `include "observe.svh"
`endif

    task automatic send_beat(input logic [63:0] bits);
        begin
            @(negedge clk_i);
            req_data_i = bits;
            req_valid_i = 1;
            do @(posedge clk_i); while (req_ready_o !== 1);
            @(negedge clk_i);
            req_valid_i = 0;
            req_data_i = 0;
        end
    endtask

    task automatic exchange(input integer kind, input logic [63:0] cmd,
                            input logic [63:0] data, input logic [63:0] expected,
                            input logic error);
        reg [63:0] got;
        reg bad;
        integer start_at, reply_at, held;
        begin
            do begin
                start_at = tick;
                send_beat(cmd);
                if (kind == 2) send_beat(data);
                awaiting = 1;
                rsp_ready_i = !frame[0];
                do @(posedge clk_i); while (rsp_valid_o !== 1);
                got = rsp_data_o;
                bad = rsp_error_o;
                reply_at = tick;
                if (frame[0]) begin
                    held = 1 + tick % 3;
                    repeat (held) begin
                        @(posedge clk_i);
                        if ({rsp_valid_o,rsp_error_o,rsp_data_o} !== {1'b1,bad,got} ||
                            req_ready_o !== 0) $fatal(1, "reply not held");
                    end
                    @(negedge clk_i);
                    rsp_ready_i = 1;
                    @(posedge clk_i);
                end
                if ({rsp_valid_o,rsp_error_o,rsp_data_o} !== {1'b1,bad,got} ||
                    req_ready_o !== 0) $fatal(1, "reply lost");
                $fdisplay(log_fd,"%0d %0d %0d %0d %0d %016h %016h %016h %b",
                          frame, start_at, reply_at, tick, kind, cmd, data, got, bad);
                if (bad !== error ||
                    (got !== expected && !(kind == 3 && got === 64'd1) &&
                     !(kind == 4 && got === 64'd9)))
                    $fatal(1,"case %0d header %h observed %h/%b expected %h/%b",
                           frame,cmd,got,bad,expected,error);
                @(negedge clk_i);
                rsp_ready_i = 0;
                awaiting = 0;
            end while (got !== expected);
        end
    endtask

    integer code, n;
    reg [63:0] header, payload, answer;
    reg err;
    initial begin
        script = $fopen("program.txt", "r");
        log_fd = $fopen("host.log", "w");
        if (script == 0 || log_fd == 0) $fatal(1, "file open");
        code = 0;
        while (code != 5) begin
            n = $fscanf(script,"%d %h %h %h %b",code,header,payload,answer,err);
            if (n != 5) $fatal(1,"incomplete program");
            case (code)
                0: begin
                    @(negedge clk_i);
                    frame = header[31:0];
                    rst_ni = 0;
                    repeat (4) @(posedge clk_i);
                    @(negedge clk_i);
                    rst_ni = 1;
                    repeat (2) @(posedge clk_i);
                    if (req_ready_o !== 1 || rsp_valid_o !== 0) $fatal(1,"reset");
                    $fdisplay(log_fd, "R %0d %0d",frame,tick);
                end
                1,2,3,4: exchange(code,header,payload,answer,err);
                5: begin
                    repeat (20) begin
                        @(posedge clk_i);
                        if (req_ready_o !== 1 || rsp_valid_o !== 0) $fatal(1,"quiet");
                    end
                    $fdisplay(log_fd,"END %0d",tick);
                    $fclose(log_fd);
                    $fclose(script);
                    $display("PASS host script (%0d edges)",tick);
                    $finish;
                end
                default: $fatal(1,"unknown command");
            endcase
        end
    end
endmodule
