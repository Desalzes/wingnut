# Inspect DMA completion separately from job timing

Use this optional diagnostic only in a separate build of the [registered two-hart configuration](../PROTOCOL.md). Insert the contents of `dma.svh` immediately after [banks.svh](../rtl/banks.svh) inside `testharness.sv`. Keep the external wide, narrow and CSR monitors. Start each capture in an empty run directory with an empty `logs/` subdirectory and finalize the model normally. Keep the build identity separate. Adding probes changes the executable. This monitor drives no design signals and cannot repair an existing capture.

Run these commands from the Wingnut root with Python 3.11.

```bash
dir=research/snax-stream/diagnostics
python3 -IB -m unittest discover -s "$dir" -p 'test_dma.py' -v
python3 -IB "$dir/dma.py" "${RUN_DIR:?}"
```

The reader uses `logs/wn_{dma,wide,narrow,csr}.trace`. Its JSON records the last accepted DMA W beat, observed busy falls in the outbound phase, the terminal status response in each phase, final external output commit, final B, retirement, narrow success tag and the number of output writes strictly after that tag. An equal-edge tag also fails. CLI exit 0 means these diagnostic checks passed, 1 preserves a boundary or required-poll failure and 2 rejects invalid or missing evidence. A passing diagnostic cannot certify output bytes, prove program control flow or establish performance.

The default accepts the original busy polling or a completed-ID poll. For a separately registered completed-ID wait, append `--require-completed` to require direct observations of IDs 3 and 4 in the respective wait intervals. Each poll must use a nonzero destination register and each loop must leave on the first matching response. Check the branch and register use separately against the ELF and issued instructions. A returned DMCPYI ID alone is insufficient. IDs here assume one channel, one fresh reset, the two fixed inbound copies and one outbound copy, with no wrap. Earlier or unrelated transfers invalidate this check.

## Trace contract

`logs/wn_dma.trace` begins with `DMA1`, three `RESET` records and the initial state at edge 4. Edge indices are decimal and count positive clock edges starting at 1. Other fields are hex. Rows on the same edge follow the order below. The final `END` edge must match the CSR footer.

| Row | Fields after edge | Meaning |
| --- | --- | --- |
| S | next, completed, busy | Pre-edge state, only on change |
| Q | instruction, destination register, operands A and B | Accepted hart 1 request including address programming |
| R | destination register, data, error | Accepted response after the spill register |
| F | source, destination, bytes | Enqueue into the frontend FIFO |
| N | source, destination, bytes | Accepted multidimensional request, increments next ID |
| A | address, ID, length minus one, size, burst | AXI AW handshake |
| W | last, byte strobes | AXI W handshake |
| B | ID, response | AXI B handshake |
| T | last, error | Multidimensional response retirement, increments completed ID |

Match AW, W and B in order on AXI ID zero. AW and W are independent. The checker requires all 292 full-strobe W beats, 4 KiB-safe incrementing bursts, a successful B per burst and retirement on each transfer's final B. For the 32 outbound beats, each actual register-bus commit must follow or coincide with both originating AW and W and occur no later than the corresponding B. The narrow tag must strictly follow the final commit. The reader reports whether retirement preceded the tag separately. It never substitutes another stop edge.

## Why observe both busy and retirement?

In [SNAX b999090](https://github.com/KULeuven-MICAS/snax_cluster/tree/b999090b9bb819d22ccf757f63f0383040392205), `sw/snRuntime/src/dma.h` polls DMSTATI selector 2 for `snrt_dma_wait_all()`. The [pinned iDMA](https://github.com/KULeuven-MICAS/iDMA/tree/e859ffc3dd5bdf726111ac2b202845ef5e8ef800) combines backend and multidimensional activity in `src/frontend/inst64/idma_inst64_top.sv`. In `target/rtl/idma_transport_layer_rw_axi.sv` the write activity signal depends on request valid and ready. The final W handshake can empty this path while downstream buffers still hold writes.

In the configured backend without error handling, `target/rtl/idma_backend_rw_axi.sv` uses the write response and stored last-burst flags for completion. `src/backend/idma_axi_write.sv` gets that response from B. The register-bus bridge [pushes its write response only on a committed write](https://github.com/pulp-platform/register_interface/blob/d6e1d4cdaab7870f4faf3f88a1c788eaf5ac129d/src/axi_lite_to_reg.sv#L131-L135). Inspect B response codes directly because the backend ties its own error bit low. Check the independent external trace even if retirement appears correct.

DMSTATI selector 0 reads the completed counter. `src/frontend/idma_transfer_id_gen.sv` resets next to 2 and completed to 1. The counters advance on N and T respectively. DMCPYI samples next at F, which need not coincide with N. Do not assume arbitrary queued commands receive consecutive IDs. The stock `snrt_dma_wait(tid)` loops while the signed difference is nonpositive. A final completed ID equal to the requested ID would leave that loop waiting.
