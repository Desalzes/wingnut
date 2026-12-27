# When does the SNAX job finish?

**EXP-070 · H2.7 · CYCLE_ACCURATE_RTL_SIM · INCONCLUSIVE**

Software announced success with six output writes still pending. All 256 signed answers were eventually correct. The [registered comparison](PROTOCOL.md) required the output to have committed before the tag. The result gives no verdict on the 10% read-ahead hypothesis.

## What failed

The two-hart job moves a 256 × 256 ternary matrix and a vector into scratch memory. The compute hart converts the inputs, starts the same subset-table tile under either read policy, and waits for the tile and writer. The DMA hart copies the results back. The final step is a 32-bit success tag on a separate narrow port. That step can overtake buffered writes on the wide port.

The registered run stopped on the first demand trial with a sixteen-edge wide service gap. The core and simulator reported success. The verifier raised `payload outside job at 120759`. This was a held request. Its first commit came 15 edges later.

| Rising edge | Observation |
| ---: | --- |
| 120667 | DMA handed off the last W beat. Only 22 of 32 output beats had reached modeled memory. |
| 120668 | DMA busy cleared. The frontend accepted a status request. |
| 120669 | The DMA frontend returned zero. |
| 120670 | Hart 1 recorded the zero result in its destination register. |
| 120673 | Hart 1 issued the final barrier. Both harts next issued at 120675. |
| 120744 | The success tag committed. Rows 208 through 255 still held their initial bytes. |
| 120774 to 120902 | The remaining six beats committed, 384 bytes in total. |
| 120908 | DMA received the last successful B response and retired the transfer. |
| 120909 | The completed counter showed 4. |
| 120952 | The exit write committed. |

Read the [32 output beats](evidence/output.tsv), [last DMA events](evidence/dma-tail.txt), [joined observations](evidence/observations.json) and [signal definitions](diagnostics/ACKS.md). Each output beat contains eight little-endian, sign-extended 64-bit results. The tag was 158 edges early relative to the final output write. The simulation has no consumer reading those pending bytes at the tag.

