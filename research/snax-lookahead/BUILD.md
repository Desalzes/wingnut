# Reproduce EXP-074 in two new labs

Use a checkout that includes this report. The new evidence subdirectory and Markdown report sit outside the frozen measurement files. Use Bash and Python 3.11 on Linux x86-64, host C/C++ compilers and local executable scratch storage. Prepare two separate [stock labs](../snax-stream/STOCK.md) and two [serial table exports](../snax-stream/TABLE.md). Stock preparation needs network access. Use absolute paths with no spaces for `STOCK1`, `STOCK2`, `TABLE1`, `TABLE2` and `OSS_CAD_SUITE`. The table variables name the exported `ternary_tile.v` files. The reference used OSS CAD Suite 20261216, distribution Python 3.14.4 in the clean environment and the stock lab's Verilator 5.034 for the cluster.

Run the following blocks in a single shell, starting at the repository root. The [original build function](../snax-pack/BUILD.md) is repeated here to keep the older study's launch commands separate. Use a fresh directory for every reproduction. No existing registry is required.

```bash
set -euo pipefail
umask 077
ulimit -c 0
: "${STOCK1:?}" "${STOCK2:?}" "${TABLE1:?}" "${TABLE2:?}" "${OSS_CAD_SUITE:?}"
OUT=$(realpath "$(mktemp -d)")
echo "$OUT"
git rev-parse --verify 'a356c43ccd2486cb782ff3084313df4ac50ab942^{commit}' > "$OUT/registered.rev"
git rev-parse --verify 'f5dbf5d339e2b1227b40e36740eca7dc90411fd5^{commit}' > "$OUT/apparatus.rev"
python3 -IB research/snax-lookahead/register.py "$OUT/prior.sqlite"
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
cd ../snax-lookahead
python3 -IB replicate.py test "$OUT" > "$OUT/test.json"
python3 -IB replicate.py freeze "$OUT" > "$OUT/freeze.json"
```

Each preflight checks the parent apparatus, linked executable, stock model, driver relink and new reader tests. Neither matrix has started. Both builds and their local absolute paths must remain in place. A failed control or interrupted launch ends that attempt. Preserve the entire directory. Never mix runs, resume a prefix or use an earlier observation to replace a job.

```bash
python3 -IB replicate.py first "$OUT" > "$OUT/first.json" 2> "$OUT/first.log"
python3 -IB replicate.py second "$OUT" > "$OUT/second.json" 2> "$OUT/second.log"
```

The second command checks the first lab again before starting the second. Only the following read-only audit emits the verdict. It rechecks both labs from their raw files. Run it from the original paths.

```bash
python3 -IB replicate.py verify "$OUT" > "$OUT/verified.json" 2> "$OUT/verify.log"
python3 -IB evidence/collect.py "$OUT" "$OUT/verified.json" > "$OUT/files.json"
cmp evidence/verified.json "$OUT/verified.json"
cmp evidence/files.json "$OUT/files.json"
python3 -IB evidence/check.py
python3 -IB evidence/test_check.py -v
```

The comparison files exclude path-dependent build and driver digests. These remain in the two local `lookahead-plans` manifests. The export reads both sets of receipts and capture bytes, checks the local ELF pointers and removes only those paths. Any mismatch needs investigation. The [stopped EXP-073 record](../snax-pack-report/stopped.json) is a required input, never an observation in this matrix.
