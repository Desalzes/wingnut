// Functional sampling only. Drive the next offer with the clock low.
// Record the settled transfer signals immediately before the rising edge.
module mapped_bench;
    parameter integer LENGTH = 1;
    reg [66:0] offers [0:LENGTH-1];
    reg clk = 0;
    reg rst, i_valid, o_ready;
    reg [63:0] i_data;
    wire i_ready, o_valid;
    wire [17:0] o_data;
    integer i;

    ternary_tile dut (.clk(clk), .rst(rst), .i_valid(i_valid), .i_data(i_data),
                      .i_ready(i_ready), .o_valid(o_valid), .o_ready(o_ready), .o_data(o_data));

    initial begin
        $readmemh("offers.hex", offers);
        for (i = 0; i < LENGTH; i = i+1) begin
            {rst, i_valid, o_ready, i_data} = offers[i];
            #5;
            $display("%b%b %05x", i_ready, o_valid, o_valid ? o_data : 18'd0);
            clk = 1;
            #5;
            clk = 0;
        end
    end
endmodule
