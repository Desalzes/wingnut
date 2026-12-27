# Build the single-cluster AXPY experiment

Use this guide with the [EXP-067 protocol](PROTOCOL.md) and [registered grid](protocol.json). Build three simulators and twelve RV32 ELFs. Record the Wingnut revision and keep all outputs together. A successful build establishes no cycle result.

Use [Snitch 8142c0f](https://github.com/pulp-platform/snitch_cluster/tree/8142c0f2da6b08dd60f2169d15fb4079a9f44a76) with `cfg/default.json`. The historical [Occamy lock](https://github.com/pulp-platform/occamy/blob/d5d0d8320bb633c36319e5477006d4c17cf0e448/Bender.lock#L165-L169) selects Snitch `da57b043dfe0ba563a55a9d83bf362873c713648`. Thirteen of the fifteen shared dependency revisions differ from the [Snitch lock](https://github.com/pulp-platform/snitch_cluster/blob/8142c0f2da6b08dd60f2169d15fb4079a9f44a76/Bender.lock), including iDMA, FPnew and the instruction cache. Keep the Snitch lock intact.

## Prepare the tools

The recorded native Linux x86-64 build used CPython 3.12.14, uv 0.12.19, GNU Make 4.4.1, GCC/G++ 15.2.0 and DTC 1.7.2. Provide those tools on PATH along with Bash, Git, Perl, GNU coreutils, binutils including `readelf`, tar, gzip, wget, patch and normal C/C++ development headers. The recorded [Ubuntu DTC package](https://archive.ubuntu.com/ubuntu/pool/main/d/device-tree-compiler/device-tree-compiler_1.7.2-2ubuntu1_amd64.deb) was extracted locally. Use a matching system DTC or put the extracted package’s `usr/bin` on PATH.

Place the Linux archives from [Bender 0.31.0](https://github.com/pulp-platform/bender/releases/tag/v0.31.0), [PULP LLVM 22.1.7-pulp-0.3.0](https://github.com/pulp-platform/llvm-project/releases/tag/22.1.7-pulp-0.3.0) and [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases) in one directory and set `ASSETS` to its absolute path. The first two archive hashes below match the publisher's release metadata. The third identifies the locally cached suite. Its Verilator reported `5.055 devel rev v5.054-642-g84128b1b7 (mod)`. The [upstream container recipe](https://github.com/pulp-platform/snitch_cluster/blob/8142c0f2da6b08dd60f2169d15fb4079a9f44a76/util/container/Dockerfile) sources Verilator from IIC-OSIC-TOOLS 2026.02. This run used the native suite.

Run all blocks in one Bash shell from the Wingnut root. Use simple absolute paths without spaces. Set `TMPDIR` to an executable filesystem with space for the extracted tools and three simulator builds. The Snitch dependency checkouts, Python packages and FESVR source require network access on first setup.

```bash
set -euo pipefail
umask 077
GUIDE=$PWD/research/snitch-axpy
LAB=$(realpath "$(mktemp -d)")
SNITCH=$LAB/snitch_cluster
TOOLS=$LAB/tools
mkdir "$TOOLS"
git rev-parse HEAD > "$LAB/wingnut.rev"
echo "$LAB"
(
  cd "$ASSETS"
  sha256sum -c - <<'HASHES'
22470fca2c3e3d29cb0d5f656b89fff0ffee914c6cb5ec3244efc407115aab55  bender-0.31.0-x86_64-linux-gnu-ubuntu24.04.tar.gz
452b4cc64d0fc5515d676b7ae42e5703a109f99dca765988ecb4a7720a82ed08  riscv32-pulp-llvm-ubuntu2204-22.1.7-pulp-0.3.0.tar.gz
52d40f6797973d3a07b9f3575e3298188a917503537171ba45fbaa7349e757dc  oss-cad-suite-linux-x64-20261216.tgz
HASHES
  tar -xzf bender-0.31.0-x86_64-linux-gnu-ubuntu24.04.tar.gz -C "$TOOLS"
  tar -xzf riscv32-pulp-llvm-ubuntu2204-22.1.7-pulp-0.3.0.tar.gz -C "$TOOLS"
  tar -xzf oss-cad-suite-linux-x64-20261216.tgz -C "$TOOLS"
)
export SN_LLVM_BINROOT=$TOOLS/riscv32-pulp-llvm-ubuntu2204-22.1.7-pulp-0.3.0/bin
export UV_PROJECT_ENVIRONMENT=$SNITCH/.venv UV_CACHE_DIR=$LAB/uv-cache
export PATH="$UV_PROJECT_ENVIRONMENT/bin:$SNITCH/target/sim/build/bin:$SN_LLVM_BINROOT:$TOOLS:$TOOLS/oss-cad-suite/bin:$PATH"
echo "0816503d78bf5ea67a8893b3e36314193575b9f2ee73f7cbace62ad69e13bfd1  $SN_LLVM_BINROOT/clang" | sha256sum -c -
echo "1f99525a4e7bd1770871787de38772b0b27b28f2ced860ddd664538a778dda79  $TOOLS/oss-cad-suite/libexec/verilator_bin" | sha256sum -c -
```

## Pin the source and dependencies

The three [software submodules](https://github.com/pulp-platform/snitch_cluster/blob/8142c0f2da6b08dd60f2169d15fb4079a9f44a76/.gitmodules) use the recorded Git links. Bender issued W29 for the locked AXI revision. Verify that exact checkout before proceeding. If it cannot be fetched, preserve the failure and recover a verified copy of that object. Keep [uv.lock](https://github.com/pulp-platform/snitch_cluster/blob/8142c0f2da6b08dd60f2169d15fb4079a9f44a76/uv.lock) frozen. The application verifier uses its pyelftools 0.32.

```bash
REV=8142c0f2da6b08dd60f2169d15fb4079a9f44a76
git init -q "$SNITCH"
cd "$SNITCH"
git remote add origin https://github.com/pulp-platform/snitch_cluster.git
git fetch --depth 1 origin "$REV"
git switch --detach FETCH_HEAD
test "$(git rev-parse HEAD)" = "$REV"
sha256sum -c - <<'HASHES'
1b428b39f2cb8245eb2ead955f023871b60e7d501a36c668aa536e1f29877560  Bender.lock
7a05e1c954ded501fae9d20c69919bf8d3d4010ccd87eb5a58882d19e1a6173b  uv.lock
40323b21011798199565b441bec9848c47ccbdf594b3c8c795a063fae6d09cc1  cfg/default.json
HASHES
git submodule update --init --depth 1 -- sw/deps/riscv-opcodes sw/deps/printf sw/deps/riscv-tests
git submodule status -- sw/deps | tee "$LAB/submodules.txt"
export BENDER_GIT_THROTTLE=2 BENDER_NO_PROGRESS=true
bender checkout
test "$(git -C .bender/git/checkouts/axi-* rev-parse HEAD)" = 0d337aa3cb51d34f149e3666ab574f6ccda193ea
uv sync --frozen --no-dev --python 3.12 --no-python-downloads
hash -r
git diff --exit-code HEAD -- Bender.lock uv.lock cfg/default.json sw/deps
for tool in python3 uv bender clang verilator gcc g++ dtc make; do
  "$tool" --version | sed -n '1p'
done | tee "$LAB/versions.txt"
```

## Build and verify

The stock [Makefile](https://github.com/pulp-platform/snitch_cluster/blob/8142c0f2da6b08dd60f2169d15fb4079a9f44a76/Makefile#L207-L222) fetches [Spike 35d50bc](https://github.com/riscv-software-src/riscv-isa-sim/tree/35d50bc40e59ea1d5566fbd3d9226023821b1bb6) for FESVR and applies its context and device patches. Build stock first to generate the headers, library and source list used by [build_model.py](build_model.py). Explicit configuration prevents the previous `cfg/lru.json` selection from carrying over.

```bash
BENDER_LOCAL=true make CFG_OVERRIDE=cfg/default.json SN_VLT_JOBS=2 verilator 2>&1 | tee "$LAB/stock.log"
test "$(realpath cfg/lru.json)" = "$SNITCH/cfg/default.json"
test -x target/sim/build/bin/snitch_cluster_bin.vlt
sha256sum target/sim/build/bin/snitch_cluster_bin.vlt target/sim/build/work-vlt/verilator.f > "$LAB/stock.sha256"
cd "$GUIDE"
for depth in 1 32; do
  python3 build_model.py --source "$SNITCH" --out "$LAB/model-$depth" --depth "$depth" --jobs 2
done
export AXPY_MATRIX=$LAB/matrix
python3 app.py --source "$SNITCH" --out "$AXPY_MATRIX"
python3 -m unittest discover -s . -p test_app.py -v
git -C "$SNITCH" diff --exit-code HEAD --
```

- Keep stock, depth 1 and depth 32 separate. Each overlay directory must contain `snitch_cluster_bin.vlt`, `command.json`, `compile.log` and `model.json`. Use depth 1 for the 1/1 stock comparison and depth 32 for every matrix point. Omit `--observer` for registered captures.
- [app.py](app.py) builds tiles 128, 256 and 512 with both fused kernels and both buffer modes, sharing one runtime. The recorded Clang identified itself as `22.1.7-4` targeting `riscv32-unknown-unknown-elf`. Require `-O3`, `-mabi=ilp32d`, `+xssr`, `+xfrep` and `+xdma` in the compile commands. All twelve ELF inspections and the matrix test must pass without skips, including dispatch, extensions, marker PCs, inputs and identical array placement.
- Preserve the manifests, logs and hashes for each build. Absolute source paths, debug sections and host tooling can change executable and file-list hashes. Compare those hashes to their own run records. Apply the [protocol](PROTOCOL.md) to verify exact outputs, executed instructions and stock parity before interpreting timing.
