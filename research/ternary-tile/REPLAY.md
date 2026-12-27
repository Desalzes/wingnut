# Reproduce the ECP5 comparison

Run from a clean checkout in Bash on Linux x86-64. The measured environment used CPython 3.11.16, Amaranth 0.5.10 and the [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-12-16) for 2026-12-16, including its cocotb Python environment. Use a C++ build toolchain, GNU Make, Git, uv and an executable temporary filesystem. Keep absolute paths free of spaces. Use the same shell throughout. Apply the [workstation limits](../../REPRODUCIBILITY.md) to the whole run. Our two builds ran serially within a 6 GiB memory limit, no swap and reduced CPU priority.

## Check the published evidence

```bash
set -euo pipefail
cd research/ternary-tile
python3 -IB verify.py | cmp - evidence/comparison.json
python3 -B -m unittest -v test_report test_receipt
```

The portable check regenerates the integer fixtures, expectations and mapped trace hashes. It also checks the three recorded designs, placement identities, resource accounting, tool identifiers, timing constraints and negative controls. It cannot establish the provenance of an arbitrary replacement bundle.

## Prepare the pinned build

Set `ARCHIVE` to the absolute path of `oss-cad-suite-linux-x64-20261216.tgz`. This example unpacks a fresh tree. The scripts call suite tools through their wrappers. Leave the private Python environment first on PATH. The runner selects the suite's separate `tabbypy3` for cocotb.

```bash
umask 077
LAB=$(realpath "$(mktemp -d)")
echo "$LAB"
git rev-parse HEAD > "$LAB/revision"
echo "52d40f6797973d3a07b9f3575e3298188a917503537171ba45fbaa7349e757dc  $ARCHIVE" | sha256sum -c -
tar -xzf "$ARCHIVE" -C "$LAB"
export OSS_CAD_SUITE="$LAB/oss-cad-suite"
uv venv --python 3.11.16 "$LAB/venv"
uv pip install --no-deps --python "$LAB/venv/bin/python3" --only-binary :all: -r requirements.txt
uv pip check --python "$LAB/venv/bin/python3"
export PYTHONDONTWRITEBYTECODE=1 MAKEFLAGS=-j2
export PATH="$LAB/venv/bin:$OSS_CAD_SUITE/bin:$PATH"
python3 -B register.py "$LAB/prior.sqlite"
sha256sum protocol.json PROTOCOL.md "$LAB/prior.sqlite" > "$LAB/registration.sha256"
python3 -B -m unittest discover -s . -v
```

## Run the full study

The output directories must be new. Each failed attempt remains available for diagnosis. Use another fresh root when repeating. A failed or incomplete build cannot establish the area comparison. In particular, do not substitute the mapped smoke run for the full control.

```bash
python3 -B tile.py --out "$LAB/build"
python3 -B simulation.py --build "$LAB/build" --out "$LAB/simulation"
python3 -B flow.py --build "$LAB/build" --out "$LAB/flow" --suite "$OSS_CAD_SUITE"
python3 -IB mapped_check.py --rtl "$LAB/build" --flow "$LAB/flow" --suite "$OSS_CAD_SUITE" --out "$LAB/mapped"
sha256sum -c "$LAB/registration.sha256"
python3 -IB collect.py --build "$LAB/build" --simulation "$LAB/simulation" \
  --flow "$LAB/flow" --mapped "$LAB/mapped" --out "$LAB/measured"
python3 -IB verify.py --replay "$LAB/measured" --flow "$LAB/flow" --suite "$OSS_CAD_SUITE" | cmp - evidence/comparison.json
```

Run the collector in the original build locations. It checks command paths, hashes and test outcomes against the retained files. The replay command verifies the published receipt and compares the new compact data with the published data. It checks the generated RTL, netlists, stimulus, mapped traces, reports, configuration hashes, unrounded Fmax and counters at every seed. Log hashes for `route.log`, `synth.log` and the derived `synth.json` depend on the run. The collector checks them inside each build.

Yosys and nextpnr embed the absolute suite path in `src` and `sources` locations. Installing the same archive elsewhere changes the raw hashes for three mapped JSON files, 15 routed netlists and 15 timing reports. The command above first checks each file against its own raw digest. It then compares [a supplementary manifest](evidence/source-paths.json) with only the suite directory replaced in those source locations. Filenames, line numbers, placement, timing and all other bytes remain in the comparison. Omitting both `--flow` and `--suite` requests literal matching of all 33 original raw hashes. The separate `report.py` utility computes aggregate metrics and has a narrower counter-only comparison. Use the full `verify.py` command for replay.

Keep `$LAB/simulation/*/build.log` for the Verilator diagnostics. The Yosys mappings are in `$LAB/flow/*/mapped.json`. Each `seed-*` directory holds final nextpnr timing and routed netlists. The mapped output contains the actual offers and both sampled traces. This experiment stops before bitstream generation.
