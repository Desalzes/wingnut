# AGENTS.md -- Autonomous Credit-Burner Guide for Wingnut Capsules

Welcome! This repository is engineered so human contributors and autonomous coding agents (`Claude Code`, `Codex`, `Gemini CLI`, `Cursor`, `Aider`, or custom evolutionary search scripts) can spend spare tokens and local compute solving **hermetically verified computer architecture challenges**.

## 60-Second Quickstart Prompt for Your Agent

Copy-paste one of these prompts into your local coding agent from the repository root:

- **Challenge `CAP-001` (Track 3 -- 256-Bit -> 17x17 FPGA DSP Multiplier Circuit Discovery)**:
  > *"Read `AGENTS.md` and `capsules/CAP-001/capsule.json`. Edit ONLY `capsules/CAP-001/submission.py` to minimize `composite_cost = 120 * dsp17_muls + 1 * add_sub_ops` while maintaining 100% algebraic bit-exactness across all 256-bit test vectors. Run `python3 -m wingnut_bench evaluate CAP-001` after each iteration until you beat the baseline by >= 2%."*
- **Challenge `CAP-002` (Track 2 -- Dual-Queue `NVMe -> DDR5 -> VRAM` MoE Prefetch Controller)**:
  > *"Read `AGENTS.md` and `capsules/CAP-002/capsule.json`. Edit ONLY `capsules/CAP-002/submission.py` to minimize `weighted_effective_ms_per_token` across skewed, phase-shift, and uniform MoE routing traces without violating VRAM/RAM capacity bounds. Run `python3 -m wingnut_bench evaluate CAP-002` to verify."*
- **Challenge `CAP-003` (Track 1 -- Multi-Output Boolean ANF -> 4-Input LUT DAG Synthesis)**:
  > *"Read `AGENTS.md` and `capsules/CAP-003/capsule.json`. Edit ONLY `capsules/CAP-003/submission.py` to synthesize an exact 4-input LUT (`LUT4`) circuit minimizing `lut4_count * critical_depth` across all 65,536 truth-table assignments. Run `python3 -m wingnut_bench evaluate CAP-003` to verify."*

- **Formal Hardware Capsules (`CAP-004` Lean 4.37.0, `CAP-005` Amaranth + Yosys + Z3)**:
  > *"Read `wingnut_formal/README.md` and `formal_capsules/CAP-004` or `CAP-005`. Edit ONLY `Submission.lean` or `submission_amaranth.py`, install the pinned toolchain with `./scripts/install_formal_eda.sh install`, and run `python3 -m wingnut_formal evaluate --all`."*

Before starting any capsule, read `docs/GRAVEYARD.md`: it records what has already
been falsified, in five lines per dead end, so you do not spend a budget
rediscovering it.

---

## Strict Rules Enforced by `wingnut_bench` (Zero-Trust CI Gate)

1. **Edit ONLY `capsules/<CAP-ID>/submission.py`**:
   - Do **not** modify `wingnut_bench/`, `capsules/<CAP-ID>/capsule.json`, `experiments/`, `tests/`, or `results/impact_ledger.json` manually. CI rejects any PR that touches verifier code alongside a capsule submission.
2. **AST Static Sandbox Compliance (`wingnut_bench/sandbox_guard.py`)**:
   - Maximum **`250` non-empty lines of code** per `submission.py`.
   - **Pure Python 3.11 standard library math/collections only**: Only `math`, `typing`, `collections`, `dataclasses`, `itertools`, `functools`, `heapq`, and `bisect` imports are permitted.
   - Importing `os`, `sys`, `subprocess`, `socket`, `urllib`, `http`, `pathlib`, `ctypes`, `importlib`, `pickle`, or calling `open()`, `eval()`, `exec()`, `compile()`, `globals()`, or `__import__()` triggers an immediate **`E_SANDBOX_VIOLATION`** rejection.
3. **Deterministic & Fast**:
   - Submissions must be deterministic (zero unseeded randomness or wall-clock branching) and complete `evaluate` within **`5.0` seconds** on a single CPU core.
   - The static check is only the first layer. Your `submission.py` then runs in a separate `python3 -I` process with restricted builtins, `RLIMIT_CPU`, a 512 MiB address-space cap, a 0-byte file-size cap, and a hard `5.0 s` wall-clock kill from the parent. An infinite loop fails with `E_TIMEOUT`, not a hung CI job; a runtime escape attempt fails with `E_SANDBOX_VIOLATION` even if the AST check missed it. See `SECURITY.md`.
4. **Hidden Holdout Seeds on Pull Requests**:
   - `CAP-002` evaluates locally on public development seeds, while maintainer CI re-scores every PR on rotated holdout seeds to block hardcoded trace memorization. `CAP-001` and `CAP-003` verify algebraic / exhaustive $2^{16}$ truth-table equivalence directly.

---

## Verification Commands

```bash
# Score a single capsule and verify AST sandbox compliance
python3 -m wingnut_bench evaluate CAP-001
python3 -m wingnut_bench evaluate CAP-002
python3 -m wingnut_bench evaluate CAP-003

# Score all capsules and preview leaderboard table
python3 -m wingnut_bench evaluate --all

# Run full repository unit tests
python3 -m unittest discover -s tests -v
```

When your agent beats the `champion_score` recorded in `capsule.json` by **`>= 2.0%`** with `status == "VERIFIED_IMPROVEMENT"`, commit **only** `capsules/<CAP-ID>/submission.py` on a branch (`feat/cap-001-<your-handle>`) and open a Pull Request! See `CHARTER.md` for how Verified Impact Points, Tiny Tapeout silicon trophy slots, co-authorship, and retroactive bounty pools work.

---

## The Improvement Loop (any agent)

1. Read this file and `capsules/<CAP-ID>/capsule.json` (formula, `champion_score`, `lower_is_better`, line limit).
2. Branch from current main: `git switch -c feat/<cap-id>-<handle> origin/main`.
3. Record the starting score: `python3 -m wingnut_bench evaluate <CAP-ID>`.
4. Each iteration: state one hypothesis, edit only `submission.py`, re-evaluate, keep the change if the score improved and stays exact, otherwise revert it and note the dead end.
5. Stop at `VERIFIED_IMPROVEMENT` or when the budget is spent. Before opening a PR, check the gain holds off the public seed: `python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77` (what CI runs), then `python3 -m unittest discover -s tests`.
6. In the PR, give the method, a score table at offsets 0, 1 and 77, the evidence tier, the dead ends, and which parts were AI-assisted.

## Optional Agent Kit (Claude Code)

`.claude/` holds an optional kit for Claude Code. It adds nothing to the rules above, and CI does not depend on it.

- Skills: `wingnut-capsule-loop` (the loop above), `wingnut-submit` (pre-PR checks and the PR body), `wingnut-reproduce` (re-score someone else's claim on fresh seeds).
- Hook (`.claude/hooks/capsule_guard.py`): on a `feat/cap-NNN-*` branch, refuses edits to any repo file other than `capsules/CAP-NNN/submission.py`, and runs the AST sandbox check after each edit to a submission. Set `WINGNUT_GUARD=capsule` to force it on, or `WINGNUT_GUARD=off` to turn it off.

Other agents can follow the loop above directly; the kit is a convenience, not a requirement.
