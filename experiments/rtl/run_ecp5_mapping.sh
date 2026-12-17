#!/usr/bin/env bash
# FPGA technology mapping only. This does not run place-and-route or estimate Fmax.
set -euo pipefail
cd "$(dirname "$0")"
command -v yosys >/dev/null || { echo "yosys missing" >&2; exit 2; }
mkdir -p reports
for top in adder8_reference adder8_ripple; do
  yosys -Q -T -l "reports/${top}-ecp5.log" -p "read_verilog adder8.v; synth_ecp5 -top ${top} -json reports/${top}-ecp5.json; stat"
done
yosys -V > reports/ecp5-yosys-version.txt
echo "ECP5 mapped netlists and synthesis logs generated; no PnR performed."
