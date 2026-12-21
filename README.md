# Wingnut

## Mission

Wingnut is an open computational research project with the goal of making compute cheaper and more accessible to the average person. It brings together mathematical theory, algorithms, software systems, and open-source hardware development.

The idea is to make it easier for people to combine AI-assisted research, existing work, and community contributions to explore new computing architectures and the mathematics that could make them possible.

---

## Part I: Basic Overview

### What Wingnut Is Doing

Wingnut (`Desalzes/wingnut`) investigates where specialized hardware pipelines, custom multi-precision arithmetic, and smarter memory-tier schedulers genuinely outperform commodity CPUs and GPUs -- and ruthlessly documents where they fail.

Instead of asking contributors to write speculative design docs, Wingnut packages concrete hardware and systems bottlenecks across three tracks (**Reconfigurable LUT/DSP Fabrics**, **Memory-Efficient Local AI Inference**, and **256-Bit Mathematical Accelerators**) into **zero-trust Challenge Capsules (`capsules/CAP-001`..`CAP-003`)**. If you have unused monthly Claude Code, Codex, Gemini, or Cursor tokens -- or spare CPU/FPGA cycles -- you can point your agent at a capsule in 60 seconds, let it search for a superior circuit or scheduling policy, and open a pull request. Automated formal equivalence and holdout verifiers score every PR in under one second with zero manual code-review bottleneck.

### Mathematical Theory & Discovery

The [mathematical research program](research/math/README.md) is a first-class contribution path alongside the three scored architecture tracks. It favors mathematics relevant to computation, including circuit complexity, algebraic algorithms, information and communication bounds, numerical methods, and mathematical foundations of AI. Independent pure mathematics, proof review, and counterexamples are also welcome without requiring a hardware application.

Contributors can start from the [open problem backlog](research/math/BACKLOG.md) or propose a new question using the [problem template](research/math/PROBLEM_TEMPLATE.md). A conjecture, a counterexample, a reviewed proof, and a formally checked theorem are distinct outcomes; neither a plausible proof sketch nor a new theorem automatically earns a capsule score.

### Leaderboard & Future Rewards (`LEADERBOARD.md`)

Every merged PR that beats a capsule's current champion by `>= 2.0%` is logged in `results/leaderboard.json` and credited on [`LEADERBOARD.md`](LEADERBOARD.md) alongside your GitHub handle and verified score.

Right now Wingnut is an open research and benchmark project--there are no bounties, points, or funding pledges attached. If the project gets enough real traffic and active contributors, I plan to add a concrete reward system later.

### Quickstart (Python 3.11+ Standard Library Only -- Zero Install)

```bash
# 1. Score all active Challenge Capsules (runs in < 1 second)
python3 -m wingnut_bench evaluate --all

# 2. Run Phase 0 research baselines (EXP-001..EXP-003) & verify SHA-256 receipts
python3 -m unittest discover -s tests -v
python3 experiments/run_all_baselines.py
python3 -m wingnut_registry verify --root .
```

To point an AI coding agent at an active challenge immediately, open your agent in the repo root and tell it: *"Read `AGENTS.md` and optimize `CAP-001` (or `CAP-002` / `CAP-003`)."*

### Current Baselines & Repository Map

- **Active Challenge Capsules** (`LEADERBOARD.md`, `AGENTS.md`):
  - `CAP-001` (*Track 3*): 16-limb (256-bit) bilinear polynomial multiplier schedule bounded to physical signed 18-bit Lattice ECP5 `MULT18X18D` inputs (current champion: `11373.0` cost, `92` DSP18 muls).
  - `CAP-002` (*Track 2*): Dual-queue `NVMe (io_uring) -> DDR5 -> VRAM` MoE prefetch and adaptive eviction controller across skewed, phase-shift, and uniform routing (`10.2320` weighted penalized ms/tok).
  - `CAP-003` (*Track 1*): 16-variable multi-output degree-4 Boolean ANF -> 4-input `LUT4` DAG synthesis formally verified across all `65,536` truth-table rows (`559.0` area-delay score).
- **Phase 0 Research Findings** (`EXECUTIVE_SUMMARY.md`, `docs/first-experiments.md`):
  - `EXP-001`: Falsified `8:1` crossbar LUT4 CGRA overlays (`0.76x` SWAR efficiency) while confirming compile-time bitstream specialization (`6.08x` SWAR on streaming batches).
  - `EXP-002`: Falsified single-queue MTP prefetching against a `>= 30%` stall-reduction bar (`19.51%` achieved due to cold-NVMe floor and mispredicted PCIe pollution), motivating `CAP-002`.
  - `EXP-003`: Proved projective Jacobian walks fail pseudorandom Z-invariance and showed a `B=256` FPGA BRAM ring + Bernstein-Yang `divsteps` cuts `secp256k1` field multiplies per step by `5.18x` vs. GPU `B=8`.
- **Mathematical Theory** ([research/math/](research/math/README.md)): open questions, proof attempts, counterexamples, formal verification, and bridges into architecture experiments.
- **Deep Documentation**: `CONTRIBUTING.md`, `REPRODUCIBILITY.md`, and eight technical specifications under `docs/` (`foundational-research.md`, `architecture-tracks.md`, `shared-architecture.md`, `ai-research-methodology.md`, `experimental-platform.md`, `funding-strategy.md`, `90-day-roadmap.md`, `first-experiments.md`).
- **Ecosystem Lineage**: Linked to `https://github.com/Desalzes/Calc_Theory/issues/8`, `https://github.com/Desalzes/config-control-center/issues/13`, and `https://github.com/Desalzes/semaev-s3-zero-count`.
- **Licensing**: `Apache-2.0` (software/simulators), `Solderpad Hardware License v2.1` (RTL/gateware), `CC-BY-4.0` (documentation).

