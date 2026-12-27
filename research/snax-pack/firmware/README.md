# EXP-073 application and offline checks

From `research/snax-pack`, after generating the header and runtime in a fresh work area, install the app once.

```bash
python3 -IB ../snax-stream/sw/overlay.py "$WORK/snax_cluster"
python3 -IB firmware/install.py "$WORK"
```

The installer checks every file in the EXP-070 overlay, inlines the local stripe header and replaces only the C file. Use the existing `cluster.sh app` step to compile it. Do not also run the EXP-071 firmware installer. Then check the exact linked binary from each build.

```bash
export WN_PACK_ELF="$WORK/snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream/build/wingnut-stream.elf"
python3 -IB firmware/elf.py "$WN_PACK_ELF"
python3 -IB -m unittest discover -s firmware -v
```

The ten tests include compiling a native C comparator with `cc` and executing it in a temporary directory. Without `WN_PACK_ELF` five linked tests are skipped. The reader verifies the three load segments, critical symbols, entry, control sites, unrolled loads and stores and loop strides. It returns both full and loaded hashes. Its expected counts describe the software path if executed as linked. Prove actual accesses, handshakes, bank returns and termination separately.

## Shared words and barriers

All offsets below are hexadecimal relative to `0x80000000`. The shared words are 32-bit volatile DRAM objects outside the fixed job scratch region.

| Word | Offset | Writer and reader |
|---|---|---|
| shared_mode | 3070 | Hart 0 writes once after the descriptor read. Both read after the next barrier. |
| job_error | 3074 | Hart 0 stores the descriptor check, then the final error or zero. Both read after the final decision. |
| stripe_error[0] | 3078 | Hart 0 stores its own error or the packer result. Hart 0 reads both errors after the conversion barrier. |
| stripe_error[1] | 307c | Hart 1 stores its own error, or zero for hardware. |
| invalid[0..1] | 3080, 3084 | Layout checks before the entry marker. |

After completed ID 3 the harts synchronize at `448`. The next barrier is at `460` on hardware-path hart 1 and `6e0` otherwise. An illegal trit produces error 3 on the affected software stripe or on hardware-path hart 0. The error bypasses all tile work and outbound DMA. Both harts synchronize at `720` and `774` even on error. The latter barrier follows completed ID 4 on legal jobs. The tag store is at `798`, and the runtime writes `2*error+1` to `tohost` at `2d1c`.
