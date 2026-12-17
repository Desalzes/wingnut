# AI-Assisted Architecture Discovery: Capabilities, Limits, and Clean-Room Workflow

This document addresses Foundational Question **C** (Can AI meaningfully contribute to architecture discovery?) as of December 2026, distinguishing proven AI capabilities in hardware engineering from benchmark hype and defining Wingnut's anti-hallucination multi-agent verification protocol.

---

## 1. Empirical Assessment of AI in Hardware Design (December 2026)

| Task Domain | Current AI Capability Level | Verified Evidence & Literature | Where AI Fails Without Deterministic Tooling |
| :--- | :--- | :--- | :--- |
| **Literature Synthesis & Prior-Art Audits** | **High** (with live search & code reading) | Rapid cross-referencing across arXiv, IEEE/ACM, and open RTL (`OpenTitan`, `Gemmini`, `FINN`, `Hardcaml ZPrize`) | Hallucinates citations, conflates ASIC vs. HBM-FPGA baselines, or misses custom non-commercial licenses (`CGRA-ME`) unless verified against source headers |
| **Architectural Hypothesis Generation & Bottleneck Pruning** | **Moderate-to-High** (as qualitative front-end pruner) | 2026 stall-analysis frameworks (`Lumina`, `DELTA`/`StallLens`) isolate bottleneck knobs before quantitative search | Proposes "universal" hybrids that violate FPGA routing/LUT budgets or breaks mathematical invariants (e.g., naive projective Jacobian walks refuted in `EXP-003`) |
| **Single-Module RTL & Python HDL Generation** | **Moderate** (`~57%`--`61%` `pass@1` on `VerilogEval v2` with frontier models; `+24.2%` repair gain with simulator feedback) | `VeriGen` (*ACM TODAES 2024*), `RTLCoder` (*IEEE TCAD 2024*, 7B open model), `AutoChip` (Icarus Verilog feedback loop), `VerilogEval` (*ICCAD 2023*), `RTLLM 2.0`, `VeriBench` (*ISCAS 2025*) | Pretraining contamination on 156 instructional HDLBits exercises (*VeriContaminated*); sharp degradation on multi-file hierarchies (`RTL-Repo`, `MHRC-Bench` 2026), asynchronous CDC, pipeline squash/bypass hazards, and post-PnR setup/hold timing closure |
| **EDA Flow Scripting, Testbench & Formal Harness Authoring** | **High** (highest near-term engineering ROI) | NVIDIA `ChipNeMo` (`49%` vs. `0%` `Pass@5` on proprietary Python EDA APIs via DAPT+RAG); `ChatEDA` (*IEEE TCAD 2024*) & `EDAid` (*NAACL 2025*) automating `OpenROAD` Tcl/Python flows | Complex multi-API scripts still fail silently if return codes, STA slack violations, or DRC counts are not parsed deterministically |
| **Quantitative Design-Space Exploration (DSE) & Physical Macro Placement** | **Subordinate to BO, EA, and Analytical Solvers on cold-start designs** | `ArchGym` (*ISCA 2023*); `BOOM-Explorer` (*ICCAD 2021*); `AlphaChip` (*Nature 2021*, *Nature Addendum Sept 2024*, DeepMind Nov 2024 `arXiv:2411.10053`) vs. Cheng et al. (*ISPD 2023*) & Markov (*CACM Nov 2024*) | Token-predicting LLMs have **zero** calibrated uncertainty, gradient sensitivity, or Pareto optimality; RL placement (`AlphaChip`) pays off when amortizing pretraining across generations of proprietary TPU/Axion blocks, whereas analytical GPU placers (`DREAMPlace`/`RePlAce`) + Bayesian Optimization (`AutoDMP`, `BOOM-Explorer`) dominate cold-start open research |
| **Hardware Verification & Equivalence Checking** | **High for `cocotb` / SVA assertion drafting; Zero as standalone oracle** | `AutoChip` + `SymbiYosys` assertion synthesis | An LLM **cannot** certify functional correctness or constant-time safety by reading RTL text; state-space explosion (`2^N` states) requires formal SAT/SMT engines (`SymbiYosys`) and bit-exact differential fuzzing |

---

## 2. Multi-Agent LLM Research vs. Established Mathematical Optimization

Wingnut does **not** use LLM debate to guess numeric Pareto optima (such as choosing Montgomery batch size `B`, pipeline depth `D`, cache pin fraction `p`, or limb radix `w`).

- **Why Mathematical DSE Wins Quantitative Search**: `ArchGym` (Krishnan et al., *ISCA 2023*) proved across RL, Bayesian Optimization (BO), Genetic Algorithms (GA), and Ant Colony Optimization (ACO) that no single ML optimizer dominates across workloads, hyperparameter tuning rivals the search budget itself, and pooling trajectories into a learned surrogate (`0.61%` RMSE, `2,000x` speedup) or running microarchitecture-aware Gaussian Processes (`BOOM-Explorer` DKL-GP) outperforms unguided search under tight evaluation budgets.
- **Division of Labor in Wingnut**:
  1. **LLM Agents handle structural synthesis**: Reading papers, formulating discrete architectural mechanisms, authoring `Amaranth HDL` parameterized generators, writing `cocotb` differential testbenches and `SymbiYosys` formal properties, and diagnosing post-PnR critical-path netlist bottlenecks.
  2. **Deterministic Solvers handle parameter search**: Grid sweeps (when `< 500` fast analytical points, as in `EXP-003`), multi-objective **Bayesian Optimization** (when each `Yosys` + `nextpnr-ecp5` 5-seed evaluation costs `2`--`15` minutes), and **MaxSAT/SMT (`Z3`)** for static schedule / modulo-II assignment.

