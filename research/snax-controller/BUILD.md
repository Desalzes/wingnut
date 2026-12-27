# Reproduce EXP-076

Use Linux x86-64, Bash, Make, Git, C++, Python 3.11 or newer and the pinned OSS CAD Suite 20261216. Use a new ordinary-user directory with sufficient space and canonical paths without spaces. A user systemd session is required for source recovery. A [portable replay](README.md#check-the-record) needs only the checkout and Python.

The registration is `f373a0193c6508b8626fb4461b5f6b78daf1baa9`. The frozen measurement kit is `da63ecab7c920b97a55d055a66dd1eb2e49f45ab`. The original run used the two read-only source recoveries and two table exports already bound in EXP-075. To create them from scratch, complete the [stock setup](../snax-stream/STOCK.md) and [table export](../snax-stream/TABLE.md) twice under separate paths. Follow the [source generation requirements](../snax-ecp5/recover/README.md). Supply two absolute stock directories, two independent absolute paths to the byte-identical exported Verilog files and the absolute suite directory below.

## Prepare and test

Start in `research/snax-controller` in the checkout containing the evidence. The generated overlay lives in the external directory. Leave the earlier study sources and records intact. Keep the same Bash session for both blocks.

```bash
set -euo pipefail
umask 077
ulimit -c 0
: "${STOCK1:?}" "${STOCK2:?}" "${TABLE1:?}" "${TABLE2:?}" "${OSS_CAD_SUITE:?}"
export WN_OSS_CAD_SUITE="$OSS_CAD_SUITE"
SRC=$PWD
D=$(realpath "$(mktemp -d)")
printf 'Experiment directory %s\n' "$D"
python3 -IB register.py "$D/prior.sqlite"
python3 -IB ../snax-ecp5/evidence/check.py
python3 -IB test_overlay.py -v
bash ../snax-ecp5/recover/generate.sh "$STOCK1" "$D/gen1"
bash ../snax-ecp5/recover/generate.sh "$STOCK2" "$D/gen2"
mkdir "$D/tree"
python3 -IB stage.py create "$D/tree/research" > "$D/materialized.json"
python3 -IB stage.py verify "$D/tree/research" | cmp - "$D/materialized.json"
cd "$D/tree/research/snax-ecp5"
for dir in recover route ram .; do
    python3 -IB -m unittest discover -s "$dir" -p 'test_*.py' -v
done
python3 -IB control/check.py --suite "$OSS_CAD_SUITE" --out "$D/guards"
python3 -IB preflight.py "$D/pre" "$OSS_CAD_SUITE" "$D/guards" \
    "$D/gen1" "$TABLE1" "$D/gen2" "$TABLE2"
```

The 48-file overlay recreates the original apparatus with one HDL change and extra source and transcript checks. The four overlay tests and 26 inherited tests must pass. Preserve warnings and failed controls. The recorded generation retained the parent Bender and Chisel diagnostics. Existing width and case diagnostics in generated tile RTL are bound in preflight. The ABC combinational-network warning appeared during synthesis. A guard invocation with an unsuitable output location was rejected before preflight. The successful invocation used a fresh directory outside the staged tree.

## Measure once

The recorded commands used a 6 GiB memory limit, no swap, two cores of CPU quota and nice level 14. Leave all failed attempts in place. A new question or post-launch correction requires separate registration. Do not retry a measurement or replace a seed. The registered reader accepts a nextpnr timing-miss exit only after checking a complete routed result and an explicit final timing failure.

```bash
args=("$D/pre" "$OSS_CAD_SUITE" "$D/out")
python3 -IB campaign.py freeze "${args[@]}"
python3 -IB campaign.py map "${args[@]}"
python3 -IB campaign.py route "${args[@]}" > "$D/route.json"
python3 -IB campaign.py verify "${args[@]}" | cmp - "$D/route.json"
cd "$SRC"
python3 -IB stage.py verify "$D/tree/research" | cmp - "$D/materialized.json"
python3 -IB evidence/collect.py "$D/pre" "$D/out" "$D/export"
cmp evidence/results.json "$D/export/results.json"
cmp evidence/paths.json "$D/export/paths.json"
python3 -IB evidence/check.py
python3 -IB evidence/test_check.py -v
```

The full timing record and paths should match. Other manifests include hashes of logs, absolute command arguments and build products that can depend on the lab path and time. Retain each reproduction's own preflight, mappings and seal. The collector reads and validates those local bytes. Compare the raw counts, mapped host responses, tool and source identities as well as the timing record if investigating differences.
