// SPDX-License-Identifier: Apache-2.0
// Exercise the logical memory ports directly, including traffic the shell blocks.
module tb_scratch;
    logic clk_i = 0, rst_ni, running, packing, allow_read, allow_write;
    logic host_read, host_write, fault;
    logic [12:0] host_word;
    logic [63:0] host_data, read_data;
    wn_types::req_t [1:0] requests;
    wn_types::rsp_t [1:0] responses;
    wn_scratch dut(.*);

    function automatic logic [63:0] pattern(input logic [12:0] word);
        return {19'h56789, ~word, 19'h12345, word};
    endfunction

    task automatic idle;
        running = 0;
        packing = 0;
        host_read = 0;
        host_write = 0;
        host_word = 0;
        host_data = '1;
        allow_read = 1;
        allow_write = 1;
        requests = '0;
    endtask

    task automatic reset_bus;
        idle();
        rst_ni = 0;
        #1; clk_i = 1;
        #1; clk_i = 0;
        rst_ni = 1;
    endtask

    // Sample just before the rising edge. Q grants refer to this edge,
    // P replies refer exclusively to the previous one.
    task automatic step(input logic [1:0] grants, replies, input logic sticky,
                        input logic [12:0] source = 0);
        #1;
        if ({responses[1].q_ready, responses[0].q_ready} !== grants) $fatal(1,"bad grant");
        if ({responses[1].p_valid, responses[0].p_valid} !== replies) $fatal(1,"bad reply");
        if (replies[0] && responses[0].p.data !== pattern(source)) $fatal(1,"bad read reply");
        if (fault !== sticky) $fatal(1,"bad fault");
        clk_i = 1;
        #1; clk_i = 0;
    endtask

    task automatic pair(input logic [16:0] ra, wa);
        idle();
        running = 1;
        requests[0].q_valid = 1;
        requests[0].q.addr = ra;
        requests[0].q.strb = '1;
        requests[1].q_valid = 1;
        requests[1].q.write = 1;
        requests[1].q.addr = wa;
        requests[1].q.strb = '1;
        requests[1].q.data = ~pattern(wa[15:3]);
    endtask

    task automatic readback;
        idle();
        host_read = 1;
        for (int i = 0; i < 4448; i++) begin
            host_word = i[12:0];
            step(0, 0, 0);
            if (read_data !== pattern(host_word)) $fatal(1,"corrupt word %0d", i);
        end
    endtask

    initial begin
        reset_bus();
        host_write = 1;
        for (int i = 0; i < 4448; i++) begin
            host_word = i[12:0];
            host_data = pattern(host_word);
            step(0, 0, 0);
        end
        readback();
        for (int test_id = 0; test_id < 20; test_id++) begin
            pair(17'h04100, 17'h08300);
            case (test_id)
                0: requests[0].q.addr[16] = 1;
                1: requests[1].q.addr[16] = 1;
                2: requests[0].q.addr[2] = 1;
                3: requests[1].q.addr[0] = 1;
                4: requests[0].q.write = 1;
                5: requests[1].q.write = 0;
                6: requests[0].q.strb[7] = 0;
                7: requests[1].q.strb[0] = 0;
                8: requests[0].q.amo = 1;
                9: requests[1].q.user.is_core = 1;
                10: host_write = 1;
                11: begin pair(17'h00000, 17'h04100); packing = 1; end
                12: running = 0;
                13: requests[1].q.addr = requests[0].q.addr;
                14: requests[1].q.addr = 17'h08b00;
                15: requests[0].q.addr = 17'h040f8;
                16: begin idle(); host_word = 4448; host_write = 1; end
                17: begin idle(); host_read = 1; host_write = 1; end
                18: begin pair(17'h04100, 17'h04108); packing = 1; running = 0; end
                19: begin pair(17'h00000, 17'h040f8); packing = 1; running = 0; end
                default: $fatal(1,"unknown test");
            endcase
            step(0, 0, 0);
            pair(17'h04100, 17'h08300);
            step(0, 0, 1);
            idle();
            host_write = 1;
            step(0, 0, 1);
            reset_bus();
            readback();
        end

        // Grant both legal ports, stall both new offers on the reply edge,
        // then let them through independently while keeping payloads stable.
        pair(17'h04100, 17'h08300);
        step(3, 0, 0);
        pair(17'h082f8, 17'h08af8);
        allow_read = 0;
        allow_write = 0;
        step(0, 3, 0, 13'h820);
        allow_read = 1;
        step(1, 0, 0);
        requests[0].q_valid = 0;
        allow_read = 0;
        allow_write = 1;
        step(2, 1, 0, 13'h105f);
        idle();
        step(0, 2, 0);
        host_read = 1;
        host_word = 13'h1060;
        step(0, 0, 0);
        if (read_data !== ~pattern(host_word)) $fatal(1,"first write");
        host_word = 4447;
        step(0, 0, 0);
        if (read_data !== ~pattern(host_word)) $fatal(1,"last write");
        pair(17'h040f8, 17'h04100);
        running = 0;
        packing = 1;
        step(3, 0, 0);
        idle();
        packing = 1;
        step(0, 3, 0, 13'h81f);
        idle();
        host_read = 1;
        host_word = 13'h820;
        step(0, 0, 0);
        if (read_data !== ~pattern(host_word)) $fatal(1,"pack write");
        $display("PASS scratch guards");
        $finish;
    end
endmodule
