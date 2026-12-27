#!/usr/bin/env bash
# Stage or compile one independent model. No integrated simulation here.
set -euo pipefail
umask 077
ulimit -c 0
if [[ $# != 7 || ! $1 =~ ^(stage|compile)$ || ! $2 =~ ^0[12]$ || ! $3 =~ ^[DCS]$ ]]; then
    echo 'usage: bash build.sh ACTION BUILD DESIGN STOCK TILE SUITE ROOT' >&2
    exit 2
fi
action=$1 id=$2 arm=$3
stock=$(realpath -e "$4")
tile=$(realpath -e "$5")
suite=$(realpath -e "$6")
root=$(realpath -e "$7")
here=$(dirname "$(realpath -e "$0")")
[[ $root =~ ^/[A-Za-z0-9_./+-]+$ && $root != "$stock" && $root != "$stock/"* ]]
lab="$root/$arm"
work="$lab/design-$id"
cd "$here/../snax-stream"
cluster() {
    env -i PATH=/usr/bin:/bin PYTHONHASHSEED=4 nice -n 17 timeout -k 12s 25m \
        bash cluster.sh "$1" "$stock" "$work"
}
if [[ $action == stage ]]; then
    mkdir -p "$lab"
    [[ ! -e $work && ! -L $work ]]
    python3 -IB stage.py "$stock" "$work"
    cluster generate
    cluster headers
    python3 -IB sw/overlay.py "$work/snax_cluster"
    python3 -IB ../snax-pack/firmware/install.py "$work"
    cluster app
    python3 -IB integrate.py "$work" "$tile"
    python3 -IB diagnostics/instrument.py "$work"
    app="$work/snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream"
    python3 -IB ../snax-pack/firmware/elf.py "$app/build/wingnut-stream.elf" > "$work/linked.json"
    python3 -IB ../snax-pack/attach.py "$work"
    exit 0
fi
set -C
printf '%s\n' "$arm" > "$lab/build-start-$id"
if [[ $arm != S ]]; then
    python3 -IB - "$here" "$work" "$arm" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from direct import install
work, arm = Path(sys.argv[2]), sys.argv[3]
record = install.install(work, arm)
if record != install.verify(work, arm) or record["arm"] != arm:
    raise ValueError("direct installation")
print(record)
PY
fi
cluster model
bash ../snax-drain/driver.sh "$stock" "$work" "$lab/driver-$id"
bash ../snax-drain/driver.sh "$stock" "$work" "$lab/relink-$id"
if [[ $arm == S ]]; then
    env -i PATH=/usr/bin:/bin nice -n 16 timeout -k 10s 10m \
        bash ../snax-pack/checks.sh "$stock" "$work" "$tile" "$suite" "$lab/preflight-$id"
fi
