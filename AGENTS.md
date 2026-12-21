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

---

## Mathematical Research (Separate from Scored Capsule Submissions)

For a theory task, use `research/math/README.md` and `research/math/BACKLOG.md`. Pick one open problem, inspect its assumptions and prior art, register a claim using the problem template, then attempt an argument or counterexample. Save useful partial and negative results. A model's confidence or agreement is not proof. Finite computational checks must state their domain; formal proofs must name the checker, version and replay instructions. Register performance experiments separately using existing evidence receipts.

Keep theory work in a separate PR from scored capsule submissions. The following strict rules apply unchanged whenever optimizing a scored capsule.

## Strict Rules Enforced by `wingnut_bench` (Zero-Trust CI Gate)

1. **Edit ONLY `capsules/<CAP-ID>/submission.py`**:
   - Do **not** modify `wingnut_bench/`, `capsules/<CAP-ID>/capsule.json`, `experiments/`, `tests/`, or `results/leaderboard.json` manually. CI rejects any PR that touches verifier code alongside a capsule submission.
2. **AST Static Sandbox Compliance (`wingnut_bench/sandbox_guard.py`)**:
   - Maximum **`250` non-empty lines of code** per `submission.py`.
   - **Pure Python 3.11 standard library math/collections only**: Only `math`, `typing`, `collections`, `dataclasses`, `itertools`, `functools`, `heapq`, and `bisect` imports are permitted.
   - Importing `os`, `sys`, `subprocess`, `socket`, `urllib`, `http`, `pathlib`, `ctypes`, `importlib`, `pickle`, or calling `open()`, `eval()`, `exec()`, `compile()`, `globals()`, or `__import__()` triggers an immediate **`E_SANDBOX_VIOLATION`** rejection.
3. **Deterministic & Fast**:
   - Submissions must be deterministic (zero unseeded randomness or wall-clock branching) and complete `evaluate` within **`5.0` seconds** on a single CPU core.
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

When your agent beats the `champion_score` recorded in `capsule.json` by **`>= 2.0%`** with `status == "VERIFIED_IMPROVEMENT"`, commit **only** `capsules/<CAP-ID>/submission.py` on a branch (`feat/cap-001-<your-handle>`) and open a Pull Request! Merged improvements are recorded in `results/leaderboard.json` and published on `LEADERBOARD.md`.
