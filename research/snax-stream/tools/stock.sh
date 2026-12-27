#!/usr/bin/env bash
# Run explicitly under a clean environment as described in STOCK.md.
if [[ ${BASH_SOURCE[0]} != "$0" ]]; then return 2; fi
set -euo pipefail
umask 077
ulimit -c 0
if [[ $# != 2 || ! $1 =~ ^(prepare|smoke)$ || ! $2 =~ ^/[a-zA-Z0-9_.+/-]+$ ]]; then
    echo 'usage: bash stock.sh prepare|smoke ABSOLUTE_LAB_PATH' >&2
    exit 2
fi
KIT=$(dirname "$(realpath "$0")")
LAB=$(realpath -m "$2")
[[ $LAB == "$2" && $LAB != / ]] || exit 2
checkout=$(realpath "$KIT/../../..")
[[ $LAB != "$checkout" && $LAB != "$checkout/"* ]] || exit 2
if [[ $1 == prepare ]]; then
    mkdir "$LAB"
    mkdir "$LAB"/{tools,tmp,cache,home}
else
    test -f "$LAB/built.sha256"
    mkdir "$LAB/run"
    mkdir "$LAB/run/logs"
fi
cd "$LAB"
exec >"$LAB/$1.log" 2>&1
set -x
export HOME="$LAB/home" TMPDIR="$LAB/tmp" XDG_CACHE_HOME="$LAB/cache"
export PATH="$LAB/tools:/usr/bin:/bin" LANG=C.UTF-8
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0
export DO_NOT_TRACK=1 PIP_DISABLE_PIP_VERSION_CHECK=1 CUDA_VISIBLE_DEVICES= HIP_VISIBLE_DEVICES= CONDA_OVERRIDE_CUDA=
export PIXI_HOME="$HOME/.pixi" PIXI_CACHE_DIR="$LAB/cache/pixi" PIXI_NO_PROGRESS=true
export BENDER_GIT_THROTTLE=2 BENDER_NO_PROGRESS=true MAKEFLAGS=-j2
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export COURSIER_CACHE="$LAB/cache/coursier" COURSIER_REPOSITORIES=https://repo.maven.apache.org/maven2
export SBT_OPTS="-Dsbt.supershell=false -Dsbt.server.autostart=false -Dsbt.task.cpus=2 -Dsbt.ci=true -Dsbt.override.build.repos=true"
export JAVA_TOOL_OPTIONS="-XX:ActiveProcessorCount=2 -Xmx2600m -Djava.io.tmpdir=$TMPDIR -Duser.home=$HOME"
# A short alias for sbt's Unix socket directory, still inside this lab.
exec 9<"$TMPDIR"
export XDG_RUNTIME_DIR="/proc/$$/fd/9"
test "$XDG_RUNTIME_DIR" -ef "$TMPDIR"

export SNAX="$LAB/snax_cluster"
cfg=cfg/snax_alu_cluster.hjson
rev=b999090b9bb819d22ccf757f63f0383040392205
spike=98d2c29e431f3b14feefbda48c5f70c2f451acf2
target=target/snitch_cluster
verify() { python3 -I "$KIT/verify.py" "$1" "$LAB"; }
frozen() { pixi run --no-config --frozen "$@"; }

if [[ $1 == smoke ]]; then
    cd "$SNAX"
    verify rtl
    sha256sum -c "$LAB/built.sha256"
    export RUN="$LAB/run"
    rc=0
    frozen bash -ec 'cd "$SNAX/target/snitch_cluster"
        exec timeout --verbose --signal=KILL 120s ./run.py --simulator verilator \
        sw/snax-alu-run.yaml --run-dir "$RUN" -j 1 > "$RUN/wrapper.txt" 2>&1' || rc=$?
    echo "$rc" > "$RUN/status"
    if (( rc != 0 )); then exit "$rc"; fi
    sha256sum -c "$LAB/built.sha256"
    python3 -I "$KIT/smoke.py" "$LAB" > "$LAB/smoke.sha256"
    cd "$LAB"
    sha256sum -c smoke.sha256
    exit 0
fi

git init -q "$SNAX"
cd "$SNAX"
git remote add origin https://github.com/KULeuven-MICAS/snax_cluster.git
git fetch --depth=1 --no-tags origin "$rev"
git checkout --quiet --detach "$rev"
git fsck --no-progress --no-reflogs
git submodule update --init --depth=1
git submodule foreach 'git fsck --no-progress --no-reflogs'
verify source

(
    cd "$LAB/tools"
    archive=pixi-x86_64-unknown-linux-musl.tar.gz
    curl -fsSL --proto '=https' --proto-redir '=https' --max-time 180 \
        "https://github.com/prefix-dev/pixi/releases/download/v0.87.0/$archive" -o "$archive"
    echo "8b101f60fcd7a3792e5788f92477f9e5d77ab7aa57f30ab25e244fbf7bac6aa7  $archive" | sha256sum -c -
    tar -xzf "$archive" --no-same-owner --no-same-permissions pixi
)
pixi install --no-config --locked
verify packages
cp "$KIT/Bender.lock" .
"$SNAX/.pixi/envs/default/bin/bender" checkout
verify checkout

git init -q "$LAB/spike"
git -C "$LAB/spike" fetch --depth=1 --no-tags https://github.com/riscv-software-src/riscv-isa-sim.git "$spike"
git -C "$LAB/spike" checkout --quiet --detach "$spike"
git -C "$LAB/spike" fsck --no-progress --no-reflogs
fesvr=work-vlt/riscv-isa-sim
frozen make -C "$target" -j1 CFG_OVERRIDE="$cfg" "$fesvr/${spike}_unzip"
diff -qr --no-dereference -x .git -x "$spike" -x "${spike}_unzip" "$LAB/spike" "$target/$fesvr"
mkdir -p "$HOME/.sbt"
printf '[repositories]\nlocal\nmaven-central: https://repo.maven.apache.org/maven2/\n' > "$HOME/.sbt/repositories"
frozen make -C "$target" -j1 CFG_OVERRIDE="$cfg" rtl-gen
verify rtl

frozen make -C "$target" -j1 CFG_OVERRIDE="$cfg" \
    sw/runtime/common/{snitch_cluster_cfg.h,snitch_cluster_addrmap.h,snitch_cluster_peripheral.h}
frozen make -C "$target/sw" -j1 CFG_OVERRIDE="$cfg" math runtime/rtl-generic snax/snax-alu
frozen make -C "$target/sw/apps/snax-alu" -j1 CFG_OVERRIDE="$cfg" all
frozen make -C "$target" -j2 CFG_OVERRIDE="$cfg" bin/snitch_cluster.vlt
verify rtl
sha256sum "$target"/{bin/snitch_cluster.vlt,work-vlt/files,sw/apps/snax-alu/{data/data.h,build/snax-alu.elf}} \
    > "$LAB/built.sha256"
