#!/usr/bin/env bash
# Offline recovery from prepared local stock. See README.md.
set -euo pipefail
umask 077
ulimit -c 0
ulimit -f 131072
fail() { echo "$*" >&2; exit 2; }
[[ $# == 2 ]] || fail "usage: bash recover/generate.sh ABSOLUTE_STOCK ABSOLUTE_NEW_OUTPUT"
here=$(dirname "$(realpath -e "$0")")
repo=$(realpath -e "$here/../../..")
stock=$1
out=$2
for p in "$stock" "$out"; do
    [[ $p =~ ^/[A-Za-z0-9_./+-]+$ && $p == "$(realpath -m "$p")" ]] ||
        fail "use absolute canonical paths without whitespace or links"
    [[ $p != "$repo" && $p != "$repo/"* ]] || fail "choose paths outside this checkout"
done
sx="$stock/snax_cluster"
[[ -d "$sx/.git" && -d "$sx/.pixi/envs/default" && -d "$stock/home/.sbt" ]] ||
    fail "expected a prepared stock lab"
[[ $out != "$stock/"* && ! -e $out && ! -L $out ]] || fail "choose a fresh output outside stock"
mkdir "$out"
mkdir "$out/rtl"
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
cpus=$(python3 -IB -c 'import os; print(",".join(map(str,sorted(os.sched_getaffinity(0))[:2])))')

# Hide earlier outputs. The fresh clone uses Git objects, never a stock build tree.
mask=()
for d in target/snitch_cluster/{generated,work-vlt} hw/chisel/{target,project/target}; do
    if [[ -d $sx/$d ]]; then
        mask+=(--size 4096 --tmpfs "$sx/$d" --remount-ro "$sx/$d")
    fi
done
status=0
systemd-run --user --scope -p CPUQuota=200% -p MemoryMax=5G -p MemorySwapMax=0 -p TasksMax=256 \
    nice -n 17 taskset -c "$cpus" timeout -k 10s 8m \
    bwrap --unshare-all --die-with-parent --ro-bind /usr /usr --ro-bind /etc /etc \
    --symlink usr/bin /bin --symlink usr/sbin /sbin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
    --proc /proc --dev /dev --size 1600000000 --tmpfs /tmp \
    --ro-bind "$stock" "$stock" "${mask[@]}" --ro-bind "$repo/research/snax-stream" /src/snax-stream \
    --ro-bind "$here" /src/snax-ecp5/recover --ro-bind "$here/../protocol.json" /src/snax-ecp5/protocol.json \
    --bind "$out/rtl" /export --chdir /tmp --clearenv --setenv PATH /usr/bin:/bin \
    /bin/bash /src/snax-ecp5/recover/inside.sh "$stock" >"$out/generate.log" 2>&1 || status=$?
echo "$status" > "$out/status"
if (( status )); then
    echo "recovery failed, see $out/generate.log" >&2
    exit "$status"
fi
sed -n 's/^RECEIPT //p' "$out/generate.log" > "$out/receipt.json"
python3 -IB "$here/check.py" verify "$out"
