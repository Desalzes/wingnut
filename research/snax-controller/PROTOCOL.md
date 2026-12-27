# Keep the bus state encoding in both FPGA designs

**EXP-076 · H2.13 · SYNTHESIS_PNR_ESTIMATE**

This is a new prospective registration for [#67](https://github.com/Desalzes/wingnut/issues/67). [EXP-075](../snax-ecp5/README.md) stopped during the first Yosys controller extraction. That receipt stays inconclusive. There are no earlier placements to select from.

## One controlled change

Use the [EXP-075 design and measurement contract](../snax-ecp5/PROTOCOL.md) in full, including its prior work, controls, stop rules and limitations. In both designs replace only the declaration of the [host bus state register](../snax-ecp5/shell.sv#L25) with

```systemverilog
    (* fsm_encoding = "none" *) bus_state_t state;
```

The pinned [Yosys state detector](https://github.com/YosysHQ/yosys/blob/d7ebcc3a7/passes/fsm/fsm_detect.cc#L144-L155) honors this attribute. The goal is to leave the ordinary logic and flip-flops for this bus controller in the synthesis path. Do not disable optimization globally or edit the job phase register. Make no change to a state, condition, payload, stall, handshake, converter, tile, memory, wrapper or pin. No credit, seed, frequency or tool setting may change. The annotation removes one synthesis transformation. We have no clean earlier map against which to measure its area or timing effect.

Validate the original stopped evidence and the [two exact shell digests](protocol.json) before staging. Reuse the two independent source recoveries and two serial table exports as read-only inputs. Bind their existing hashes. Build four fresh RTL controls. Require identical complete host and internal observations to the corresponding EXP-075 controls, including injected errors. Repeat store, RAM model, timing reader and host tests. A dropped or misplaced attribute, a second source edit or a mismatch in any checked observation must stop the study. Reject a deliberately altered input or observation. Before placement, require the synthesis logs to show the job phase controller extracted, the bus state controller excluded, and all four mapped host replays to match. Keep raw diagnostics and all partial attempts.

## Fixed decision

A uses the streamer, bridge, eight credits, serial tile and 4,448-word store. B adds the hardware converter. Use the same 137 pins, one clock and registered interface on ECP5-25F CABGA381 speed 6. Run the original pinned commands on two fresh builds, both variants and seeds 1 through 5. Compare full unrounded static internal clock estimates against 50 MHz and the reference across all seeds. Report raw and packed counts, differences, all critical paths and per-build ranges and medians.

* If all ten A placements reach the target, any valid B miss falsifies retention.
* Support requires every placement in the full 20-row matrix to reach 50 MHz, with matching clean rebuilds.
* A reference miss, incomplete or inconsistent evidence, failed control, timeout or tool error leaves the study inconclusive. Keep completed timing misses. No retries, new targets or substitute seeds. The first failed control ends the campaign. Any subsequent correction needs a new registration.

Freeze before integrated synthesis. Keep cycle results, these static estimates and board suitability separate. No claim about the full cluster, external memory or realized hardware.
