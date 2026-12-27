# EXP-077 direct adapter controls

Work from the parent `snax-demand` directory. Use the pinned Python 3 and
OSS CAD Suite (20261216) and a prepared EXP-074 tree immediately after
`snax-pack/attach.py`. Point `PACKED` at the directory containing
`packer.json` and `snax_cluster/`. Give each check a fresh output directory.

```sh
python3 -IB direct/test_install.py "$PACKED" "$SCRATCH/bytes"
python3 -IB direct/check.py "$PACKED" "$SUITE" "$SCRATCH/components"
```

The byte checks operate on new private copies. They verify a one-bit source
difference, detect changed parents or output and reject reinstallation,
a prebuilt model and cross-arm verification. The component checks use the
real generated CSR manager, wrapper and tile, a synthetic CSR host and
scratchpad responders. They exercise the existing tile-only entry without a
packer launch. They omit harts, DMA, cluster execution and job timing.

Each arm consumes synthetic signed data and ternary masks with an independent
integer dot-product oracle. The bench forces three denials each on the first,
two middle and last reads and on the first, middle and last writes. It checks
every offer, response, header pause, immediate replacement where permitted,
signed result, terminal acknowledgment and idle drain. Separate injections
change the operand, spatial and temporal stride, bound, high address or mode,
or introduce an early, missing or absent final reply. The operand fault must
trip the bench. The other faults must trigger the wrapper alarm. See each
arm's `build.log` and each case's `run.log`, `exit` and `logs/`. Width and
case-overlap warnings in the pinned generated tile remain visible. The
component driver rejects other Verilator warnings.

## Installation boundary

Use a separate unbuilt private copy for each direct arm. With `ARM` set to
`D` or `C`, the installation and subsequent read-only verification are

```sh
python3 -IB direct/install.py "$WORK" "$ARM"
python3 -IB direct/install.py "$WORK" "$ARM" --verify
```

Only `generated/snax_alu/snax_alu_wrapper.sv` changes under the target.
The old packer receipt identifies the parent. Save the installer JSON with
the build for the final binding. The generated `snax_alu_Streamer.sv` remains
an input because it defines `snax_alu_ReqRspManager`. The new `i_wn` instances
use only that manager and the original tile. Check the elaborated hierarchy
separately. The original CSR writes provide both bases, counts and temporal
strides. The adapter also checks the two single-lane spatial strides at the
accepted writes since the generated manager omits those outputs.

After START, each grant has a reply on the next edge. A pending response
can never wait. C may replace the consumed word except on a header or at
end of input. Both arms advance the read cursor only on tile consumption.
The tile holds output through stalls. Busy includes the last write reply,
and the next sampled edge exposes status 11. These assumptions apply only
to this fixed tile, data layout and memory response contract.
