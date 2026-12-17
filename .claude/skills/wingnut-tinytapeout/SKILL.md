---
name: wingnut-tinytapeout
description: Export, simulate, and precheck Wingnut hardware blocks as Tiny Tapeout 1x1 CMOS ASIC tiles (tt_um_desalzes_wingnut_trophy, SKY130 / IHP SG13G2 / GF180MCU). Use when packaging a verified Wingnut core for Tiny Tapeout, checking 1x1 flip-flop budgets, or preparing LibreLane GDSII hardening.
---

# Tiny Tapeout ASIC packaging for Wingnut

Adapted from `TinyTapeout/skills` (`Apache-2.0`).

## Port and ASIC rules (differ from ECP5 FPGA work)

1. **Fixed 8-port top module (`tt_um_<handle>_<name>`)**: keep exact port widths `ui_in[7:0]`, `uo_out[7:0]`, `uio_in[7:0]`, `uio_out[7:0]`, `uio_oe[7:0]`, `ena`, `clk`, `rst_n`. Set `uio_oe` bit `1` for outputs and `0` for inputs.
2. **Explicit reset on every state register**: ASIC flip-flops power up random. Drive synchronous `ClockDomain("sync")` from `clk` and `(~rst_n) | (~ena)`, and strip FPGA `init` attributes (`setattr -unset init */w:*`) when emitting Verilog.
3. **Single clock and `1x1` DFF budget**: clock everything from `clk` (target `<= 50 MHz` on Tiny Tapeout pads). Keep `1x1` designs comfortably below `~250` DFFs (Wingnut's target ceiling in unit tests is `<= 160` DFFs and `0` latches).

## Local Wingnut export and precheck

```bash
# Run cycle-accurate Amaranth testbench + negative control + 1x1 ASIC synthesis check
.venv/bin/python3 -m unittest tests/test_tinytapeout_trophy.py -v

# Export src/tt_um_desalzes_wingnut_trophy.v, info.yaml (yaml_version: 6), and docs/info.md
.venv/bin/python3 -m rtl.tinytapeout.tt_um_wingnut_trophy --out-dir build/tinytapeout
```

## Optional LibreLane RTL-to-GDSII hardening

After copying `build/tinytapeout/` into a Tiny Tapeout template repository (`ttsky-verilog-template`, `ttihp-verilog-template`, or `ttgf-verilog-template`), run `tt_tool.py`:

```bash
export PDK_ROOT=~/ttsetup/pdk PDK=sky130A LIBRELANE_TAG=3.0.14
./tt/tt_tool.py --pdk "$PDK" --create-user-config
./tt/tt_tool.py --pdk "$PDK" --harden
./tt/tt_tool.py --pdk "$PDK" --print-stats
```

Verify `timing__setup_vio__count == 0`, `timing__hold_vio__count == 0`, `route__drc_errors == 0`, `magic__drc_error__count == 0`, and `design__lvs_error__count == 0` in `runs/wokwi/final/metrics.json` before claiming GDSII readiness.