The early exit from the wait is specific to the tested [SNAX source](https://github.com/KULeuven-MICAS/snax_cluster/blob/b999090b9bb819d22ccf757f63f0383040392205/sw/snRuntime/src/dma.h#L209-L219), [DMA configuration](diagnostics/ACKS.md) and memory model. The [iDMA programming model](https://pulp-platform.github.io/iDMA/architecture/programming-model/) associates completion with the response. Here `snrt_dma_wait_all()` polled busy, which went low before that response. The inbound wait also returned before retirement, though the observed CPU reads followed the inbound commits.

## What the checks establish

- We registered H2.7 in [440cd4c](https://github.com/Desalzes/wingnut/commit/440cd4cd741661561055240ddf082170f29f0de1) and froze the measurement kit at [9237ed1](https://github.com/Desalzes/wingnut/commit/9237ed12d9cfa0593e18af1775a7f80e3477c16b). The tools under `diagnostics/` came after the stop. They never select a score, extend a timed interval or change the original validator.
- Each of two separate builds passed the 42 preflight tests, elaboration checks, attachment simulation and external-memory controls. An illegal input was rejected in each integrated model. Two issue-traced bypass runs and twelve untraced runs through gap four passed. Gap zero and one matched after accounting for the gap field. Run 16 of 19 failed. The remaining three jobs were never started.
- A clean second checkout used a separately prepared stock lab and tile export. Both 16-job prefixes have the same 178 portable raw files, including the partial job. The ELF load images matched. Linked model hashes differed. The comparison excludes absolute executable pointers and location-dependent receipts, which are verified separately in each checkout.
- The failed job did not reach the complete bank, CSR, background traffic or phase checks. A separate reader reconstructed the 260 inbound and 32 outbound beats against the original host image. Separate tracing and passive DMA probes reproduced the same five monitor streams and four data images at the failing point. The observer adds only [simulation logging](diagnostics/dma.svh) to a fresh harness and has its own executable identity. The instrumentation evidence cannot be inferred retroactively from the original logs alone.

## Reproduce the stop

Use [STOCK.md](STOCK.md) to prepare and smoke-test a fresh stock lab. Save its absolute path as `STOCK="$LAB"` **before** following [TABLE.md](TABLE.md), which sets a different `LAB`. The latter also defines `TABLE` and `OSS_CAD_SUITE`. Keep all three paths, use Bash on Linux x86-64, and run from a trusted Wingnut checkout. Allow network access for the pinned upstream packages and Spike sources. Use an executable scratch filesystem outside the repository. The no-clobber paths below are intentional. Preserve all logs if a command fails.

```bash
set -euo pipefail
umask 077
ulimit -c 0
cd research/snax-stream
: "${STOCK:?}" "${TABLE:?}" "${OSS_CAD_SUITE:?}"
OUT=$(realpath "$(mktemp -d)")
echo "$OUT"
WORK="$OUT/measured"
CHECKS="$OUT/checks"
BATCH="$OUT/batch"

cluster_step() {
    env -i PATH=/usr/bin:/bin PYTHONHASHSEED=4 nice -n 17 timeout -k 12s 25m \
        bash cluster.sh "$1" "$STOCK" "$2"
}

build_cluster() {
    local copy=$1
    python3 -IB stage.py "$STOCK" "$copy"
    cluster_step generate "$copy"
    cluster_step headers "$copy"
    python3 -IB sw/overlay.py "$copy/snax_cluster"
    cluster_step app "$copy"
    python3 -IB sw/verify_elf.py \
        "$copy/snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream/build/wingnut-stream.elf" \
        > "$copy/application.json"
    python3 -IB integrate.py "$copy" "$TABLE"
    if [[ $2 == observer ]]; then
        python3 -IB diagnostics/instrument.py "$copy"
    fi
    cluster_step model "$copy"
}

build_cluster "$WORK" measured > "$OUT/measured.log" 2>&1
env -i PATH=/usr/bin:/bin nice -n 16 timeout -k 10s 10m \
    bash controls.sh "$STOCK" "$WORK" "$TABLE" "$OSS_CAD_SUITE" "$CHECKS"
python3 -IB measure.py freeze "$WORK" "$CHECKS" "$BATCH"
```

The upstream generator [deduplicates targets with a Python set](https://github.com/KULeuven-MICAS/snax_cluster/blob/b999090b9bb819d22ccf757f63f0383040392205/util/snaxgen/snaxgen.py#L748-L770). An unseeded diagnostic preparation failed on a different target order. Seed 4 in the pinned generator environment reproduced the exact required bytes. Do not reorder the output or remove its digest check.

The following command must **fail**. It is the original run path. Do not continue it, substitute a later endpoint or treat the earlier jobs as a completed comparison.

```bash
rc=0
python3 -IB measure.py run "$WORK" "$CHECKS" "$BATCH" > "$OUT/run.log" 2>&1 || rc=$?
test "$rc" = 1
test "$(tail -1 "$OUT/run.log")" = "ValueError: payload outside job at 120759"
test ! -e "$BATCH/summary.json"
python3 -IB diagnostics/failure.py "$WORK" "$CHECKS" "$BATCH" > "$OUT/stop.json"
```

The stopped-batch reader performs the original read-only verification, requires exactly the verified prefix and named failure in the bus reader, and checks the location-independent digest. A zero status from this reader confirms the failure signature only.

## Reproduce the separate observations

Use the same shell and scratch paths. This step runs the one failing condition twice more, once with instruction tracing on the original executable and once on the separately observed model. Neither invocation resumes the batch.

```bash
python3 -IB -m unittest discover -s diagnostics -v
OBSERVER="$OUT/observer"
TRACE="$OUT/harts"
ACK="$OUT/ack"
build_cluster "$OBSERVER" observer > "$OUT/observer.log" 2>&1
python3 -IB diagnostics/probe.py --capture \
    "$WORK" "$BATCH" "$OBSERVER" "$TRACE" "$ACK" > "$OUT/probe.json"
rc=0
python3 -IB diagnostics/dma.py "$ACK/capture" > "$OUT/dma.json" || rc=$?
test "$rc" = 1
python3 -IB diagnostics/export.py "$WORK" "$CHECKS" "$BATCH" "$OBSERVER" "$TRACE" "$ACK"
```

The DMA CLI returns 1 for late writes and 2 for malformed evidence. The final offline comparison requires all three published witness files to match byte for byte. For a fresh local export, add `--out "$OUT/witness"`. Keep raw directories at their original paths for replay. No performance or purchase decision follows from this incomplete job.
