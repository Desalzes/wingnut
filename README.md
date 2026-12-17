# Wingnut

## Mission

Wingnut is an attempt at open-source hardware development with the goal of making compute cheaper and more accessible to the average person.

The idea is to make it easier for people to combine AI-assisted research, existing work, and community contributions to explore new computing architecture.

---

## Part I: For Human Readers

### What Wingnut Is Doing

Wingnut (`Desalzes/wingnut`) investigates where specialized hardware pipelines, custom multi-precision arithmetic, and smarter memory-tier schedulers genuinely outperform commodity CPUs and GPUs -- and ruthlessly documents where they fail.

Instead of asking contributors to write speculative design docs, Wingnut packages concrete hardware and systems bottlenecks across three tracks (**Reconfigurable LUT/DSP Fabrics**, **Memory-Efficient Local AI Inference**, and **256-Bit Mathematical Accelerators**) into **zero-trust Challenge Capsules (`capsules/CAP-001`..`CAP-003`)**. If you have unused monthly Claude Code, Codex, Gemini, or Cursor tokens -- or spare CPU/FPGA cycles -- you can point your agent at a capsule in 60 seconds, let it search for a superior circuit or scheduling policy, and open a pull request. Automated formal equivalence and holdout verifiers score every PR in under one second with zero manual code-review bottleneck.

### Tangible Contributor Incentives (`CHARTER.md` & `LEADERBOARD.md`)

Every merged PR that improves a capsule champion by `>= 2.0%` (or falsifies an open hypothesis with a verified counterexample) earns non-transferable **Verified Impact Points (VIPs)** recorded in `results/impact_ledger.json`. VIPs are **open-source attribution records, not equity, shares, or tokens**, backed by three public Charter pledges when external funding lands:

1. **Real Fabricated Silicon Trophy Pool**: The first tier of unrestricted sponsorships funds **Tiny Tapeout 130 nm CMOS ASIC shuttle tiles** (`SKY130` / `IHP SG13G2` / `GF180MCU`) and **Lattice ECP5 FPGA testbeds** implementing top-ranked capsule circuits, crediting the winning contributor's handle in the silicon documentation.
2. **Automatic Academic Co-Authorship (`CITATION.cff`)**: Contributors earning `>= 25` VIPs (or advancing any capsule metric by `>= 5.0%`) earn co-author credit on Wingnut's Zenodo DOI releases, arXiv benchmark papers, and open-silicon workshop submissions (*WOSET*, *Latch-Up*).
3. **25% Retroactive Contributor Bounty Pool**: `CHARTER.md` earmarks **25% of unrestricted sponsorships, RetroPGF waves, or commercial IP licensing net receipts** for discretionary independent-contractor milestone bonuses paid to active Impact Ledger contributors (subject to standard KYC and `W-9`/`W-8BEN` tax compliance).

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

### The three stages, and the gate on each

Wingnut is one monorepo with three stages. A result only moves to the next stage
when the gate on its own stage passes.

| Stage | What it is | Gate | Needs |
| :--- | :--- | :--- | :--- |
| **1. Discovery capsules** | `capsules/` + `wingnut_bench/`: agents search for better schedules, scored out-of-process on rotated holdout seeds | `make check-stage1` | nothing but `python3` |
| **2. Formal hardware kernel** | `wingnut_formal/` + `formal_capsules/`: Lean 4.37 proofs and Amaranth designs closed by unbounded Z3 k-induction, each with a 1-bit mutant that must be rejected | `make check-stage2` | Amaranth, Z3, pinned `oss-cad-suite` |
| **3. Physical lowering** | `rtl/`: Stage 1 winners lowered to synthesizable Amaranth and placed on an `LFE5U-85F` for real cell counts and timing | `make check-stage3` | pinned `oss-cad-suite` |

```bash
./scripts/install_formal_eda.sh install   # one pinned toolchain, SHA-256 verified
make check-all                            # all three gates in order
```

