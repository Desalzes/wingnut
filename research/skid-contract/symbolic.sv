// Standalone research controls. One formal transition is one rising edge.
// Synchronous reset flushes both queues and suppresses both handshakes.
module two_slot #(parameter OMIT_PREVIOUS = 0) (
    input wire clk, reset, i_valid, o_ready,
    input wire [7:0] i_data,
    output wire i_ready, o_valid,
    output wire [7:0] o_data, second,
    output reg [1:0] fifo_count,
    output reg previous,
    output wire [2:0] credits
);
    reg [7:0] cell0, cell1;
    reg head;
    wire [2:0] used = {1'b0, fifo_count} + previous;
    assign credits = 3'd2 - used;
    // The negative control forgets the slot consumed on the preceding edge.
    assign i_ready = !reset && (OMIT_PREVIOUS ? fifo_count < 2 : credits != 0);
    assign o_valid = !reset && used != 0;
    assign o_data = head ? cell1 : cell0;
    assign second = head ? cell0 : cell1;

    wire accept = i_valid && i_ready;
    wire pop = o_valid && o_ready;
    always @(posedge clk) begin
        if (reset) begin
            head <= 0;
            fifo_count <= 0;
            previous <= 0;
        end else begin
            previous <= accept;
            fifo_count <= used - pop;
            if (pop) head <= !head;
            if (accept) begin
                if (head ^ used[0]) cell1 <= i_data;
                else cell0 <= i_data;
            end
        end
    end
endmodule

module symbolic #(parameter OMIT_PREVIOUS = 0) (
    input wire clk, reset, i_valid, o_ready,
    input wire [7:0] i_data
);
    wire i_ready, o_valid, previous;
    wire [7:0] o_data, second;
    wire [1:0] fifo_count;
    wire [2:0] credits;
    two_slot #(.OMIT_PREVIOUS(OMIT_PREVIOUS)) dut (.*);

    // Independent shift FIFO. Derive transfers from the expected pre-edge
    // occupancy. An empty push is visible next cycle, a full pop never refills.
    reg [1:0] n;
    reg [7:0] first, last, held;
    reg accepted, stalled;
    wire push = i_valid && n < 2;
    wire remove_head = o_ready && n != 0;
    always @(posedge clk) begin
        if (reset) begin
            n <= 0;
            accepted <= 0;
            stalled <= 0;
        end else begin
            n <= n + push - remove_head;
            accepted <= push;
            stalled <= o_valid && !o_ready;
            held <= o_data;
            if (remove_head) first <= last;
            if (push) begin
                if (n == 0 || remove_head) first <= i_data;
                else last <= i_data;
            end
        end
    end

    always @* begin
        if ($initstate) assume(reset);
        if (reset) begin
            reset_quiet: assert(!i_ready && !o_valid);
        end else begin
            ready_exact: assert(i_ready == (n < 2));
            valid_exact: assert(o_valid == (n != 0));
            held_byte: assert(!stalled || (o_valid && o_data == held));
        end
        if (!$initstate) begin
            occupancy: assert(n <= 2 && (!accepted || n != 0));
            prior_accept: assert(previous == accepted);
            conservation: assert({1'b0, fifo_count} + previous == n);
            credit_count: assert(credits == 3'd2 - n);
            head_byte: assert(n == 0 || o_data == first);
            tail_byte: assert(n != 2 || second == last);
        end
    end
endmodule
