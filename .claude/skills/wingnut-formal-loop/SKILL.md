---
name: wingnut-formal-loop
description: Work on Wingnut formal hardware capsules (CAP-004 Lean 4.37 algebraic bounds and CAP-005 Amaranth + Yosys + Z3 k-induction credit-skid buffer). Use when asked to work on CAP-004 or CAP-005, verify formal kernel proofs, or run the Lean/Amaranth trust gates.
---

# Formal hardware capsule loop

Rules live in `AGENTS.md` and `wingnut_formal/README.md`.

## Setup

1. Read `formal_capsules/<CAP-ID>/capsule.json` (`champion_score`, `lower_is_better`, `max_nonempty_lines`, and `toolchain_pin` for `CAP-005`) plus the current submission file (`Submission.lean` or `submission_amaranth.py`).
2. Branch from current main: `git switch -c feat/<cap-id-lowercase>-<handle> origin/main`.
3. Verify the local formal stack:
   - `python3 -m wingnut_formal verify-seed`
   - `python3 -m wingnut_formal evaluate <CAP-ID>`
   Note: `CAP-005` requires native `yosys` (pinned in CI to `YosysHQ/oss-cad-suite-build` `2026-12-16`, `Yosys 0.72+19`) plus `z3`; `yowasp-yosys` alone fails `synth_ecp5` inside WASM when ABC9 spawns `/yosys-abc`.

## Iteration guidelines

- **`CAP-004` (`Submission.lean`, Lean 4.37+)**:
  - Do not feed wide `>=32x32` multipliers monolithically to `bv_decide` (see `workbench/GRAVEYARD.md` `FAIL-003`). Split commutative ring algebra onto `grind` and fixed limb-width bounds onto `bv_decide`.
  - No `axiom`, `opaque`, `sorry`, `admit`, `native_decide`, `ofReduceBool`, `@[extern]`, `skipKernelTC`, or `unsafe`. The locked judge checks `#print axioms` against `{propext, Classical.choice, Quot.sound, *._native.bv_decide.*}` and pinned theorem types.
- **`CAP-005` (`submission_amaranth.py`, Amaranth 0.5.10)**:
  - Only import `amaranth`, `math`, `typing`, `collections`, `dataclasses`, `itertools`, `functools`, `__future__`. Do not import `Assert`, `Assume`, `Cover`, or `Instance`.
  - Keep internal state consistent with black-box 1-step `k`-induction (`SkidProtocolInductionHarness`) and 10-cycle symbolic two-packet data BMC (`SkidDataBmcHarness`).
  - Re-score after each edit via `python3 -m wingnut_formal evaluate CAP-005`.

## Stop and submit

- Stop at `VERIFIED_IMPROVEMENT` (`>= 2.0%` better than `champion_score`), run `python3 -m unittest discover -s tests -v` and `python3 -m wingnut_formal verify-seed`, and change only the submission file in the PR.
