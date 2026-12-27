# A bank read at the end of simulation

**EXP-071 · H2.8 · CYCLE_ACCURATE_RTL_SIM · INCONCLUSIVE**

The first timed job at service gap four produced all 256 correct answers. Its success tag followed the last output write and the DMA completion response. The simulation then ended on a scratchpad read whose return would have been sampled on the next edge. The original reader requires every return, including those outside the job. Consequently there is no valid primary pair and no read-ahead verdict.

## What was observed

This experiment retains [EXP-070](../snax-stream/README.md)'s two-hart SNAX cluster, table, host image, service rule and timing boundary. Both policies wait for completed transfer IDs 3 and 4 instead of polling the DMA busy bit. See the [protocol](PROTOCOL.md) and [counter and event definitions](../snax-stream/diagnostics/ACKS.md).

| Rising edge | Observation in the rejected job |
|---:|---|
| 117073 | The last output beat was accepted on W. |
| 117108 | The last 64 bytes committed to external memory. |
| 117114 | The final successful B response and transfer retirement were observed. |
| 117115 | The completed counter showed 4. |
| 117117, 117118 | The DMA frontend accepted a completed-ID query and replied with 4. |
| 117137 | The narrow success tag committed. This is still the timing endpoint. |
| 117295 | The program stored 1 to `tohost`. |
| 117299 | Bank 25 accepted a read from row 507. The host poll ended simulation at tick 234600. |
| 117300 | The return would be due. There is no sample at this edge. |

The last 32-bit access was at `0x1001fbc8`, from `0x10000000 + 8 × (32 × 507 + 25)` and byte mask `0x0f`. The job occupies `[0x10000000, 0x10008b00)`. All 6,528 workload reads had a return. Overall there were 6,550 reads and 6,549 observed returns. In each of four instruction-traced controls, hart 1 issued `lw s2, 16(sp)` at `0x80002ad0` one edge before a read of this address. There is no instruction trace or bank requester ID for the rejected job. Its precise issuer and its return data remain unknown.

Two independent builds passed 93 control tests each, the 31 structural mutation checks, the memory tests and a model relink. The [registered protocol](https://github.com/Desalzes/wingnut/commit/72bb46a292e46391aab76c879317ae0a70845807) preceded the [frozen apparatus](https://github.com/Desalzes/wingnut/commit/7452b9b0040dd503fe15bf0d0895031710ce7fef). The first capture verified the illegal trit control, four traced jobs at gaps zero and sixteen and eight untraced jobs at gaps zero and one. Job 14 of 21 stopped with `missing final bank return`. Seven later jobs and the entire second capture were left unstarted. No failed receipt was manufactured. The [13-job prefix](evidence/stopped.json) and [terminal observations](evidence/terminal.json) preserve the failure.

## Check the portable evidence

From this directory with Python 3.11 or newer, run

```bash
python3 -IB -m unittest discover -s stopped -v
python3 -IB stopped/terminal.py
```

The small reader regenerates the canonical host input, computes the 256 direct signed products and checks all 32 output beats, the event ordering, the final read and the observation inventory digests. It cannot recreate the raw logs from hashes. The full reader requires the labs below. The post-stop tools in `stopped/` cannot continue a capture or convert a rejected job into a score.

## Reproduce in two fresh labs

Prepare two separate [stock labs](../snax-stream/STOCK.md) and [tile exports](../snax-stream/TABLE.md). Save each stock path before the table guide reuses `LAB`. Use absolute paths in `STOCK1`, `STOCK2`, `TABLE1`, `TABLE2` and `OSS_CAD_SUITE`. Use a trusted Linux x86-64 checkout with Python 3.11, Bash and executable scratch space. The pinned setup requires network access. From the repository root run

```bash
set -euo pipefail
umask 077
ulimit -c 0
cd research/snax-stream
: "${STOCK1:?}" "${STOCK2:?}" "${TABLE1:?}" "${TABLE2:?}" "${OSS_CAD_SUITE:?}"
OUT=$(realpath "$(mktemp -d)")
echo "$OUT"

build_retirement_model() {
    local stock=$1 table=$2 work=$3 checks=$4
    cluster_stage() {
        env -i PATH=/usr/bin:/bin PYTHONHASHSEED=4 nice -n 17 timeout -k 12s 25m \
            bash cluster.sh "$1" "$stock" "$work"
    }
    python3 -IB stage.py "$stock" "$work"
    cluster_stage generate
    cluster_stage headers
    python3 -IB sw/overlay.py "$work/snax_cluster"
    python3 -IB ../snax-retire/firmware.py install "$work"
    cluster_stage app
    python3 -IB integrate.py "$work" "$table"
    python3 -IB diagnostics/instrument.py "$work"
    cluster_stage model
    env -i PATH=/usr/bin:/bin nice -n 16 timeout -k 10s 10m \
        bash ../snax-retire/checks.sh "$stock" "$work" "$table" "$OSS_CAD_SUITE" "$checks"
}

build_retirement_model "$STOCK1" "$TABLE1" "$OUT/design1" "$OUT/checks1" > "$OUT/build1.log" 2>&1
build_retirement_model "$STOCK2" "$TABLE2" "$OUT/design2" "$OUT/checks2" > "$OUT/build2.log" 2>&1
cd ../snax-retire
pair=(--first "$OUT/design1" "$OUT/checks1" "$OUT/batch1"
      --second "$OUT/design2" "$OUT/checks2" "$OUT/batch2")
python3 -IB compare.py --freeze "${pair[@]}" > "$OUT/freeze.log"
```

The same source tree and Python version must be available for the whole replay. Keep both labs at the same paths. The four `retire-pair.json` files bind both plans. A start marker is written before the first model invocation. The freeze console log also includes progress text.

```bash
rc=0
python3 -IB compare.py --run first "${pair[@]}" > "$OUT/first.log" 2>&1 || rc=$?
test "$rc" = 1
grep -Fx 'ValueError: missing final bank return' "$OUT/first.log"
python3 -IB stopped/report.py "${pair[@]}" > "$OUT/observed.json"
python3 -IB stopped/terminal.py --first-output "$OUT/batch1"
python3 -IB - "$OUT/observed.json" evidence/stopped.json <<'PY'
import json, sys
from pathlib import Path
a, b = (json.loads(Path(p).read_bytes()) for p in sys.argv[1:])
if a != b:
    raise SystemExit("different stop or observations")
print("Reproduced EXP-071 stop")
PY
```

Stop if the behavior differs and retain all files. The full replay checks the expected exception origin and exact failing job, every preceding receipt, the raw digests, the outstanding read, model identities and the untouched second plan. Absolute ELF pointers and local receipts are verified in place. They are excluded from the portable raw digest. No result here establishes a silicon speed or a preferred read policy.
