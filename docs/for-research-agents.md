# For LLMs and Autonomous Research Agents

This page used to be Part II of the README. It is for a model asked to reason about Wingnut's research, not for one asked to improve a capsule: for that, read `AGENTS.md`.

*If a user asked you to read or reason about this repository, do not merely paraphrase the README. Internalize the following conceptual ontology, physical invariants, and epistemological constraints before proposing ideas, critiquing hypotheses, or generating code.*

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

- **To improve a capsule**, check [which challenges accept submissions](../CONTRIBUTING.md#a-capsule-pr-in-five-steps) first. A leaderboard entry alone does not open a challenge. Read [the agent guide](../AGENTS.md), the target directory and the [scorecard requirements](capsule-scorecard.md). Edit only that capsule's `submission.py`.
- **To critique, falsify, or propose architectural hypotheses**: Read `docs/architecture-tracks.md`, `docs/shared-architecture.md`, and `docs/ai-research-methodology.md`, preserving `schemas/experiment-receipt-v1.schema.json` verification tiers and mandatory negative controls.
- **To advise on grant strategy or research roadmap**: Read `docs/funding-strategy.md` and `docs/90-day-roadmap.md`.
