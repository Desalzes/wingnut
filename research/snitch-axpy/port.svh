  // Backing memory, after AXI arbitration. Both directions share this grant.
  localparam int unsigned WingnutDepth = AxiDataWidth == 512 ? @DEPTH@ : 1;
  logic wingnut_gnt, wingnut_valid;
  logic [AxiDataWidth-1:0] wingnut_data;
  wire wingnut_accept = mem_req && wingnut_gnt;

  if (AxiDataWidth == 512) begin : gen_wingnut_wide
    int unsigned gap, latency, cooldown, stalls;
    longint unsigned cycle;
    initial begin
      string arg;
      gap = 1;
      latency = 1;
      if ($test$plusargs("wingnut_gap")) begin
        if (!$value$plusargs("wingnut_gap=%s", arg)) $fatal(1, "Missing wingnut_gap");
        case (arg)
          "1": gap = 1;
          "4": gap = 4;
          "16": gap = 16;
          default: $fatal(1, "Invalid wingnut_gap=%s", arg);
        endcase
      end
      if ($test$plusargs("wingnut_latency")) begin
        if (!$value$plusargs("wingnut_latency=%s", arg)) $fatal(1, "Missing wingnut_latency");
        case (arg)
          "1": latency = 1;
          "8": latency = 8;
          "32": latency = 32;
          default: $fatal(1, "Invalid wingnut_latency=%s", arg);
        endcase
      end
      if (latency > WingnutDepth) $fatal(1, "Latency exceeds adapter depth");
      $display("WINGNUT_CONFIG depth=%0d gap=%0d latency=%0d", WingnutDepth, gap, latency);
    end

    // A stage holds both the response token and the data sampled on acceptance.
    logic [30:0] delayed_valid;
    logic [30:0][AxiDataWidth-1:0] delayed_data;
    wire [31:0] valid_pipe = {delayed_valid, mem_req_q};
    wire [31:0][AxiDataWidth-1:0] data_pipe = {delayed_data, mem_rdata_q};
    assign wingnut_valid = valid_pipe[latency-1];
    assign wingnut_data = data_pipe[latency-1];
    assign wingnut_gnt = (cooldown == 0);

    always_ff @(posedge clk_i or negedge rst_ni) begin
      if (!rst_ni) begin
        delayed_valid <= '0;
        delayed_data <= '0;
        cooldown <= 0;
        cycle <= 0;
        stalls <= 0;
      end else begin
        delayed_valid <= valid_pipe[30:0];
        delayed_data <= data_pipe[30:0];
        cycle <= cycle + 1;
        if (wingnut_accept) begin
          cooldown <= gap - 1;
          stalls <= 0;
          $display("WINGNUT_ACCEPT cycle=%0d time=%0d rw=%s addr=%h strb=%h gap=%0d latency=%0d stalls=%0d",
                   cycle, $time, mem_we ? "W" : "R", mem_addr, mem_strb, gap, latency, stalls);
        end else if (cooldown != 0) begin
          cooldown <= cooldown - 1;
          if (mem_req) stalls <= stalls + 1;
        end
        if (wingnut_valid) $display("WINGNUT_RESPONSE cycle=%0d time=%0d", cycle, $time);
      end
    end
  end else begin : gen_wingnut_narrow
    assign wingnut_gnt = 1'b1;
    assign wingnut_valid = mem_req_q;
    assign wingnut_data = mem_rdata_q;
  end
