# Standalone read policy check

The [registered comparison](../PROTOCOL.md) uses one attachment with a shared reader and writer. Wire the generated read mover's Q valid to `rd_valid`, the fabric's Q ready to `rd_ready`, and the respective outputs `rd_q_valid` to the fabric and `rd_q_ready` to the mover. Pass both P channels and every address, payload and strobe through without qualification. Observe the writer's valid and ready without changing them. `in_*` comes from the reader's common fall-through FIFO. `out_*` feeds the registered depth-eight writer FIFO.

Pulse `mode_we` once with the accepted MODE write, then pulse `start` with the accepted streamer launch. The policy latches at MODE and cannot be rewritten. Read status bits 0 started, 1 done, 2 error and 3 streaming. Reset the whole path for each run. Reject any error, even a late one. A completed job requires mover busy to have risen and fallen, all transfers and delayed returns, no held requests and no buffered data. Independently check actual SRAM commits, bytes, port identities, tag and end-to-end results. The response pulses alone only establish delayed grants.

## Exercise the gate

Provide the unmodified serial table Verilog identified in [protocol.json](../protocol.json). From this directory, with `TILE` set to its absolute path, run the following in Bash using Icarus from the pinned OSS CAD Suite.

```bash
set -euo pipefail
test "$(sha256sum "$TILE" | cut -d' ' -f1)" = e2d9751d30cb6e91110fb50ce22506beaf077ee781e232cee480ddc77e3a6e76
DIR=$(mktemp -d)
iverilog -g2012 -Wall -s tb_attachment -o "$DIR/test" wn_attachment.sv tb_attachment.sv "$TILE"
timeout 60s vvp "$DIR/test" | tee "$DIR/result"
grep -Fx 'PASS wn_attachment' "$DIR/result"
```

The fixture supplies ordered single-edge returns and emulates both FIFO interfaces. Both modes exercise 2,112 inputs and 256 checked writes, signed endpoints, full-rate productive bursts, setup fences, read conflicts, writer saturation, final write stalls and delayed busy release. Negative controls include a missing final write response, unsolicited response, malformed request, dropped request under stall, repeated launch and mode rewrite. The isolated test cannot validate the regenerated cluster or establish a job speedup. Compile only `wn_attachment.sv` and the frozen tile into the cluster. Exclude `tb_attachment.sv`.
