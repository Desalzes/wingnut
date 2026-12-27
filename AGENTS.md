# AGENTS.md -- Autonomous Credit-Burner Guide for Wingnut Capsules

Welcome! This repository is engineered so human contributors and autonomous coding agents (`Claude Code`, `Codex`, `Gemini CLI`, `Cursor`, `Aider`, or custom evolutionary search scripts) can spend spare tokens and local compute solving **hermetically verified computer architecture challenges**.

## 60-Second Quickstart Prompt for Your Agent

Copy-paste one of these prompts into your local coding agent from the repository root:

- **Challenge `CAP-001` (Track 3 -- 256-Bit -> Signed 18-Bit FPGA DSP Multiplier Circuit Discovery)**:
  > *"Read `AGENTS.md` and `capsules/CAP-001/capsule.json`. Edit ONLY `capsules/CAP-001/submission.py` to minimize `composite_dsp_lut_cost = 120 * dsp18_muls + 1 * narrow_add_ops + 2.1 * wide_add_ops (narrow adds are `ADD_A`/`SUB_A`/`ADD_B`/`SUB_B`, wide adds are `ADD_P`/`SUB_P`)` while maintaining exact algebraic bit-equivalence and keeping all MUL18 operands in the signed 18-bit range [-131072, 131071] for every permitted limb input. Run `python3 -m wingnut_bench evaluate CAP-001` after each iteration until you beat the baseline by >= 2%."*
- **Challenge `CAP-002` (Track 2 -- Dual-Queue `NVMe -> DDR5 -> VRAM` MoE Prefetch Controller)**:
  > *"Read `AGENTS.md` and `capsules/CAP-002/capsule.json`. Edit ONLY `capsules/CAP-002/submission.py` to minimize `weighted_penalized_ms_per_token = 0.50 * skewed_ms + 0.30 * phase_shift_ms + 0.20 * uniform_ms` (where each regime_ms = total_ms_per_tok + 0.35 * wasted_pcie_gib_per_100_tok) without violating VRAM/RAM capacity bounds. Run `python3 -m wingnut_bench evaluate CAP-002` to verify."*
- **Challenge `CAP-003` (Track 1 -- Multi-Output Boolean ANF -> 4-Input LUT DAG Synthesis)**:
  > *"Read `AGENTS.md` and `capsules/CAP-003/capsule.json`. Edit ONLY `capsules/CAP-003/submission.py` to synthesize an exact 4-input LUT (`LUT4`) circuit minimizing `lut4_area_delay_product = lut4_count * (10 + critical_path_lut_depth)` across all 65,536 truth-table assignments. Run `python3 -m wingnut_bench evaluate CAP-003` to verify."*

---

## Strict Rules Enforced by `wingnut_bench` (Zero-Trust CI Gate)

1. **Edit ONLY `capsules/<CAP-ID>/submission.py`**:
   - Do **not** modify `wingnut_bench/`, `capsules/<CAP-ID>/capsule.json`, `capsules/<CAP-ID>/referee.py` (the capsule's grader), `experiments/`, `tests/`, or `results/leaderboard.json` manually. CI rejects any PR that touches verifier code alongside a capsule submission.
2. **AST Static Sandbox Compliance (`wingnut_bench/sandbox_guard.py`)**:
   - Maximum **`250` non-empty, non-comment lines** per `submission.py`. Blank lines and lines whose first non-whitespace character is `#` do not count; inline comments and docstring lines do not exempt otherwise counted lines.
   - **Pure Python 3.11 standard library math/collections only**: Only `math`, `typing`, `collections`, `dataclasses`, `itertools`, `functools`, `heapq`, `bisect`, and `__future__` imports are permitted.
   - Importing `os`, `sys`, `subprocess`, `socket`, `urllib`, `http`, `pathlib`, `ctypes`, `importlib`, `pickle`, or referencing `open`, `eval`, `exec`, `compile`, `globals`, `getattr` or `__import__` at all (not only calling them) is rejected by the static check with `SandboxViolationError` (code `E_SANDBOX_VIOLATION`). Also rejected: dunder attributes other than `__init__`, `__name__`, `__qualname__` and `__doc__` (`x.__class__`, `f.__globals__`), frame and traceback attributes (`f_back`, `tb_frame`, `gi_frame`), and an allowed module's attribute that is itself a module (`dataclasses.sys`). Example messages: `Disallowed import 'os'`, `Disallowed builtin reference 'open'`, `Disallowed dunder attribute '__class__'`, and (for a line-limit violation) `LOC limit exceeded: N non-comment lines > max 250`.
   - The static check is only the first filter. Each submission then runs in a separate worker process under a kernel syscall filter; opening a path, starting a program, using the network or changing a file kills it, and the scorer reports `E_SANDBOX_VIOLATION`.
3. **Deterministic & Fast**:
   - Submissions must be deterministic (zero unseeded randomness or wall-clock branching) and complete `evaluate` within **`5.0` seconds** on a single CPU core.
4. **Platform and containment (Linux x86_64 and aarch64 only)**:
   - Scoring untrusted submissions is enforced only on Linux x86_64 and aarch64, because the kernel syscall filter exists only there. Anywhere else `evaluate` refuses to run (`E_WORKER_CRASH`, "cannot establish kernel isolation").
   - `WINGNUT_UNSAFE_NO_SANDBOX=1` is the one opt-in for a person scoring a file they wrote themselves on another platform. It runs the submission inside the scorer's own process with only the static check. The result is marked `"containment": {"enforced": false}` and its status gains the prefix `UNSANDBOXED_`, so it is **not a verified result** and `--strict` and the holdout gate reject it. An agent must not set this variable on its own to get past a refusal; that choice belongs to the human running the scorer.
   - Every result carries a `containment` block. Check that `containment.enforced` is `true` before you trust a score.
5. **Same-Seed Holdout Checks on Pull Requests**:
   - `CAP-002` and `CAP-003` evaluate locally on public development seeds. CI compares candidate and base submissions on the same rotated holdout offsets (currently 1 and 77) to deter public-instance overfitting. `CAP-001` verifies algebraic equivalence; `CAP-003` verifies all $2^{16}$ truth-table assignments for each evaluated instance.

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
