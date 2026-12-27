#!/usr/bin/env bash
set -euo pipefail
umask 077
ulimit -c 0
[[ "$0" == /src/snax-ecp5/recover/inside.sh && -d /export ]] || exit 2
stock=$1
cd /tmp
mkdir home cache tmp
export HOME=/tmp/home TMPDIR=/tmp/tmp XDG_CACHE_HOME=/tmp/cache LANG=C.UTF-8
export XDG_RUNTIME_DIR=$TMPDIR
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 GIT_OPTIONAL_LOCKS=0
export DO_NOT_TRACK=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
trap 'df -B1 /tmp | tail -1' EXIT
/usr/bin/python3 -IB /src/snax-ecp5/recover/check.py stage "$stock"
cp -a "$stock/home/.sbt" home/
cp -a "$stock/cache"/{coursier,llvm-firtool} cache/
export CONDA_PREFIX="$stock/snax_cluster/.pixi/envs/default"
export PATH="$CONDA_PREFIX/bin:/usr/bin:/bin"
export JAVA_HOME="$CONDA_PREFIX/lib/jvm" JAVA_LD_LIBRARY_PATH="$CONDA_PREFIX/lib/jvm/lib/server"
export COURSIER_CACHE="$XDG_CACHE_HOME/coursier" COURSIER_REPOSITORIES=https://repo.maven.apache.org/maven2
export COURSIER_MODE=offline OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export SBT_OPTS="-Dsbt.supershell=false -Dsbt.server.autostart=false -Dsbt.task.cpus=2 -Dsbt.ci=true -Dsbt.override.build.repos=true -Dsbt.offline=true"
export JAVA_TOOL_OPTIONS="-XX:ActiveProcessorCount=2 -Xmx2400m -Djava.io.tmpdir=$TMPDIR -Duser.home=$HOME"
make -C snax_cluster/target/snitch_cluster -j1 CFG_OVERRIDE=cfg/snax_alu_cluster.hjson \
     VLT_SOURCES= VSIM_SOURCES= VCS_SOURCES= SYN_SOURCES= VERILATOR_VERSION= \
     VERILATOR_ROOT= REGGEN= BENDER=/bin/false rtl-snax-gen
/usr/bin/python3 -IB /src/snax-ecp5/recover/check.py export /export
