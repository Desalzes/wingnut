#!/usr/bin/env bash
# Synthesis only; generic cell counts are NOT FPGA post-route resources or Fmax.
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v yosys >/dev/null 2>&1; then
  echo "ERROR: yosys not installed" >&2
  exit 2
fi
mkdir -p reports
yosys -Q -T -l reports/reference.log -p 'read_verilog adder8.v; hierarchy -top adder8_reference; proc; opt; techmap; opt; stat'
yosys -Q -T -l reports/ripple.log -p 'read_verilog adder8.v; hierarchy -top adder8_ripple; proc; opt; techmap; opt; stat'
yosys -V > reports/yosys-version.txt
echo "Generic synthesis reports written to experiments/rtl/reports/"
