#!/usr/bin/env bash
# EXP-071. Keep the EXP-070 control groups, model relink and memory tests.
set -euo pipefail
umask 077
ulimit -c 0
if [[ $# != 5 ]]; then
    echo "usage: bash checks.sh STOCK WORK TILE SUITE NEW_CHECKS" >&2
    exit 2
fi
cd "$(dirname "$(realpath "$0")")"
stock=$(realpath -e "$1")
work=$(realpath -e "$2")
tile=$(realpath -e "$3")
suite=$(realpath -e "$4")
out=$(realpath -m "$5")
mkdir "$out"
mkdir "$out"/{tmp,home}
export TMPDIR="$out/tmp" HOME="$out/home"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null MAKEFLAGS=-j2
export LANG=C.UTF-8
here=$PWD
python3 -IB design.py > "$out/kit.sha256"
python3 -IB design.py "$work" > "$out/design.json"
python3 -IB versions.py "$stock" "$suite" > "$out/versions.json"
export WN_RETIRE_ELF="$work/snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream/build/wingnut-stream.elf"
export WN_RETIRE_WORK="$work"
python3 -IB -m unittest discover -s . -p 'test_*.py' -v > "$out/retire.log" 2>&1
test "$(tail -1 "$out/retire.log")" = OK
grep '^Ran ' "$out/retire.log"
cd ../snax-stream
python3 -IB -m unittest discover -s diagnostics -p 'test_*.py' -v > "$out/diagnostics.log" 2>&1
test "$(tail -1 "$out/diagnostics.log")" = OK
grep '^Ran ' "$out/diagnostics.log"
test "$(sha256sum "$tile" | cut -d' ' -f1)" = e2d9751d30cb6e91110fb50ce22506beaf077ee781e232cee480ddc77e3a6e76
python3 -IB tools/verify.py rtl "$stock" > "$out/stock.log"
python3 -IB tools/smoke.py --build-id "$stock" | cmp - "$stock/built.sha256"
python3 -IB tools/smoke.py "$stock" | cmp - "$stock/smoke.sha256"
for group in . sw rtl external; do
    name=$(basename "$group")
    if [[ $name == . ]]; then name=host; fi
    python3 -IB -m unittest discover -s "$group" -p 'test_*.py' -v > "$out/$name.log" 2>&1
    test "$(tail -1 "$out/$name.log")" = OK
    grep '^Ran ' "$out/$name.log"
done
python3 -IB "$here/design.py" --controls "$work" > "$out/structure.json"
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
(
    cd "$suite"
    test "$(cat VERSION)" = 20261216
    sha256sum -c - <<'PINS'
6d84be4052a92cf7184c7149506f5db6ac251f99e438a96ae3ce33f326e2ff9d  bin/iverilog
9f6d770762b5e77d81216e5f21a634028a9ee062a724eeb116980bdb6cb110cc  bin/vvp
d4fbac00fd66e2b243511cd407995f12eb01e5f8e05269a24751e573b1cb7c6c  libexec/iverilog
cdd10a63169fd4a23aac16db6002e70b7d64cbf4c01497383245c8d33cee0f7b  libexec/vvp
PINS
) > "$out/icarus.log"
"$suite/bin/iverilog" -g2012 -Wall -s tb_attachment -o "$out/attachment" \
    rtl/wn_attachment.sv rtl/tb_attachment.sv "$tile" > "$out/compile.log" 2>&1
timeout -k 5s 60s "$suite/bin/vvp" "$out/attachment" > "$out/attachment.log" 2>&1
grep -Fx 'PASS wn_attachment' "$out/attachment.log"
(
    snax="$stock/snax_cluster"
    vf="$snax/.pixi/envs/default"
    export VERILATOR_ROOT="$vf/share/verilator" LD_LIBRARY_PATH="$vf/lib"
    export PATH="$vf/bin:/usr/bin:/bin"
    python3 -IB external/test_overlay.py --snax "$snax" --out "$out/dpi"
) > "$out/memory.log" 2>&1
grep -F 'PASS: source guards' "$out/memory.log"
python3 -IB "$here/design.py" | cmp - "$out/kit.sha256"
python3 -IB "$here/design.py" "$work" | cmp - "$out/design.json"
cd "$out"
sha256sum stock.log host.log sw.log rtl.log external.log structure.json icarus.log \
    compile.log attachment.log memory.log > checks.sha256
sha256sum retire.log diagnostics.log design.json kit.sha256 versions.json > retire.sha256