---

## Part II: For LLMs and Autonomous Research Agents

*If a user asked you to read or reason about this repository, do not merely paraphrase Part I. Internalize the following conceptual ontology, physical invariants, and epistemological constraints before proposing ideas, critiquing hypotheses, or generating code.*

### 1. Foundational Ontology: Computation as Constrained Physical Geometry

Conventional software engineering treats operations as uniform-cost instructions over an abstract flat memory. Computer architecture research begins where that abstraction breaks down:

- **Energy and Latency Are Dominated by State Movement, Not Gate Transitions**: Across modern CMOS hierarchies, moving a word across off-chip interconnects or deep storage tiers costs two to three orders of magnitude more energy and time than performing a local arithmetic transition. Architectural leverage therefore comes primarily from **changing where live state resides**, **compressing representations until operands stay inside local SRAM/LUT fabrics**, or **restructuring dependency graphs so long-latency channels overlap deterministic execution without head-of-line contention**.
- **The Flexibility--Routing Entropy Trade-Off**: Every runtime choice exposed in hardware (programmable crossbars, dynamic operand width multiplexing, tag-matching arbiters) injects capacitive switching overhead, wire delay, and area bloat. On fine-grained reconfigurable substrates (FPGAs), soft runtime multiplexing compounds an already severe underlying routing penalty relative to fixed silicon. Consequently, **binding structure at compile or configuration time** almost always dominates runtime generality whenever workload epochs are long enough to amortize reconfiguration.
- **Algebraic Isomorphism Is Not Hardware Isomorphism**: Two algorithms that are equivalent over an abstract algebraic field or ring can occupy completely different regions of physical design space. Redundant non-canonical radices break global carry chains to align with native multiplier bit-widths; division-free shift-add transition systems eliminate wide multiplier trees altogether; and projective coordinate quotients collapse when an outer functional graph demands canonical equivalence-class partitioning at every step. Genuine hardware discovery often lives in **choosing the mathematical representation that conforms to the substrate's native primitives** (such as asymmetric dual-port block RAMs, carry-save slices, or bounded-precision DSP blocks) rather than accelerating the standard software representation directly.

### 2. The Three Intersecting Problem Manifolds

When reasoning across this project, treat the three tracks not as isolated silos, but as distinct regimes of the **state-locality vs. structural-specialization manifold**:

1. **Spatial Binding of Irregular Logic**: When operations involve non-standard bit-widths, Boolean algebraic polynomials, or streaming predicates, fixed word-width processors waste silicon width and instruction-fetch energy. The core conceptual question is identifying the exact boundary where specialized spatial DAGs or minimal switch-level control steering beat bit-sliced vector software (SWAR/SIMD) after accounting for synthesis time and interconnect cost.
2. **Predictive Staging Across Multi-Order-of-Magnitude Memory Cliffs**: Sparse conditional computation (such as high-capacity Mixture-of-Experts inference) exhibits low arithmetic intensity per active byte alongside heavy-tailed, non-stationary access distributions. Here, architecture becomes an **online stochastic control problem**: coupling imperfect lookahead signals to physically separate transport queues so speculative data staging hides latency cliffs without polluting shared buses during distribution shifts.
3. **Deep-Pipeline Throughput Under Data-Dependent Algebraic Recurrences**: Iterative number-theoretic and cryptographic recurrences combine wide operand bit-widths with strict sequential dependencies per trajectory. Where SIMT processors hit per-thread register walls, spatial hardware can decouple pipeline latency from functional throughput by multiplexing hundreds of independent trajectories through deeply banked on-chip memory rings paired with constant-time auxiliary engines.

### 3. Epistemological Contract for Visiting Models

- **Asymmetric Search vs. Formal Proof (`NP`-Style Discovery)**: Your highest-value role is **exploratory structural synthesis** -- searching non-obvious bilinear decompositions, algebraic factorizations, carry-bounded schedules, and adaptive control laws that humans rarely hand-derive, while relying strictly on deterministic formal equivalence checkers (symbolic polynomial identity, exhaustive bit-parallel truth tables, SAT/SMT equivalence, and hidden holdout distributions) as the sole arbiter of validity.
- **Symmetry of Falsification**: A rigorous refutation proving *why* an appealing architectural idea fails under realistic physical bounds (wire fan-in bloat, pipeline starvation bubbles, bus thrashing, or broken mathematical invariants) advances the knowledge base more than an uncalibrated positive benchmark. Never smooth over negative results or tune baselines to manufacture wins.
- **Strict Separation of Physical Abstraction Layers**: Never conflate algorithmic operation counts with cycle-accurate RTL behavior, zero-delay RTL simulation with post-route static timing closure, or FPGA resource trade-offs with custom ASIC power-performance-area scaling. Every claim belongs exclusively to the physical layer at which its constraints were enforced.

### 4. Routing by User Intent

- **To spend compute/tokens optimizing an active benchmark**: Read `AGENTS.md` and the target `capsules/CAP-xxx/` directory, operating strictly within the zero-trust AST sandbox (`submission.py` only).
- **To critique, falsify, or propose architectural hypotheses**: Read `docs/architecture-tracks.md`, `docs/shared-architecture.md`, and `docs/ai-research-methodology.md`, preserving `schemas/experiment-receipt-v1.schema.json` verification tiers and mandatory negative controls.
- **To investigate mathematics**: Read `research/math/README.md` and `research/math/BACKLOG.md`; register a scoped problem and distinguish conjectures, proofs, finite checks, and hardware evidence. Do not edit scored submissions in the same PR.
- **To advise on grant strategy or research roadmap**: Read `docs/funding-strategy.md` and `docs/90-day-roadmap.md`.
