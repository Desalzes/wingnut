# Build the EXP-073 apparatus without starting the study

Use the [apparatus revision](https://github.com/Desalzes/wingnut/commit/537c0cf1a492c6c5e866f67a8c585b1c966a0fe1) or its accompanying report checkout. The added Markdown and sibling report do not enter the kit inventory. Use Bash, Python 3.11, a host C/C++ toolchain and executable scratch space on Linux x86-64. Start with two independently prepared [stock labs](../snax-stream/STOCK.md) and two [serial table exports](../snax-stream/TABLE.md). Stock preparation uses network access. Set `STOCK1` and `STOCK2` to the absolute lab paths, `TABLE1` and `TABLE2` to the two `ternary_tile.v` files, and `OSS_CAD_SUITE` to the 20261216 installation. Record the distribution Python version used inside the clean environment. The reference used Python 3.14.4 there.

From the repository root run the following in one shell. The model build uses the stock Verilator 5.034. The component-only packer test uses the suite's Verilator. The separate post-exit driver links twice against each build.

```bash
set -euo pipefail
umask 077
ulimit -c 0
: "${STOCK1:?}" "${STOCK2:?}" "${TABLE1:?}" "${TABLE2:?}" "${OSS_CAD_SUITE:?}"
OUT=$(realpath "$(mktemp -d)")
echo "$OUT"
git rev-parse --verify '5ec88980eff3ca41b9d91106f6c132b50d1534e6^{commit}' > "$OUT/registered.rev"
git rev-parse --verify '537c0cf1a492c6c5e866f67a8c585b1c966a0fe1^{commit}' > "$OUT/apparatus.rev"
cd research/snax-stream
build_conversion_model() {
    local id=$1 stock=$2 table=$3 work="$OUT/design-$1" app
    conversion_stage() {
        env -i PATH=/usr/bin:/bin PYTHONHASHSEED=4 nice -n 17 timeout -k 12s 25m \
            bash cluster.sh "$1" "$stock" "$work"
    }
    python3 -IB stage.py "$stock" "$work"
    conversion_stage generate
    conversion_stage headers
    python3 -IB sw/overlay.py "$work/snax_cluster"
    python3 -IB ../snax-pack/firmware/install.py "$work"
    conversion_stage app
    python3 -IB integrate.py "$work" "$table"
    python3 -IB diagnostics/instrument.py "$work"
    app="$work/snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream"
    python3 -IB ../snax-pack/firmware/elf.py "$app/build/wingnut-stream.elf" > "$work/linked.json"
    python3 -IB ../snax-pack/attach.py "$work"
    conversion_stage model
    bash ../snax-drain/driver.sh "$stock" "$work" "$OUT/driver-$id"
    bash ../snax-drain/driver.sh "$stock" "$work" "$OUT/relink-$id"
    env -i PATH=/usr/bin:/bin nice -n 16 timeout -k 10s 10m \
        bash ../snax-pack/checks.sh "$stock" "$work" "$table" "$OSS_CAD_SUITE" "$OUT/preflight-$id"
}

build_conversion_model 01 "$STOCK1" "$TABLE1" > "$OUT/build-01.log" 2>&1
build_conversion_model 02 "$STOCK2" "$TABLE2" > "$OUT/build-02.log" 2>&1
cd ../snax-pack
python3 -IB run_pair.py freeze "$OUT" > "$OUT/freeze.json"
```

Leave the paths and contents fixed. Freezing binds the two complete lab records, including source files, ELF, model objects, driver links, controls and the order of the 24 jobs per build. No integrated conversion job has started. A failure at any stage ends the attempt. Preserve all evidence.

## Reproduce the historical stop in a new lab

Run this block only to reproduce the stopped EXP-073 experiment in a separate lab prepared above, from a checkout with the sibling [report](../snax-pack-report/check.py). Its first job should be rejected by the old address guard. The prospective start marker prevents resumption. A different exception, accepted control, missing file or changed witness is a reproduction failure.

```bash
if python3 -IB run_pair.py first "$OUT" > "$OUT/first.json" 2> "$OUT/first.log"; then
    echo "Unexpected successful campaign" >&2
    exit 1
fi
test ! -s "$OUT/first.json"
test "$(tail -1 "$OUT/first.log")" = 'ValueError: code address'
python3 -IB ../snax-pack-report/check.py --lab "$OUT"
```

There is no second run or timing verdict for this experiment.