---

## 3. Independent Generate -- Critique -- Verify Multi-Agent Workflow

Adapted from the private orchestration project (`private-orchestration-repo`) and its exposure-tier isolation (`CLEAN_ROOM` vs. `AUDIT_SCOPED` + Stage-0 deterministic `Verifier`), Wingnut enforces a **four-stage separation of powers** across independent models (e.g., pairing distinct model families or isolated clean-room sessions so the generator never grades its own work):

```text
  [Stage 1: Prior-Art & Hypothesis Architect (Model A)]
     - Searches IEEE/ACM, arXiv, and open RTL repos
     - Pre-registers Hypothesis Hx.y with matched baseline + numeric falsification bar
                            |
                            v
  [Stage 2: Adversary & Invariant Critic (Model B -- Independent Family/Context)]
     - Attempts to refute Hx.y analytically BEFORE implementation:
       * Checks FPGA routing/LUT/BRAM cliffs & off-chip bandwidth rooflines
       * Designs mandatory Negative Controls (fault injection, equivalence canary,
         adversarial uniform workload) that MUST fail if the testbench is hollow
                            |
                            v
  [Stage 3: Clean-Room Implementer (Model C -- Workspace Isolated via colocated jj)]
     - Implements baseline + candidate simulator or Amaranth RTL + cocotb tests
     - Has NO permission to weaken Stage 1 falsification thresholds or delete
       Stage 2 negative controls
                            |
                            v
  [Stage 4: Stage-0 Deterministic Tool Gate (Deterministic Verifier -- Zero LLM Judgment)]
     - Executes `unittest`, `Verilator`, `SymbiYosys`, and 5-seed `Yosys`+`nextpnr`
     - Emits SHA-256-bound `wingnut-experiment-receipt/1` JSON + SQLite WAL entry
     - Automatically labels outcome: SUPPORTED_IN_TIER | PARTIALLY_SUPPORTED | FALSIFIED
```

---

## 4. Concrete Safeguards Against the Three Classic AI Hardware Failures

### Safeguard 1: Preventing Hallucinated Novelty
- **Mandatory Prior-Art Diff Table**: Every hypothesis entry must name its closest published ancestor (e.g., `H3.1` cites Montgomery 1987, Koc et al. 1996, Bernstein-Yang 2019, and `_cuda_sota.cu`) and isolate the exact delta being tested (e.g., *moving `SOTA+` dual-candidate batch state from register-capped GPU warps `B=8` into an FPGA EBR ring `B=256` backed by a multiplier-free `divsteps` root unit*). If the delta reduces to standard textbook design, it is classified as an **engineering baseline**, not a research discovery.

### Safeguard 2: Preventing Misleading or Contaminated Benchmarks
- **Held-Out Calibration vs. Evaluation Seeds**: As enforced in `EXP-002`, any profiling, frequency pinning, or surrogate DSE tuning uses `token_stream_seed_calib` while metrics are scored exclusively on an unseen `token_stream_seed_eval`.
- **Adversarial Stress Regimes**: Every data-dependent optimization (caching, sparsity, compression, speculative prefetch) must be benchmarked on a worst-case uniform/high-entropy trace (`Zipf(0.0)` in `EXP-002`) alongside its target distribution.
- **Matched Arithmetic & Competitive Software Baselines**: Never compare a specialized FPGA datapath against naive unpacked Python or unoptimized `-O0` C. Compare subword FPGA overlays against **SWAR-packed** lanes (`EXP-001`), MoE schedulers against **demand-paged two-level LRU** (`EXP-002`), and cryptographic FPGA pipelines against **measured CUDA PTX (`_cuda_sota.cu`)** (`EXP-003`).

### Safeguard 3: Preventing Invalid or Unsynthesizable Hardware Designs
- **No Unclocked Combinational Mega-Trees**: All RTL in Wingnut is authored in synchronous `Amaranth HDL` (or lint-clean SystemVerilog passing `verilator --lint-only -Wall`) and synthesized through `Yosys` + `nextpnr-ecp5` early. Any design that simulates in Verilator (`CYCLE_ACCURATE_RTL_SIM`) but fails `nextpnr` resource fitting or drops `Fmax` below `50 MHz` due to deep unpipelined carry chains is automatically rejected at the `SYNTHESIS_PNR_ESTIMATE` gate.
- **Bit-Exact Golden Differential Testing + Fault Injection**: Every hardware pipeline must match a pure-Python arbitrary-precision mathematical oracle bit-for-bit across edge cases (`0`, `1`, `p - 1`, `2^{64} - 1`, carry-boundary wraps) AND fail deterministically when theshared shell's 1-bit fault canary is asserted.
