// Simulation only. The companion validator checks mode, pins and a single
// physical clock. NOREG still has a synchronous array read. No output stage.
wire [13:0] wn_aa = {ADA13,ADA12,ADA11,ADA10,ADA9,ADA8,ADA7,ADA6,ADA5,ADA4,ADA3,ADA2,ADA1,ADA0};
wire [13:0] wn_ab = {ADB13,ADB12,ADB11,ADB10,ADB9,ADB8,ADB7,ADB6,ADB5,ADB4,ADB3,ADB2,ADB1,ADB0};
wire [17:0] wn_da = {DIA17,DIA16,DIA15,DIA14,DIA13,DIA12,DIA11,DIA10,DIA9,DIA8,DIA7,DIA6,DIA5,DIA4,DIA3,DIA2,DIA1,DIA0};
wire [17:0] wn_db = {DIB17,DIB16,DIB15,DIB14,DIB13,DIB12,DIB11,DIB10,DIB9,DIB8,DIB7,DIB6,DIB5,DIB4,DIB3,DIB2,DIB1,DIB0};
reg [17:0] wn_qa = 0, wn_qb = 0;
assign {DOA17,DOA16,DOA15,DOA14,DOA13,DOA12,DOA11,DOA10,DOA9,DOA8,DOA7,DOA6,DOA5,DOA4,DOA3,DOA2,DOA1,DOA0} = wn_qa;
assign {DOB17,DOB16,DOB15,DOB14,DOB13,DOB12,DOB11,DOB10,DOB9,DOB8,DOB7,DOB6,DOB5,DOB4,DOB3,DOB2,DOB1,DOB0} = wn_qb;

wire wn_a = CEA && {CSA2,CSA1,CSA0} == 0;
wire wn_b = CEB && {CSB2,CSB1,CSB0} == 0;
generate
    if (DATA_WIDTH_A == 36) begin : wn_pdp
        reg [35:0] mem [0:511];
        wire [35:0] data = {wn_db,wn_da};
        wire [8:0] wa = wn_aa[13:5], ra = wn_ab[13:5];
        wire [3:0] mask = (wn_a && WEA) ? wn_aa[3:0] : 4'b0;
        integer i, j;
        initial for (i = 0; i < 512; i = i+1) mem[i] = 0;
        always @(posedge CLKA) begin
            if ((^mask === 1'bx) || (|mask && ^wa === 1'bx))
                $fatal(1, "DP16KD unknown write");
            for (j = 0; j < 4; j = j+1)
                if (mask[j]) mem[wa][9*j+:9] <= data[9*j+:9];
            if (wn_b)
                {wn_qb,wn_qa} <= (|mask && wa == ra) ? 36'bx : mem[ra];
        end
    end else begin : wn_dp
        // Symmetric 18-bit mode, one write-capable port. NORMAL holds
        // that port's output on writes. Either orientation is permitted.
        reg [17:0] mem [0:1023];
        wire [9:0] a = wn_aa[13:4], b = wn_ab[13:4];
        wire [1:0] ma = (wn_a && WEA) ? wn_aa[1:0] : 2'b0;
        wire [1:0] mb = (wn_b && WEB) ? wn_ab[1:0] : 2'b0;
        integer i, j;
        initial for (i = 0; i < 1024; i = i+1) mem[i] = 0;
        always @(posedge CLKA) begin
            if ((^{ma,mb} === 1'bx) || (|ma && ^a === 1'bx) || (|mb && ^b === 1'bx))
                $fatal(1, "DP16KD unknown write");
            if (|ma && |mb) $fatal(1, "DP16KD two writers");
            for (j = 0; j < 2; j = j+1) begin
                if (ma[j]) mem[a][9*j+:9] <= wn_da[9*j+:9];
                if (mb[j]) mem[b][9*j+:9] <= wn_db[9*j+:9];
            end
            if (wn_a && !WEA) wn_qa <= (|mb && a == b) ? 18'bx : mem[a];
            if (wn_b && !WEB) wn_qb <= (|ma && a == b) ? 18'bx : mem[b];
        end
    end
endgenerate
