#!/usr/bin/env bash
# Recompile one translation unit and link it separately. Never run the model.
set -euo pipefail
umask 077
ulimit -c 0
if [[ $# != 3 ]]; then
    echo "usage: bash driver.sh STOCK WORK NEW_OUTPUT" >&2
    exit 2
fi
exec python3 -IB "$(dirname "$(realpath -e "$0")")/driver.py" "$@"
