# Wingnut Verified Hardware Kernel (`wingnut_formal/`)

Permissive (`Apache-2.0` software / `Solderpad SHL-2.1` RTL) two-layer formal verification seed for **Project Wingnut (`Desalzes/wingnut`)**, designed as a clean drop-in overlay that leaves the zero-install `Python 3.11` standard-library capsules (`capsules/CAP-001..003`) 100% untouched.

## Architecture Overview

1. **Layer 1 -- Zero-Mathlib Lean `v4.37.0` Algebraic & Bit-Vector Kernel (`wingnut_formal/lean_lib/WingnutVerifiedSuite.lean`)**
   - Uses core Lean 4's LRAT-certified `bv_decide` (bundled CaDiCaL SAT + kernel LRAT certificate checker) for fixed-width hardware bounds (`MULT18X18D` signed 18-bit ports, 257-bit `secp256k1` Bernstein-Yang `divsteps` halving, and `LUT4` truth-table packing) paired with core Lean 4's `grind` commutative-ring solver to prove arbitrary-width `BitVec w` Karatsuba identities in `< 0.6s` without CNF multiplier blowup or multi-minute Mathlib builds.
   - **Zero-Trust Axiom Gate (`wingnut_formal/trust_gate.py`)**: Statically bans `axiom`, `opaque`, `native_decide`, `ofReduceBool`, `extern`, and `skipKernelTC`, runs a locked `#print axioms` audit whitelisting only `{propext, Classical.choice, Quot.sound, _native.bv_decide.*}`, and checks contributor theorems against pinned judge type signatures so theorem statements cannot be weakened.

2. **Layer 2 -- Amaranth `0.5.10` + Yosys `0.72` + `yosys-smtbmc` (`Z3 5.5.0`) Unbounded `k`-Induction & Lattice ECP5 Gate (`wingnut_formal/rtl_lib/credit_skid_buffer.py`)**
   - Wraps untrusted, AST-sandboxed Amaranth `Elaboratable` modules (`Assert`/`Assume` banned in contributor files) inside a locked two-packet symbolic FIFO + credit-conservation observer (`SkidFormalHarness`).
   - Runs 10-cycle BMC + **unbounded temporal `k`-induction** (`-i -t 6`) in an isolated `/tmp` scratch directory (avoiding `=` path issues in `sby`/`abc9`), verifies non-vacuity via an automated **1-bit credit-hazard mutant canary**, formats VCD counterexamples into compact cycle tables for AI coding agents, and measures physical Lattice ECP5 cell counts (`LUT4`, `TRELLIS_FF`, `PFUMX`, `L6MUX21`) via pinned native `synth_ecp5` (`YosysHQ/oss-cad-suite-build` `2026-12-16`).

## Drop-In Installation & Quickstart

Requirements are declared in `pyproject.toml` (`[project.optional-dependencies]`, `formal`):

```bash
# 1. Install Python formal packages + pinned YosysHQ oss-cad-suite (2026-12-16)
python3 -m pip install amaranth==0.5.10 z3-solver==5.5.0.0
mkdir -p ~/opt && curl -sL https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-16/oss-cad-suite-linux-x64-20261216.tgz | tar -xzf - -C ~/opt

# 2. Fetch prebuilt Zero-Mathlib Lean 4.37.0 Linux binary (~22s)
mkdir -p ~/.cache/wingnut-lean
curl -sL https://github.com/leanprover/lean4/releases/download/v4.37.0/lean-4.37.0-linux.tar.zst \
  | tar --zstd -xf - -C ~/.cache/wingnut-lean
export LEAN_BIN="$HOME/.cache/wingnut-lean/lean-4.37.0-linux/bin/lean"

# 3. Verify Layer 1 + Layer 2 + 1-Bit Mutant Non-Vacuity Canary (< 2.5s total)
python3 -m wingnut_formal verify-seed

# 4. Score Formal Challenge Capsules CAP-004 & CAP-005 (< 2.5s total)
python3 -m wingnut_formal evaluate --all
```

## Included Files

- `wingnut_formal/lean_lib/WingnutVerifiedSuite.lean` -- Reusable `@[bv_normalize]` ECP5 `MULT18X18D`/`LUT4` primitives and 4 core Wingnut theorems.
- `wingnut_formal/trust_gate.py` -- `#print axioms` Lean 4 auditor and Amaranth static AST sandbox.
- `wingnut_formal/rtl_lib/credit_skid_buffer.py` -- Parameterized `VerifiedCreditSkidBuffer`, locked two-packet FIFO `SkidFormalHarness`, VCD agent counterexample formatter, and `synth_ecp5` scorer.
- `wingnut_formal/runner.py` & `wingnut_formal/__main__.py` -- CLI runner for `verify-seed` and `evaluate CAP-004` / `CAP-005` / `--all`.
- `formal_capsules/CAP-004/` -- Lean 4 kernel-checked 4-limb `MULT18X18D` Karatsuba & `secp256k1` `P_C` fold capsule (`champion_score = 1104.0`).
- `formal_capsules/CAP-005/` -- `k`-induction-verified `II=1` EBR credit-skid controller capsule (`champion_score = 119.0`, `57 LUT4` + `31 TRELLIS_FF` on pinned `oss-cad-suite 2026-12-16`).
- `.github/workflows/verify-formal-kernel.yml` -- PR file-isolation + cached Lean 4.37.0 & pinned `oss-cad-suite` CI gate.
