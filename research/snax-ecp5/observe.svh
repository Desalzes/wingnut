// SPDX-License-Identifier: Apache-2.0
// RTL-only receipt. Include every edge with an active internal memory owner,
// even an idle edge. Edge numbers also bind this observer to the host script.
integer events;
initial begin
    events = $fopen("internal.log", "w");
    if (events == 0) $fatal(1,"trace file");
end
wire accept_input = dut.device.to_valid && dut.device.to_ready;
wire accept_output = dut.device.from_valid && dut.device.from_ready;
always @(posedge clk_i) begin
    if (rst_ni) begin
        if ({dut.fault, dut.store.invalid, dut.device.i_wn.error} !== 3'b000)
            $fatal(1,"store or mover guard");
        if (dut.requests[0].q_valid &&
            {dut.requests[0].q.write, dut.requests[0].q.strb, dut.requests[0].q.amo,
             dut.requests[0].q.user} !== {1'b0, 8'hff, 7'b0}) $fatal(1,"read shape");
        if (dut.requests[1].q_valid &&
            {dut.requests[1].q.write, dut.requests[1].q.strb, dut.requests[1].q.amo,
             dut.requests[1].q.user} !== {1'b1, 8'hff, 7'b0}) $fatal(1,"write shape");
`ifdef WN_PACKER
        if (dut.device.pack_error || (dut.device.pack_active && !dut.store.packing))
            $fatal(1,"packer guard");
`endif
        if (dut.store.running || dut.store.packing) begin
            $fdisplay(events, "D %0d %0d %08h %b %b%b %b%b %016h %016h", frame, tick,
                dut.device.status, dut.device.busy, dut.device.to_valid, dut.device.to_ready,
                dut.device.from_valid, dut.device.from_ready,
                dut.device.to_valid ? dut.device.to_tile : 64'd0,
                dut.device.from_valid ? dut.device.from_tile : 64'd0);
            $fdisplay(events, "M %0d %0d %b%b %b%b %b%b %b%b %b%b %05h %05h %016h %016h",
                frame, tick, dut.store.packing, dut.store.running,
                dut.allow_w, dut.allow_r,
                dut.requests[1].q_valid, dut.requests[0].q_valid,
                dut.responses[1].q_ready, dut.responses[0].q_ready,
                dut.responses[1].p_valid, dut.responses[0].p_valid,
                dut.requests[0].q_valid ? dut.requests[0].q.addr : 17'd0,
                dut.requests[1].q_valid ? dut.requests[1].q.addr : 17'd0,
                dut.requests[1].q_valid ? dut.requests[1].q.data : 64'd0,
                dut.responses[0].p_valid ? dut.responses[0].p.data : 64'd0);
        end
        if (dut.issuing && dut.device_ready)
            $fdisplay(events, "C %0d %0d %b %0d %08h", frame,tick,
                      dut.csr_write,dut.index,dut.value);
        if (dut.take_reply && dut.result_valid)
            $fdisplay(events, "R %0d %0d %08h",frame,tick,dut.result);
        if (dut.device.fire)
            $fdisplay(events,"S %0d %0d",frame,tick);
        if (accept_input)
            $fdisplay(events,"I %0d %0d %016h",frame,tick,dut.device.to_tile);
        if (accept_output)
            $fdisplay(events,"O %0d %0d %016h",frame,tick,dut.device.from_tile);
    end
end
