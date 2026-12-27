# Reproduce EXP-075

Use Linux x86-64, Bash, Git, Python 3.11+, Make, C++ and [OSS CAD Suite 20261216](../snax-stream/TABLE.md#export-offline). Use ordinary user permissions and fresh paths without whitespace. No hardware is needed. This describes the frozen run. Do not resume a stopped directory. [The published evidence](README.md#check-the-record) can be checked without rebuilding any tools.

## Independent inputs

1. Complete [stock preparation and smoke](../snax-stream/STOCK.md) twice in separate scratch directories. Save the resulting absolute lab paths as `STOCK1` and `STOCK2`.
2. Use the [exact table exporter](../snax-stream/TABLE.md) twice in separate fresh directories. Save the two Verilog paths as `TABLE1` and `TABLE2`. Set `OSS_CAD_SUITE` to the absolute path of the pinned suite. The two table files must be independent and byte-identical.
3. Starting at `research/snax-ecp5`, follow the [generation prerequisites](recover/README.md). Use a user systemd session with an available user bus. The generator runs the RTL target in an isolated copy. At stock Makefile parse time we observed four missing Bender target notices and six W004 Chisel diagnostics. Both stock inventories and the three regenerated source hashes matched. Keep the generator logs.

```bash
set -euo pipefail
: "${STOCK1:?}" "${STOCK2:?}" "${TABLE1:?}" "${TABLE2:?}" "${OSS_CAD_SUITE:?}"
export WN_OSS_CAD_SUITE="$OSS_CAD_SUITE"
D=$(realpath "$(mktemp -d)")
printf 'External lab %s\n' "$D"
bash recover/generate.sh "$STOCK1" "$D/gen1"
bash recover/generate.sh "$STOCK2" "$D/gen2"
for dir in recover route ram .; do
    python3 -IB -m unittest discover -s "$dir" -p 'test_*.py' -v
done
python3 -IB control/check.py --suite "$OSS_CAD_SUITE" --out "$D/guards"
python3 -IB preflight.py "$D/pre" "$OSS_CAD_SUITE" "$D/guards" \
    "$D/gen1" "$TABLE1" "$D/gen2" "$TABLE2"
```

The [preflight](preflight.py) checks the [suite pins](suite.json) and immutable [store control](control/README.md), stages both designs in both labs, lints with slang, runs Verilator RTL, rebuilds expected memory and CSR traffic and rejects mutated observations. Each device request and response is checked against the [host script](jobs.py). The [monitor](observe.svh) captures internal grants, reply identity and mover events for the RTL only. The root-level tests in the loop are the campaign tests. Nested test directories have separate entry points.

## One-shot synthesis

The recorded campaign used a 6 GiB memory limit, no swap, a two-core CPU quota and nice level 14. Keep all output. Each command requires success of the previous stage. Run these steps in the same shell.

```bash
args=("$D/pre" "$OSS_CAD_SUITE" "$D/out")
python3 -IB campaign.py freeze "${args[@]}"
python3 -IB campaign.py map "${args[@]}"
```

The first synthesis stopped here. The tool returns 1, and the Python driver raises a failure. In a new shell restore the printed directory as `D` and the same `OSS_CAD_SUITE`. To inspect that specific stopped state without a new synthesis, run

```bash
python3 -IB evidence/capture.py "$D/pre" "$OSS_CAD_SUITE" "$D/out" "$D/inspection"
cmp evidence/synthesis.txt "$D/inspection/synthesis.txt"
```

The reader expects the same error, pass order and stop boundary. A different diagnostic is a separate finding. Absolute paths and compiled files can change inventory digests. Keep those local raw manifests with their own captures.

## Planned later stages

The [mapping driver](mapping.py) would export simulation Verilog by re-reading the actual mapped JSON, validate the restricted [embedded memory model](ram/README.md) and compare the entire host log using Icarus. Only after four complete mapped checks could `campaign.py route` accept the same three paths. It would place seeds 1 through 5 for both designs in each build. `campaign.py verify` would re-read all sealed files. Neither stage was reached. The earlier [standalone table](https://github.com/Desalzes/wingnut/pull/79) measurements cannot supply the missing timing values.
