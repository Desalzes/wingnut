# EXP-070 external memory gate

Call `overlay.apply(Path(snax_root))` once on a private copy of the pinned SNAX checkout before building the harness. Keep `gate.svh` beside `overlay.py`. The transformer checks both original hashes and embeds the gate directly into the two existing sources. Use a fresh run directory with an empty `logs/` subdirectory. Supply exactly one `+wn_gap=N` after the ELF. The launcher must reject duplicate options. The HDL rejects missing, unsupported and noncanonical settings.

Only the 512-bit register port consumes the setting. Zero selects the native bypass. At 1, 4 and 16 the next eligible edge after an acceptance at edge t is t+N. Idle edges count. A global reset cancels cooldown and held requests. The same permission qualifies ready toward the adapter and valid toward the DPI memory. DPI writes take effect on valid alone in the stock memory. The 64-bit register path keeps its stock ready and request wiring.

## Trace contract

The files `logs/wn_wide.trace` and `logs/wn_narrow.trace` use space-separated records. Edge numbering starts at one on the first rising edge, includes reset, and continues across resets.

```text
CONFIG bits gap
RESET edge
REQ edge write ready commit address wstrb wdata rdata
```

All numeric fields are decimal except the last four REQ fields, which are full-width hexadecimal without prefixes. CONFIG occurs once, with gap zero on the narrow port. RESET occurs at each asserted reset edge. Every other rising edge with upstream valid produces one REQ, including stalls. Ready is the upstream response. Commit is the qualified valid at the backing port on that edge. A committed write triggers the native DPI write and a committed read samples the native combinational response. Check full write data and strobes across a stall. The adapter can change both fields during a held read. Read data is zeroed outside accepted reads. The address is the original register address. Align it down to the bus width in bytes before applying byte strobes. Each bit i strobes byte i at aligned address plus i.

## Standalone check

Use the stock Verilator 5.034 and C++ build environment with the pinned Bender checkout. Run from this folder with a new output path. The deliberate fatal controls should have core dumps disabled.

```bash
ulimit -c 0
python3 -IB test_overlay.py --snax "$SNAX" --out "$FRESH"
```

This builds only a small register-bus test with a DPI memory double. It compares bypass with gap one, counts writes, exercises read and write stalls, checks both bus widths, verifies reset during a stalled write and checks invalid arguments and broken holds. Keep the separate matched whole-job parity control.
