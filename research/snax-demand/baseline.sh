#!/usr/bin/env bash
# Verify a direct model's original link and toolchain. The integrated executable is linked but never run.
set -euo pipefail
umask 077
ulimit -c 0
if [[ $# != 4 ]]; then
    echo 'usage: bash baseline.sh STOCK WORK SUITE NEW_CHECKS' >&2
    exit 2
fi
stock=$(realpath -e "$1")
work=$(realpath -e "$2")
suite=$(realpath -e "$3")
out=$(realpath -m "$4")
cd "$(dirname "$(realpath "$0")")/../snax-pack"
mkdir "$out"
mkdir "$out"/{tmp,home}
export TMPDIR="$out/tmp" HOME="$out/home"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null MAKEFLAGS=-j2
export LANG=C.UTF-8
python3 -IB release.py versions "$stock" "$suite" > "$out/versions.json"
(
    cd "$work/snax_cluster/target/snitch_cluster"
    vf="$stock/snax_cluster/.pixi/envs/default"
    "$vf/bin/x86_64-conda-linux-gnu-c++" -Wl,-O2 -Wl,--sort-common -Wl,--as-needed \
        -Wl,-z,relro -Wl,-z,now -Wl,--disable-new-dtags -Wl,--gc-sections \
        -Wl,--allow-shlib-undefined -Wl,-rpath,"$vf/lib" -Wl,-rpath-link,"$vf/lib" \
        -L"$vf/lib" -std=c++20 -pthread -latomic -L work-vlt/lib -o "$out/relinked" \
        work-vlt/tb/{bootrom,ipc,common_lib,verilator_lib,tb_bin}.o \
        work-vlt/vlt/{verilated,verilated_dpi,verilated_timing,verilated_threads}.o \
        work-vlt/generated/bootdata.o work-vlt/Vtestharness__ALL.a -lfesvr
    cmp bin/snitch_cluster.vlt "$out/relinked"
)
