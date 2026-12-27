  // Passive monitor of the final bank interfaces, after the DMA mux and AMO shim.
  integer bank_log, bank_edge = 0;
  logic [31:0] wn_return = 0;
  logic [7:0] wn_previous = 0;
  wire [7:0] wn_observed = i_snax_alu_cluster.obs_o;
  wire [31:0] wn_cs = i_snax_alu_cluster.i_cluster.mem_cs;
  wire [31:0] wn_we = i_snax_alu_cluster.i_cluster.mem_wen;
  wire [31:0][8:0] wn_addr = i_snax_alu_cluster.i_cluster.mem_add;
  wire [31:0][7:0] wn_be = i_snax_alu_cluster.i_cluster.mem_be;
  wire [31:0][63:0] wn_data = i_snax_alu_cluster.i_cluster.mem_wdata;
  wire [31:0][63:0] wn_reply = i_snax_alu_cluster.i_cluster.mem_rdata;

  initial begin
    bank_log = $fopen("logs/wn_banks.trace", "w");
    if (!bank_log) $fatal(1, "missing bank log");
    if ($bits(i_snax_alu_cluster.i_cluster.mem_cs) != 32 ||
        $bits(i_snax_alu_cluster.i_cluster.mem_add[0]) != 9 ||
        $bits(i_snax_alu_cluster.i_cluster.mem_wdata[0]) != 64 ||
        $bits(i_snax_alu_cluster.obs_o) != 8) $fatal(1, "bank or marker width");
  end

  always @(posedge clk_i) begin
    bank_edge = bank_edge + 1;
    if (bank_edge > 5000000) $fatal(1, "EXP-070 watchdog expired");
    if (!rst_ni) begin
      $fdisplay(bank_log, "RESET %0d", bank_edge);
      wn_previous <= 0;
      wn_return <= 0;
    end else begin
      if (wn_previous != wn_observed)
        $fdisplay(bank_log, "M %0d %02x", bank_edge, wn_observed);
      wn_previous <= wn_observed;
      if (wn_cs != 0 || wn_return != 0) begin
        for (int bank = 0; bank < 32; bank++) begin
          if (wn_return[bank])
            $fdisplay(bank_log, "D %0d %0d %016x", bank_edge, bank, wn_reply[bank]);
          if (wn_cs[bank])
            $fdisplay(bank_log, "B %0d %0d %0d %0d %02x %016x",
                      bank_edge, bank, wn_addr[bank], wn_we[bank], wn_be[bank],
                      wn_we[bank] ? wn_data[bank] : 64'b0);
        end
      end
      wn_return <= wn_cs & ~wn_we;
    end
  end
  final begin
    $fdisplay(bank_log, "END %0d", bank_edge);
    $fclose(bank_log);
  end