The bridge between Stage 1 and Stage 3 is `rtl/track3/cap001_bridge.py`: the RTL
loads `capsules/CAP-001/submission.py` itself, proves the bilinear identity and
the signed 18-bit DSP bounds, and only then emits gates. There is no
hand-transcribed second copy of the winning schedule to fall out of step.
`docs/hdl-refinery-walkthrough.md` reproduces the whole path in three commands.

### Current Baselines & Repository Map

- **Active Challenge Capsules** (`LEADERBOARD.md`, `AGENTS.md`):
  - `CAP-001` (*Track 3*): 16-limb (256-bit) bilinear polynomial multiplier schedule bounded to physical signed 18-bit Lattice ECP5 `MULT18X18D` inputs (current champion: `11373.0` cost, `92` `MUL18`, down from the `23247.0` / `192` `MUL18` opening baseline).
  - `CAP-002` (*Track 2*): Dual-queue `NVMe (io_uring) -> DDR5 -> VRAM` MoE prefetch and adaptive eviction controller across skewed, phase-shift, and uniform routing (current champion: `10.2320` weighted penalized ms/tok, from a `14.3838` opening baseline).
  - `CAP-003` (*Track 1*): 16-variable multi-output degree-4 Boolean ANF -> 4-input `LUT4` DAG synthesis formally verified across all `65,536` truth-table rows (current champion: `559.0` area-delay score, `43` `LUT4`, from a `1482.0` opening baseline).

> **`CAP-001` cost model, honestly stated** (issue
> [#17](https://github.com/Desalzes/wingnut/issues/17)): the v1 formula is
> `120 * dsp18_muls + 1 * add_sub_ops`, which prices a wide `ADD_P` product
> accumulation the same as a narrow `ADD_A`/`ADD_B` limb add. Real ECP5
> silicon prices them `21` vs. `10` `CCU2C`, a `2.10x` ratio
> (`docs/cost-model-validation.md`). The single weight is deliberate: at the
> current champion, `120 * 92 = 11040` of the `11373` score is DSP, so the
> adder terms are `2.9%` of the objective and repricing every wide add at
> `2.1x` moves the score by about `2%`. `CAP-001` is a DSP-scarcity benchmark
> and the weight says so; the measured `10` vs. `21` `CCU2C` ratio is what
> Stage 2 and Stage 3 capsules use for adder-dominated cost.

- **Phase 0 Research Findings** (`EXECUTIVE_SUMMARY.md`, `docs/first-experiments.md`):
  - `EXP-001`: Falsified `8:1` crossbar LUT4 CGRA overlays (`0.76x` SWAR efficiency) while confirming compile-time bitstream specialization (`6.08x` SWAR on streaming batches).
  - `EXP-002`: Falsified single-queue MTP prefetching against a `>= 30%` stall-reduction bar (`19.51%` achieved due to cold-NVMe floor and mispredicted PCIe pollution), motivating `CAP-002`.
  - `EXP-003`: Proved projective Jacobian walks fail pseudorandom Z-invariance and showed a `B=256` FPGA BRAM ring + Bernstein-Yang `divsteps` cuts `secp256k1` field multiplies per step by `5.18x` vs. GPU `B=8`.
- **Deep Documentation**: `CHARTER.md`, `CONTRIBUTING.md`, `REPRODUCIBILITY.md`, and eight technical specifications under `docs/` (`foundational-research.md`, `architecture-tracks.md`, `shared-architecture.md`, `ai-research-methodology.md`, `experimental-platform.md`, `funding-strategy.md`, `90-day-roadmap.md`, `first-experiments.md`).
- **Ecosystem Lineage**: Public finite-field and Boolean ANF kernels from `https://github.com/Desalzes/semaev-s3-zero-count`. Algorithmic references from private upstream work are cited by role only; no code or data crosses from it into this repository.
- **Licensing**: `Apache-2.0` (software, simulators, capsules), `Solderpad Hardware License v2.1` (RTL and gateware), `CC-BY-4.0` (documentation). Per-directory map and license texts: `LICENSES/README.md`.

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
- **To advise on project governance, attribution, or grant strategy**: Read `CHARTER.md` and `docs/funding-strategy.md`.
