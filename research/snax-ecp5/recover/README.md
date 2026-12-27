# Recover the three EXP-075 SNAX sources

Start in `research/snax-ecp5` on Linux x86-64 with Bash, Git, GNU coreutils, Python 3.11+ at `/usr/bin/python3`, a merged `/usr`, a user systemd manager with cgroup v2, taskset and Bubblewrap with network namespaces and sized temporary filesystems. Use the pinned Wingnut sources and a trusted prepared [stock lab](../../snax-stream/STOCK.md) in its original location. Stock preparation is a separate prerequisite and can require network access. The recovery itself runs offline.

Set `STOCK` to that absolute lab directory and `NEW` to an absent external directory with an existing parent. Use canonical paths without whitespace or symlinks. Keep both outside this checkout and the output outside stock. For an independent second build use a separately prepared lab and another new directory.

```bash
set -euo pipefail
python3 -IB recover/test_recover.py
bash recover/generate.sh "$STOCK" "$NEW"
python3 -IB recover/check.py verify "$NEW"
```

The last command checks the exact three files in `rtl/`, the generator status and the portable `receipt.json` without generating anything. Require a successful command and retain the private `generate.log` with each attempt. A matching receipt binds the source bytes. It cannot demonstrate how many independent recoveries produced them.

## Scope and inputs

* The helper pins the existing EXP-070 stage, integration and inventory code and the [registration](../protocol.json). It checks the stock Git revision and gitlinks, Pixi lock and installed package records, and the cached JVM inputs including FIRTool. Keep the prepared environment intact. Package records alone cannot authenticate every executable on disk.
* The stock mount is read-only and old generated directories are hidden. The helper clones SNAX and the required chisel-float gitlink locally, applies the three staged edits in scratch and copies the locked sbt, Coursier and FIRTool caches. It uses two CPUs, a 5 GiB memory limit, a 1.6 GB temporary filesystem and an eight-minute timeout.
* Only the ALU configuration's `rtl-snax-gen` target runs. Make reads the absent `bender_targets.tmp` four times when parsing unused build targets. No Bender file list, cluster wrapper, iDMA generation, simulator or synthesis is needed. Keep the generated tool warnings, including Chisel's wide CSR index warnings. Extra ALU wrappers, the empty forge list and testharness are disposable.
* The three raw preimages must match before exposing the mover's fire and busy signals, bridging those pins and extracting the wrapper header. The exported `snax_alu_Streamer.sv`, `snax_alu_streamer_wrapper.sv` and `header.svh` must match the registered digests. Keep generated sources local and preserve upstream notices. The generated wrappers carry SHL-0.51 notices. This recipe does not relicense the upstream files.
