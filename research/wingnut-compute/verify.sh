#!/usr/bin/env bash
# Run from any directory. Use a temporary workspace for the build and generated data.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

python3 -I -B wingnut_preflight.py
python3 -I -B wingnut_preflight.py --vectors > "$work/cases.tsv"
# Pin the complete reference data independently of the generator.
(cd "$work" && sha256sum --check -) < cases.tsv.sha256

"${CXX:-g++}" -std=c++17 -O3 -Wall -Wextra -Werror check.cpp -o "$work/check"
"$work/check" "$work/cases.tsv"

# Change the first sequence from all waits to an entry followed by waits.
sed '2s/00000000/10000000/' "$work/cases.tsv" > "$work/negative.tsv"
status=0
"$work/check" "$work/negative.tsv" > "$work/log" 2>&1 || status=$?
if [[ $status -ne 1 ]] || ! grep -Fxq 'mismatch at row 0 start 0' "$work/log"; then
    cat "$work/log" >&2
    echo "The checker did not reject the altered event at the expected location." >&2
    exit 1
fi
echo 'PASS: C++ detected the altered event at row 0, starting state 0.'
