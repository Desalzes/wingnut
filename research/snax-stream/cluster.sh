#!/usr/bin/env bash
# Use env -i PATH=/usr/bin:/bin bash cluster.sh ACTION STOCK_LAB NEW_WORK_AREA
set -euo pipefail
umask 077
ulimit -c 0
if [[ $# != 3 || ! $1 =~ ^(generate|headers|app|model)$ ]]; then
    echo 'usage: cluster.sh generate|headers|app|model STOCK_LAB WORK_AREA' >&2
    exit 2
fi
action=$1
kit=$(dirname "$(realpath "$0")")
stock=$(realpath "$2")
work=$(realpath "$3")
[[ "$stock" != / && "$work" != / && "$work" != "$stock" && "$work" != "$stock/"* ]]
[[ "$work" =~ ^/[A-Za-z0-9_./+-]+$ && "$stock" =~ ^/[A-Za-z0-9_./+-]+$ ]]
export SNAX="$work/snax_cluster"
test -f "$SNAX/target/snitch_cluster/cfg/snax_alu_cluster.hjson"
if [[ $action == generate ]]; then
    mkdir "$work"/{home,tmp,cache}
    cp -a "$stock/home/.sbt" "$work/home/"
    cp -a "$stock/cache/"{coursier,llvm-firtool} "$work/cache/"
fi
export HOME="$work/home" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" LANG=C.UTF-8
export PATH="$stock/tools:/usr/bin:/bin" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0
export DO_NOT_TRACK=1 PIP_DISABLE_PIP_VERSION_CHECK=1 CUDA_VISIBLE_DEVICES= HIP_VISIBLE_DEVICES= CONDA_OVERRIDE_CUDA=
export PIXI_HOME="$HOME/.pixi" PIXI_CACHE_DIR="$work/cache/pixi" PIXI_NO_PROGRESS=true
export BENDER_GIT_THROTTLE=2 BENDER_NO_PROGRESS=true MAKEFLAGS=-j2
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export COURSIER_CACHE="$work/cache/coursier" COURSIER_REPOSITORIES=https://repo.maven.apache.org/maven2
export SBT_OPTS="-Dsbt.supershell=false -Dsbt.server.autostart=false -Dsbt.task.cpus=2 -Dsbt.ci=true -Dsbt.override.build.repos=true"
export JAVA_TOOL_OPTIONS="-XX:ActiveProcessorCount=2 -Xmx2600m -Djava.io.tmpdir=$TMPDIR -Duser.home=$HOME"
exec 9<"$TMPDIR"
export XDG_RUNTIME_DIR="/proc/$$/fd/9"
test "$XDG_RUNTIME_DIR" -ef "$TMPDIR"
python3 -IB "$kit/tools/verify.py" rtl "$stock"
python3 -IB "$kit/tools/smoke.py" --build-id "$stock" | cmp - "$stock/built.sha256"
python3 -IB "$kit/tools/smoke.py" "$stock" | cmp - "$stock/smoke.sha256"
cd "$stock/snax_cluster"
target=target/snitch_cluster
cfg=cfg/snax_alu_cluster.hjson
spike=98d2c29e431f3b14feefbda48c5f70c2f451acf2
frozen() {
    pixi run --no-config --frozen bash -ec 'cd "$SNAX"; exec "$@"' _ "$@"
}
case "$action" in
    generate)
        fesvr=work-vlt/riscv-isa-sim
        frozen make -C "$target" -j1 CFG_OVERRIDE="$cfg" "$fesvr/${spike}_unzip"
        diff -qr --no-dereference -x .git -x "$spike" -x "${spike}_unzip" "$stock/spike" "$SNAX/$target/$fesvr"
        frozen make -C "$target" -j1 CFG_OVERRIDE="$cfg" rtl-gen
        ;;
    headers)
        frozen make -C "$target" -j1 CFG_OVERRIDE="$cfg" \
            sw/runtime/common/{snitch_cluster_cfg.h,snitch_cluster_addrmap.h,snitch_cluster_peripheral.h}
        frozen make -C "$target/sw" -j1 CFG_OVERRIDE="$cfg" math runtime/rtl-generic
        ;;
    app)
        frozen make -C "$target/sw/apps/wingnut-stream" -j1 CFG_OVERRIDE="$cfg" all
        ;;
    model)
        frozen make -C "$target" -j2 CFG_OVERRIDE="$cfg" bin/snitch_cluster.vlt
        ;;
esac
python3 -IB "$kit/tools/verify.py" rtl "$stock"
