# How much does read-ahead save once conversion is charged?

**EXP-072 · H2.9 · Falsified in cycle-accurate RTL simulation**

Read-ahead saved **66 of 116,128 cycles** at the primary external service gap of four. The [registered target](PROTOCOL.md) required at least 10%. Both reset pairs on each of two independently built models gave these same counts. Each job runs one 256 × 256 ternary matrix and one signed byte vector, including conversion of the canonical row-major input. One bit selects the mover's credit policy. The same hardware, firmware, output path and checkers serve both arms.

| External gap (edges) | Demand, one credit | Stream, eight credits | Cycles saved | Percent saved |
| ---: | ---: | ---: | ---: | ---: |
| 0 (bypass) | 115,253 | 115,187 | 66 | 0.0573% |
| 1 | 115,253 | 115,187 | 66 | 0.0573% |
| **4** | **116,128** | **116,062** | **66** | **0.0568%** |
| 16 | 119,661 | 119,595 | 66 | 0.0552% |

At gap four, 100 × 116,062 = 11,606,200 exceeds 90 × 116,128 = 10,451,520. The two resets measure determinism. They are repeated runs of the same fixture.

## Where the time went

| Charged interval, primary gap | Demand | Stream |
| --- | ---: | ---: |
| Input and synchronization | 1,171 | 1,171 |
| Convert to group headers and masks | 111,191 | 111,191 |
| Configure | 48 | 48 |
| Mover and tile | 3,464 | 3,400 |
| Poll tail | 42 | 40 |
| Output through committed tag | 212 | 212 |

The mover reached one and eight outstanding inputs respectively. Both had 64 full weight bursts. Streaming saved one cycle per group and two cycles in the polling tail. Even removing the entire mover interval would fall short of 10% with the other intervals fixed. The conversion phase alone took 95.75% of demand cycles. That makes conversion worth testing separately. The comparison says nothing about the area cost of adding hardware, a different memory latency, multiple vectors sharing packed weights or FPGA wall time.

## Completion evidence

Each build passed 93 inherited and 28 additional offline tests before capture. Each then checked an illegal trit, four instruction-traced jobs and sixteen untraced jobs. The illegal input returned error 3 without launching the tile or writing output DMA. Every legal job matched all 256 signed dot products and committed 32 output beats. The DMA frontend returned completed IDs 3 and 4. At gap four in demand mode the final output committed at edge 117108. The last B response arrived at 117114, the frontend accepted the completed-ID query at 117117 and replied with 4 at 117118. The success tag committed at 117137. Timing starts at the marker on 1009 and ends at that tag.

The [previous stop](../snax-retire/README.md) remains inconclusive. Fresh captures matched all 14 earlier prefixes through their original host polls. On the formerly stopped row, the host polled at 117299. The new trace observed zero returning from bank 25, row 507 on 117300. Three further reads also returned by 117314. The fixed 100 extra edges recorded after the poll were outside the charged interval. All 42 jobs had at least 85 final quiet edges in the monitored interfaces. This is finite evidence only.

## Inspect without a simulator

From `research/snax-drain` on Python 3.11, run

```bash
python3 -IB evidence/check.py
python3 -IB -m unittest discover -s evidence -v
```

The [portable comparison](evidence/verified.json) contains the cycle pairs, phase counts, retirement, shutdown and historical evidence, and 21 digests of normalized job records. The reader checks its digest and recomputes the decision. It cannot reconstruct the raw captures. The full verifier below checks both sets of raw observations and linked artifacts. It validates the exact ELF path in each lab before excluding that pointer, command paths and build-specific file identities from the comparison. The loaded program, hardware and observations must agree.

## Rebuild and replay

Use the [registration](https://github.com/Desalzes/wingnut/commit/3c9e54f5625bc6635c367d64bfd10d9de13a2866) and [apparatus](https://github.com/Desalzes/wingnut/commit/8cbd837d192ce3bfe801f891ced4804148e49b74) in this checkout. Start at the repository root with Bash, Python 3.11 and executable scratch space on Linux x86-64. Prepare two [stock labs](../snax-stream/STOCK.md) and two [tile exports](../snax-stream/TABLE.md). The pinned preparation needs network access. Set `STOCK1` and `STOCK2` to the two absolute lab paths, `TABLE1` and `TABLE2` to the exported `ternary_tile.v` files, and `OSS_CAD_SUITE` to the 20261216 installation.

```bash
set -euo pipefail
umask 077
ulimit -c 0
: "${STOCK1:?}" "${STOCK2:?}" "${TABLE1:?}" "${TABLE2:?}" "${OSS_CAD_SUITE:?}"
OUT=$(realpath "$(mktemp -d)")
echo "$OUT"
cd research/snax-stream

build_observation_model() {
    local id=$1 stock=$2 table=$3 work="$OUT/design-$1"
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
        bash ../snax-retire/checks.sh "$stock" "$work" "$table" "$OSS_CAD_SUITE" "$OUT/controls-$id"
    bash ../snax-drain/driver.sh "$stock" "$work" "$OUT/driver-$id"
    bash ../snax-drain/driver.sh "$stock" "$work" "$OUT/relink-$id"
}

build_observation_model 01 "$STOCK1" "$TABLE1" > "$OUT/build-01.log" 2>&1
build_observation_model 02 "$STOCK2" "$TABLE2" > "$OUT/build-02.log" 2>&1
cd ../snax-drain
python3 -IB campaign.py preflight "$OUT" > "$OUT/preflight.json"
python3 -IB campaign.py freeze "$OUT" > "$OUT/freeze.json"
python3 -IB campaign.py first "$OUT" > "$OUT/first.json"
python3 -IB campaign.py second "$OUT" > "$OUT/second.json"
python3 -IB campaign.py verify "$OUT" > "$OUT/verified.json"
cmp evidence/verified.json "$OUT/verified.json"
```

Keep the paths and contents fixed. The first and second commands mark their respective builds as started before dispatch. The second command also rechecks the first. Stop on any error and retain the entire directory. No resumption or replacement of failed observations. Only `verify` can be repeated on complete inputs without starting a model.
