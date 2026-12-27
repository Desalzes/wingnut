# Reproduce the direct operand comparison

Start with a clean checkout containing this study. Use Linux x86-64, Bash, Git, Python 3.11, Make, C++ and the pinned OSS CAD Suite 20261216. Complete [stock preparation](../snax-stream/STOCK.md) twice and [independent serial table export](../snax-stream/TABLE.md) twice. Provide absolute canonical paths without spaces. Use a new external directory on a volume with room for six full build trees, their intermediates and the raw logs. No board is needed.

The study was registered at `8e95f4e8b58ad4ae2fa0e6d16509813e13313034`. Measurement code froze at `631c80e7baf5750b09ea1d657dede659d664cb0b`. The [control and decision rules](PROTOCOL.md) include the earlier image, observation and physical retirement protocols. Never continue an already attempted job.

## Create six models

Use one Bash session from `research/snax-demand`. Each stage copies a fresh stock tree and generates RTL and firmware. Compilation also relinks the driver twice. S retains the previous installation and passes the complete inherited preflight. D and C install their direct paths before Verilator runs.

```bash
set -euo pipefail
umask 077
ulimit -c 0
: "${STOCK1:?}" "${STOCK2:?}" "${TABLE1:?}" "${TABLE2:?}" "${OSS_CAD_SUITE:?}"
D=$(realpath "$(mktemp -d)")
printf 'Experiment directory %s\n' "$D"
python3 -IB register.py "$D/prior.sqlite"
build_demand_lab() {
    local id=$1 stock=$2 table=$3 arm
    for arm in S D C; do
        bash build.sh stage "$id" "$arm" "$stock" "$table" "$OSS_CAD_SUITE" "$D"
        bash build.sh compile "$id" "$arm" "$stock" "$table" "$OSS_CAD_SUITE" "$D"
        if [[ $arm != S ]]; then
            env -i PATH=/usr/bin:/bin bash baseline.sh "$stock" "$D/$arm/design-$id" \
                "$OSS_CAD_SUITE" "$D/$arm/base-$id"
            cmp "$D/$arm/base-$id/versions.json" "$D/S/preflight-$id/versions.json"
        fi
    done
}
build_demand_lab 01 "$STOCK1" "$TABLE1"
build_demand_lab 02 "$STOCK2" "$TABLE2"
python3 -IB ../snax-lookahead/replicate.py test "$D/S"
```

The two independent lab builds may be prepared in parallel. All six integrated compiler logs had the same 25 Verilator warning headers after normalizing root paths and the generated wrapper line number. These included 19 missing pins, three latches in the test memory path, one shortreal promotion, one implicit signal and one overlapping case. Retain the complete logs. Identical warnings do not establish correctness.

## Check the components and freeze

The direct [component setup](direct/README.md) needs the unmodified packed wrapper from S. It does not execute a cluster job. The original component test read an existing byte-identical EXP-074 wrapper. The commands here take those same pinned sources from the new S build. The digest and cross-arm checks enforce identity.

```bash
PACKED="$D/S/design-01"
( cd direct && sha256sum check.py install.py test_install.py tb_direct.sv \
    wn_direct.sv bridge.svh README.md ) > "$D/component-sources.sha256"
python3 -IB direct/test_install.py "$PACKED" "$D/bytes" > "$D/install.log"
env PATH=/usr/bin:/bin python3 -IB direct/check.py "$PACKED" "$OSS_CAD_SUITE" "$D/components"
python3 -IB component.py "$D" components install.log component-sources.sha256
python3 -IB campaign.py test "$D"
python3 -IB campaign.py freeze "$D" > "$D/freeze.json"
cmp "$D/freeze.json" "$D/demand-plans/pair.json"
```

An initial component compilation stopped on generated tile width and case warnings. The final component control retains those diagnostics only at the pinned tile lines and rejects other warning classes. The initial combined preflight also stopped before any job because a mocked dispatch wrote into a test name. The corrected test captures and checks that message separately. No integrated job was replaced. The final freeze binds 170 source and evidence inputs, both sets of generated designs, all six models and the control records.

## Measure and replay

Preserve the entire working directory and its original paths. The two launch commands create single-use markers in all three relevant design trees. The second command first rechecks the entire first lab without launching a model. A failed control, timeout or integrity mismatch ends the attempt. Keep the partial data and investigate under a separate registration.

```bash
python3 -IB campaign.py first "$D" > "$D/first.json"
python3 -IB campaign.py second "$D" > "$D/second.json"
python3 -IB campaign.py verify "$D" > "$D/verified.json"
python3 -IB campaign.py verify "$D" | cmp - "$D/verified.json"
cmp evidence/verified.json "$D/verified.json"
python3 -IB evidence/collect.py "$D" "$D/verified.json" > "$D/files.json"
cmp evidence/files.json "$D/files.json"
python3 -IB evidence/check.py
python3 -IB -m unittest discover -s evidence -p test_check.py -v
```

Use output files outside the sealed batches, test folders and plans. Identical ELF and loaded application bytes are mandatory. Native model and object hashes can differ with path and build. Each model must agree with its own link records, and the two builds must agree on portable design evidence. The collector validates the ELF pointer before excluding that local path from the portable hash.
