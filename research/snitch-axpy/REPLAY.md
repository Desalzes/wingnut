# Reproduce the Snitch AXPY measurements

Follow [BUILD.md](BUILD.md) first. Keep the same shell, pinned tools and absolute paths. Use a Linux host with FIFO support and room for several GiB of logs. On shared workstations apply the [resource limits](../../REPRODUCIBILITY.md) to the build and measurement commands.

## Register before capture

The original [protocol](protocol.json) was registered at `9577b3c`. The seed field is zero by convention. No random data or explicit Verilator seed override was used. Check repeatability directly in the observed events.

```bash
cd "$GUIDE"
python3 register.py "$LAB/prior.sqlite"
sha256sum protocol.json PROTOCOL.md "$LAB/prior.sqlite" > "$LAB/registration.sha256"
export SNITCH_TB_MEMORY_AXI="$SNITCH/target/sim/tb/tb_memory_axi.sv"
export AXPY_CAPTURES="$LAB/captures"
export AXPY_MATRIX="$LAB/matrix"
export PYTHONDONTWRITEBYTECODE=1
```

## Capture from reset and verify

Each invocation creates a fresh directory, launches the simulator binary directly and reads all three vectors over its IPC connection. An exit code alone cannot show numerical correctness. The phases contain 8, 8 and 120 observations. A failed run remains on disk. Use a fresh root when repeating and retain the failed attempt.

```bash
python3 grid.py stock --binary "$SNITCH/target/sim/build/bin/snitch_cluster_bin.vlt" \
  --apps "$AXPY_MATRIX" --out "$AXPY_CAPTURES"
python3 grid.py control --binary "$LAB/model-1/snitch_cluster_bin.vlt" \
  --apps "$AXPY_MATRIX" --out "$AXPY_CAPTURES"
python3 grid.py matrix --binary "$LAB/model-32/snitch_cluster_bin.vlt" \
  --apps "$AXPY_MATRIX" --out "$AXPY_CAPTURES"
sha256sum -c "$LAB/registration.sha256"
python3 collect.py --source "$SNITCH" --models "$LAB" --apps "$AXPY_MATRIX" \
  --captures "$AXPY_CAPTURES" --out "$LAB/measured"
set -o pipefail
python3 summarize.py "$LAB/measured/runs.csv" --compare evidence/runs.csv | cmp - "$LAB/measured/comparison.json"
cmp "$LAB/measured/comparison.json" evidence/comparison.json
python3 -m unittest discover -s . -v
```

The two JSON summaries report the primary comparison only. The `--compare` check also matches all 136 rows by name, checks each table independently and compares every counter and output hash. Build and trace hashes must be consistent within each table. They can differ across builds.

The bridge control compares the original testbench with the instrumented version at the same depth, gap and response delay. Require agreement before interpreting the depth-32 matrix. The original run used [simulate.py](simulate.py) individually for the stock and depth-1 runs. The phase commands enumerate the same cases.

[collect.py](collect.py) checks each named application and model against its manifest. [harts.py](harts.py) checks issued instructions, accepted FPU operands, stream configuration, DMA commands, barriers and timestamps. [dma.py](dma.py) verifies backend requests, completions, payloads and strobes. [bus.py](bus.py) verifies the wide configuration, acceptance spacing, FIFO response delays, access direction and vector coverage.

Controls include a changed result bit, substituted input, malformed timing markers, wrong operands, missing and duplicate rows, impossible grant timing and truncated transfers. A failed required run, missing phase or inconsistent replay makes the study inconclusive. The [decision](summarize.py) compares integer cycle counts at the preregistered primary point only. Every other cell is descriptive.

## Optional observation model

The timing decision is independent of the observer. To reconstruct the separate contention tables, add the input-only observer to a fresh depth-32 build after the matrix runs exist.

```bash
python3 build_model.py --source "$SNITCH" --depth 32 --jobs 2 \
  --observer "$GUIDE/observe.sv" --out "$LAB/observe-model"
for phase in primary remaining; do
  python3 probe.py "$phase" --model "$LAB/model-32" --instrumented "$LAB/observe-model" \
    --apps "$AXPY_MATRIX" --captures "$AXPY_CAPTURES" --out "$LAB/probe-$phase"
done
```

[observe.py](observe.py) checks one sample per rising edge, agreement with the delayed event masks and totals, expected arbitration behavior and a disjoint accounting of denials. It counts the half-open interval between the cluster markers. Identical execution and backing traces are mandatory for attribution.

## Reading the CSV

Names encode phase or gap/delay, tile, kernel, buffers and replay number. Timestamps use picoseconds. Timing counters use cycles. `min_compute` and `max_compute` are extrema of summed per-hart compute intervals. `dma_in` and `dma_out` are analogous transfer windows on the DMA hart. Backend waits count valid signals without ready on observed edges. The tracer does not label silent cycles.

`traces` hashes the concatenated binary SHA-256 digests of the nine DASM logs in hart order, followed by the DMA log digest. `wide` covers the WINGNUT event lines. The stock rows have no overlay counters. `output` identifies the returned FP64 bytes. `job_other_bytes` includes the argument grant and `job_text_reads`. `wide_wait` and `other_bytes` span the simulation. `vector_wait` counts blocked request cycles recorded with each eventual vector grant. The peak service ceiling is 64 divided by the configured grant gap in bytes per cycle.

The [receipt](evidence/receipt.json) embeds build versions and hashes six portable artifacts. It was generated in a copy of the registration database using [the registry change](https://github.com/Desalzes/wingnut/pull/73). No historical database is needed to verify this bundle. An independent build can change executable hashes through absolute paths. Compare numerical outputs and events before drawing conclusions.
