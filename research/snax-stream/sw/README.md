# EXP-070 RV32 application

Use the [registered protocol](../PROTOCOL.md) and a new build tree at the pinned SNAX revision. Generate the one-reader, one-writer streamer and its CSR header first. Use the same locked tool environment as the [stock control](../STOCK.md), with the experiment configuration in `CFG_OVERRIDE` relative to `target/snitch_cluster`. From the Wingnut root, set `SX` to the absolute SNAX source directory. The installer refuses an existing app. Python callers can use `overlay.apply(SX: Path)` and receive the new directory.

```bash
set -euo pipefail
python3 -IB research/snax-stream/sw/overlay.py "${SX:?}"
target="$SX/target/snitch_cluster"
make -C "$target" -j1 CFG_OVERRIDE="${CFG_OVERRIDE:?}" \
    sw/runtime/common/{snitch_cluster_cfg.h,snitch_cluster_addrmap.h,snitch_cluster_peripheral.h}
make -C "$target/sw" -j1 CFG_OVERRIDE="$CFG_OVERRIDE" math runtime/rtl-generic
make -C "$target/sw/apps/wingnut-stream" -j1 CFG_OVERRIDE="$CFG_OVERRIDE" all
```

Use the single `build/wingnut-stream.elf` for both policies. The application uses `common.mk` and its generic RV32 optimization flags. It checks the 13 generated streamer CSR IDs during compilation. The stock two-reader map fails this check. Validate the wrapper's two additional CSRs separately. Before execution check ELF load segments against the simulated host regions, including zero fill. The runtime also checks its end symbol, hart roles, stack and thread pointers, shared allocator and cluster storage. Hart 1 alone reserves 35,584 bytes before dispatch.

## Timed contract

The host supplies the little-endian descriptor at `0x81000000` (exactly 0 or 1), weights at `0x81001000` and activations at `0x81005000`. Reserve a distinct completion word at `0x81000040` and output at `0x81006000`. The application leaves all fixture generation and final comparison to the host. Each hart fences before each hardware barrier. The registered core 0 observable values persist until changed.

| Observable | Boundary |
| --- | --- |
| `0x51` | Start before descriptor read. A barrier holds hart 1 until dispatch. It loads the two arrays only after the mode check. |
| `0x52` | The two inbound DMAs, packing, illegal-code check and store fence have finished. Configuration starts next. |
| `0x53` | The accelerator has reported successful completion and idle. Hart 1 still has to copy the results out. |

Hart 0 reads 4 adjacent weight bytes per aligned word, converts the four bytes together, and scatters byte masks into four different groups. The 64 headers each use one 32-bit activation word followed by zero. Check every byte against the packed digest, accounting for write strobes and order within the scratch region. No payload preparation occurs before the start marker.

Hart 0 requires STATUS (974) and BUSY (971) to read zero before configuration. It writes 960 through 969 in order with the packed and output pointers, zero high words, byte strides of 8 and bounds of 2,112 and 256. It writes MODE (973) then START (970) with 1. Each of at most 100,000 STATUS reads must return accepted and the submitted mode, with no error or reserved bits. Demand permits 1 then 3, stream permits 9 then 11. The first read may already show completion. The final BUSY read must be zero. Retain the separate five-million-edge watchdog because a blocked CSR or DMA wait need not retire.

On success hart 1 transfers 2,048 output bytes and waits. After both synchronize, hart 0 writes `0x51a70001` to completion. **Stop at that committed narrow external write.** Independently check all 256 signed 64-bit host results, all DMA commits, one tag and clean exit. Never use the intermediate observables as substitutes for elapsed job time. Errors write `0xe0000000 | code` and return a nonzero exit from hart 0. Codes 1 through 7 denote layout, descriptor, illegal trit, stale status, bad status, still busy and poll exhaustion respectively.

## Offline test

Run `python3 -IB -m unittest discover -s research/snax-stream/sw -p 'test_sw.py' -v` with a little-endian host C11 compiler named `cc`. It checks installation, the actual packing and status functions, all 256 byte codes at each word lane, the three registered input and packed digests, and a shifted CSR map. Integrated execution and the final output digest require the separate model checks.
