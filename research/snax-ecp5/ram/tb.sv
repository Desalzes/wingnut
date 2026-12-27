// These ports feed the suite's actual mapper wrappers, not a rederived pinout.
module exercise #(parameter WIDTH = 36, SWAP = 0)(output reg done);
    localparam DEPTH = 18432 / WIDTH;
    reg clk = 0, rd = 0, wr = 0;
    reg [9:0] r = 0, w = 0;
    reg [WIDTH/9-1:0] mask;
    reg [WIDTH-1:0] d;
    wire [WIDTH-1:0] q;
    wire [13:0] wa = (WIDTH == 36) ? {w[8:0],5'b0} : {w,4'b0};
    wire [13:0] ra = (WIDTH == 36) ? {r[8:0],5'b0} : {r,4'b0};
    generate
        if (WIDTH == 36) begin
            map_pdp #(.INIT(18432'b0)) mem(
                .PORT_R_CLK(clk), .PORT_R_CLK_EN(rd), .PORT_R_RD_SRST(1'b0), .PORT_R_RD_ARST(1'b0),
                .PORT_R_ADDR(ra), .PORT_R_RD_DATA(q),
                .PORT_W_CLK(clk), .PORT_W_CLK_EN(wr), .PORT_W_ADDR(wa),
                .PORT_W_WR_EN(mask), .PORT_W_WR_DATA(d));
        end else begin
            wire [17:0] qa, qb;
            map_dp #(.INIT(18432'b0)) mem(
                .PORT_A_CLK(clk), .PORT_A_CLK_EN(SWAP ? rd : wr), .PORT_A_WR_EN(!SWAP),
                .PORT_A_RD_SRST(1'b0), .PORT_A_RD_ARST(1'b0),
                .PORT_A_ADDR(SWAP ? ra : wa), .PORT_A_WR_BE(SWAP ? 2'b00 : mask),
                .PORT_A_WR_DATA(d), .PORT_A_RD_DATA(qa),
                .PORT_B_CLK(clk), .PORT_B_CLK_EN(SWAP ? wr : rd), .PORT_B_WR_EN(SWAP != 0),
                .PORT_B_RD_SRST(1'b0), .PORT_B_RD_ARST(1'b0),
                .PORT_B_ADDR(SWAP ? wa : ra), .PORT_B_WR_BE(SWAP ? mask : 2'b00),
                .PORT_B_WR_DATA(d), .PORT_B_RD_DATA(qb));
            assign q = SWAP ? qa : qb;
        end
    endgenerate

    task tick;
        reg [WIDTH-1:0] prev;
        begin
            prev = q;
            #2;
            if (q !== prev) $fatal(1,"asynchronous output");
            clk = 1;
            #1;
            clk = 0;
            #1;
        end
    endtask
    task check;
        input [WIDTH-1:0] want;
        begin
            if (q !== want) $fatal(1,"RAM mismatch width=%0d swap=%0d r=%0d got=%h want=%h",
                                   WIDTH,SWAP,r,q,want);
        end
    endtask
    function [WIDTH-1:0] pattern(input [9:0] index);
        pattern = {9'h0f6,9'h10b,8'hc1,index} ^ (index * 36'h51ce578ab);
    endfunction
    integer i;
    reg [WIDTH-1:0] oracle;
    initial begin
        done = 0;
        mask = '1;
        d = '1;
        #1;
        check(0);
        rd = 1;
        for (i=0; i<DEPTH; i=i+1) begin r=i; tick(); check(0); end
        rd = 0;
        wr = 1;
        for (i=0; i<DEPTH; i=i+1) begin w=i; d=pattern(i); tick(); check(0); end
        rd = 1;
        wr = 0;
        for (i=DEPTH-1; i>=0; i=i-1) begin r=i; tick(); check(pattern(i)); end
        // Disabled write holds every lane. Disabled read holds the registered result.
        d='1; w=3; r=3; rd=0; tick(); check(pattern(0));
        rd=1; tick(); check(pattern(3));
        // Overlap a read and partial writes at distinct addresses.
        oracle=pattern(3);
        for (i=0; i<WIDTH/9; i=i+1) begin
            r=DEPTH-1; wr=1; d=~oracle; mask=1<<i;
            oracle[9*i+:9]=d[9*i+:9];
            tick(); check(pattern(DEPTH-1));
            r=3; wr=0; tick(); check(oracle);
        end
        wr=1; mask='0; d=0; tick(); check(oracle);
        // Physical collisions cannot furnish a known read. The write still lands.
        mask='1; d=pattern(7); tick(); check({WIDTH{1'bx}});
        wr=0; tick(); check(pattern(7));
        done=1;
    end
endmodule

module tb;
    wire a, b, c;
    exercise #(.WIDTH(36)) p(a);
    exercise #(.WIDTH(18)) t(b);
    exercise #(.WIDTH(18), .SWAP(1)) u(c);
    initial begin
        wait(a && b && c);
        $display("PASS DP16KD 512x36 1024x18 A/B");
        $finish;
    end
    initial #20000 $fatal(1,"timeout");
endmodule
