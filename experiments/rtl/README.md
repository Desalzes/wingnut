# Issue #11: first software-only RTL experiment

This is an isolated toolchain smoke test. It does **not** modify the three challenge capsules, their verifier, or the experiment ledger.

## Question

Do an explicit ripple-carry adder and a behavioral `+` adder implement the same unsigned 8-bit addition, including the carry-out? What generic synthesis cells does Yosys report for each?

## Files

- `adder8.v`: combinational 8-bit reference and ripple-carry modules.
- `tb_adder8.v`: exhaustive 65,536-pair Verilog testbench.
- `test_adder8.py`: exhaustive independent Python arithmetic oracle, plus an optional Icarus Verilog test.
- `run_synthesis.sh`: generic Yosys synthesis, version capture and logs.

## Reproduce (Linux)

Python 3.11+ is sufficient for the arithmetic oracle:

```bash
python3 -m unittest discover -s experiments/rtl -p 'test_*.py' -v
```

For RTL simulation and generic synthesis, install `iverilog` and `yosys` using your distribution's package manager, then:

```bash
python3 -m unittest discover -s experiments/rtl -p 'test_*.py' -v
bash experiments/rtl/run_synthesis.sh
```

Record `python3 --version`, `iverilog -V`, `vvp -V`, and `yosys -V` alongside any reports. `reports/` is generated output and should not be committed.

## Evidence and limitations

- Python arithmetic oracle: **software-level functional test**, exhaustive over 65,536 input pairs.
- Verilog testbench: **RTL functional simulation** when Icarus is installed and executed. This combinational design has no clock and does not demonstrate pipeline timing.
- Yosys `stat`: **generic synthesis estimate**, not FPGA-mapped LUT/DSP counts, post-place-and-route frequency, ASIC area, power, or board measurements.
- Comparing generic cell counts cannot establish a speed, energy, or cost advantage.
- A subsequent experiment should target a specified ECP5 device, run nextpnr with at least five placement seeds, and record exact tool versions and timing reports before making physical estimates.
