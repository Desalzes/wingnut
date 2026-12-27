# Recover the EXP-070 serial table

Use [the exact EXP-068 revision](https://github.com/Desalzes/wingnut/tree/0a0114abf6369d51014ef623c96a63671a4949aa/research/ternary-tile) from [PR #79](https://github.com/Desalzes/wingnut/pull/79). No merge, checkout switch or prebuilt RTL is required. The offline exporter reads two immutable Git blobs and checks their SHA-256 digests before running any generator code.

## Prepare once

Use Bash on Linux x86-64 with Git supporting `--no-lazy-fetch` (tested with 2.53.0), uv and a fresh executable scratch directory. Start at the Wingnut root. If your local clone already contains the commit, skip the fetch. The explicit fetch and dependency setup below can require network access. The export itself uses only local inputs.

```bash
set -euo pipefail
umask 077
REV=0a0114abf6369d51014ef623c96a63671a4949aa
LAB=$(realpath "$(mktemp -d)")
echo "$LAB"
if ! git --no-replace-objects --no-lazy-fetch cat-file -e "$REV^{commit}" 2>/dev/null; then
    git fetch --no-tags https://github.com/Desalzes/wingnut.git "$REV"
fi
git --no-replace-objects --no-lazy-fetch cat-file blob \
    "$REV:research/ternary-tile/requirements.txt" > "$LAB/requirements.txt"
echo "5d7c326c08695a1c433b23f7758911c4e5b96df66356807199157304d882132f  $LAB/requirements.txt" | sha256sum -c -
uv venv --python 3.11.16 "$LAB/venv"
uv pip install --python "$LAB/venv/bin/python3" --only-binary :all: --no-deps -r "$LAB/requirements.txt"
uv pip check --python "$LAB/venv/bin/python3"
```

Set `ARCHIVE` to the absolute path of [oss-cad-suite-linux-x64-20261216.tgz](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-12-16). Verify it before extraction. An existing verified installation works too.

```bash
echo "52d40f6797973d3a07b9f3575e3298188a917503537171ba45fbaa7349e757dc  $ARCHIVE" | sha256sum -c -
tar -xzf "$ARCHIVE" -C "$LAB"
OSS_CAD_SUITE="$LAB/oss-cad-suite"
```

## Export offline

Use the same shell. For a separate local Git repository containing the pinned objects, pass `--repo /path/to/repository`. The default is the checkout containing the script.

```bash
TABLE=$("$LAB/venv/bin/python3" -IB research/snax-stream/table_source.py \
    --suite "$OSS_CAD_SUITE" --out "$LAB/export")
echo "e2d9751d30cb6e91110fb50ce22506beaf077ee781e232cee480ddc77e3a6e76  $TABLE" | sha256sum -c -
```

Pass `"$TABLE"` as the second argument to [integrate.py](integrate.py) after generating the SNAX lab. It points to `$LAB/export/rtl/table/ternary_tile.v`. The helper checks CPython, all six pinned Python dependencies including Amaranth 0.5.10, and the OSS CAD Suite version, Yosys wrapper and executable. Use a new export directory for each attempt. On failure retain the directory and inspect `rtl/*/export.log` if created.

The unmodified `tile.py` exporter writes three source variants. Only `table` supplies the SNAX input. Its RTLIL uses `emit_src=False` and Verilog uses `write_verilog -noattr`. The helper checks the exact bytes of both files and the generator manifest. EXP-068 path normalization applies to downstream CAD JSON only. This export performs no simulation, mapping, placement or timing comparison.
