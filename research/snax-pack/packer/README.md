# EXP-073 packer component

From this directory with Verilator 5, a C++ toolchain, Python 3.11 and Yosys on PATH, choose a fresh output directory.

```sh
python3 -IB check.py /tmp/exp073-component
yosys -p 'read_verilog -sv wn_packer.sv; synth -top wn_packer; check -assert'
```

The component test uses synthetic W and X, the actual wrapper body, attachment and trace, and idle streamer and tile substitutes. Use this directory first on the Verilator include path. The older RTL directory has a different file of the same name. Never link the testbench into a cluster.

Each of 256 first-byte values and one illegal final byte runs a complete conversion. Python constructs expected words from individual trits and destination records. The testbench checks the offers, grants, return edges, ownership, stalls, resets and status snapshots. Each negative simulation must terminate with its named diagnostic. Offline mutations target the retained sample of one stall-free synthetic conversion. The logs are component evidence only.

For integration insert `wrapper_body.svh` after the generated wrapper port list. Append the unchanged EXP-070 `trace.svh` inside that module. Include `wn_packer.sv` as a separate module alongside the original attachment and tile. Preserve the physical port types. The new wrapper keeps the CSR and mover trace formats.

- An accepted 976 read at reset status selects hardware. After its reply, one 975 write of 1 starts `i_pack`. Poll 976 until 3 or 7. Status reads snapshot on acceptance, so a read on the final acknowledgment still returns 1. Only a successful terminal read and reply permit subsequent tile setup. Software goes directly to the original setup. Both use mode 1.
- `pack_start` marks the accepted write. `pack_active` owns both physical ports from the following edge through the last return. `pack_req` and `pack_rsp` are the converter-side arrays. `tcdm_req_o` and `tcdm_rsp_i` observe the mover after its read gate. Check raw physical offers and bank writes separately.
- `pack_status` is the full 32-bit CSR value. Illegal data yields 7 after all writes. `pack_error` latches a protocol fault and causes the wrapper to stop simulation.
