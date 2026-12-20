# External Research Queue — Public Hardware & Agentic Optimization Repositories

**Intake:** 2026-12-20  
**Status:** OPEN — EXT-008 independent software reproductions complete; other intake entries pending. No external integration completed.  
**Scope:** All Wingnut tracks, shared verification infrastructure, contributor experience, funding and upstream collaboration.

## Objective

Systematically investigate related public repositories to find reusable work, competing approaches, stronger baselines, research gaps, collaboration opportunities, and meaningful upstream contributions. Do not assume that a project is worth integrating merely because its mission overlaps with ours. Preserve both positive and negative findings.

This is a research backlog, not a commitment to adopt dependencies, spend money, or change capsule verifiers. See `PROJECT_CONFIG.md`, `docs/90-day-roadmap.md`, `docs/ai-research-methodology.md`, and `REPRODUCIBILITY.md` for project gates. Follow the existing capsule submission boundaries for actual optimization submissions.

## Intake checklist

For **every** repository below:

- [ ] Identify current upstream URL, default branch, pinned commit, license(s), maintainers, activity, releases, papers, dependencies and supported hardware; distinguish public code from genuinely reusable open-source code.
- [ ] Read source, architecture documents, tests, benchmarks, issue tracker, open/merged PRs, and contribution guidelines. Map key files and entry points, not just README claims.
- [ ] Identify algorithms, data structures, mathematical representations, hardware primitives, scheduling methods, tooling and experiment techniques potentially useful to Wingnut; flag overlapping or already-solved work.
- [ ] Audit benchmark assumptions, hardware, precision, accuracy, resource budgets, comparison fairness, negative controls and reproducibility. Identify where claimed performance has not been independently established.
- [ ] Run a small reproducible baseline when feasible; capture exact versions, commands, environment, seeds, outputs and failed attempts. Estimate installation/compute costs before attempting expensive runs.
- [ ] Evaluate use as a dependency, reference implementation, independent baseline, optional adapter, inspiration only, or no adoption. Record incompatible licenses and attribution obligations; do not copy code without review.
- [ ] Assess upstream needs: useful tests, benchmark additions, bug fixes, documentation, portability, tooling, interoperability, genuine research collaboration, and opportunities for Wingnut contributors. Read existing issues before proposing new ones. Do not open unsolicited issues or PRs merely to promote Wingnut.
- [ ] Evaluate project structure, onboarding, CI, safe execution, agent instructions, leaderboards, community governance, recognition, funding, and what could improve Wingnut's own infrastructure.
- [ ] Record findings and a prioritized next action with evidence, expected benefit, cost, prerequisites, risks, and whether the idea is genuinely novel.
- [ ] Update this queue with outcome (investigating / reproduced / blocked / candidate / rejected / completed) and link to a durable research note or experiment receipt.

## A. Agentic optimization, benchmarks and collaboration

| ID | Repository / project | Investigation focus | Priority |
| --- | --- | --- | --- |
| EXT-001 | [Xilinx/FPL'26 Agentic FPGA Optimization](https://github.com/Xilinx/fpl26_optimization_contest) · [contest](https://xilinx.github.io/fpl26_optimization_contest/) · [benchmarks](https://xilinx.github.io/fpl26_optimization_contest/benchmarks.html) | Evaluation and equivalence requirements, fixed model/time budgets, MCP tooling, hidden test designs, scoring, contest incentives, public finalist code; compare a vendor-dependent flow to our open ECP5 targets. | P0 |
| EXT-002 | [RouteAgents](https://github.com/Geochatz3/routeagents-fpl26) | Agent control loop, candidate rollback, timing reports, RapidWright/Vivado adapters, cost controls, failure classification; determine which methods transfer to Yosys/nextpnr. | P0 |
| EXT-003 | [GPU MODE reference kernels](https://github.com/gpu-mode/reference-kernels) · [competitions](https://www.gpumode.com/competitions) | Challenge schemas, submission/testing workflow, real hardware scoring, anti-cheating, sponsorship, community and leaderboard design; inspect current license/reciprocity terms before reuse. | P0 |
| EXT-004 | [Verilog-Evolve](https://github.com/Hui-Ling-Zhen/verilog_evolve) | Executable feedback, candidate diversity, skill evolution, version promotion, downstream-friendly RTL, benchmark methodology and possible reusable agent skills. | P1 |
| EXT-005 | [UCLA AutoDSE](https://github.com/UCLA-VAST/AutoDSE) | Bottleneck-directed design-space exploration, non-LLM search comparator, HLS versus physical implementation, parameter-space representation. | P1 |
| EXT-006 | [KernelBench](https://github.com/ScalingIntelligence/KernelBench) | Correctness/performance harness, CUDA/DSL kernels, model evaluation and measured GPU baseline; assess a low-cost consumer-GPU-compatible subset. | P1 |
| EXT-007 | [TuRTLe](https://github.com/HPAI-BSC/TuRTLe) | RTL generation evaluation across syntax, functionality, synthesis, equivalence, power/performance/area; compare tool wrappers and metrics with our verification tiers. | P1 |

## B. CAP-002 — Memory-efficient AI inference

| ID | Repository | Investigation focus | Priority |
| --- | --- | --- | --- |
| EXT-008 | [MoE-Infinity](https://github.com/EfficientMoE/MoE-Infinity) | Host/SSD expert placement, cache eviction, activation forecasting, prefetch queues, trace capture, I/O overlap, multi-GPU versus single-device paths; strongest direct prior-art comparison for CAP-002. | P0 |
| EXT-009 | [KTransformers](https://github.com/kvcache-ai/ktransformers) | CPU/GPU expert placement, quantization, work scheduling, pipelined execution and hardware portability; identify compatible workloads for our RTX 5060 Ti 16 GB system. | P0 |
| EXT-010 | [Fiddler](https://github.com/efeslab/fiddler) | Expert computation on CPU rather than weight transfers to GPU, single-batch latency, small-batch crossover; evaluate as a competing strategy and characterize hardware limitations. | P1 |
| EXT-011 | [PyTimeloop](https://github.com/Accelergy-Project/timeloop-python) · [Timeloop/Accelergy exercises](https://github.com/Accelergy-Project/timeloop-accelergy-exercises) | Architecture/mapping search, data movement accounting and cost/energy models; decide whether useful for validating future micro-tile hypotheses rather than treating estimates as measured data. | P1 |

## C. CAP-003 / Track 1 — Logic synthesis, reconfigurable architectures

| ID | Repository | Investigation focus | Priority |
| --- | --- | --- | --- |
| EXT-012 | [Mockturtle](https://github.com/lsils/mockturtle) | LUT cut mapping, multi-output sharing, Boolean network representations, area/delay heuristics, and independent LUT4 baseline. | P0 |
| EXT-013 | [Berkeley ABC](https://github.com/berkeley-abc/abc) | Logic rewriting and synthesis/equivalence, comparison against our truth-table verifier, reproducible command scripts and mapped netlists. | P0 |
| EXT-014 | [Morpher](https://github.com/ecolab-nus/morpher) | CGRA architecture description, compilation, mapping, cycle-accurate simulation and FPGA emulation; compare with Track 1 and prior CGRA negative results. | P1 |

## D. CAP-001 / Track 3 and physical implementation

| ID | Repository | Investigation focus | Priority |
| --- | --- | --- | --- |
| EXT-015 | [FloPoCo](https://gitlab.com/flopoco/flopoco) · [project](https://www.flopoco.org/) | Parameterized arithmetic generators, custom precision, multiplier tiling, DSP-aware arithmetic and synthesis outputs; independently benchmark generic synthetic arithmetic and review modified-AGPL/code-generation licensing. | P0 |
| EXT-016 | [Project Trellis](https://github.com/YosysHQ/prjtrellis) | ECP5 device database, bitstream tooling, actual primitive constraints, DSP/BRAM/logic mapping and board compatibility. | P0 |
| EXT-017 | [Yosys](https://github.com/YosysHQ/yosys) | ECP5 synthesis, emitted netlists, resource utilization, formal checks, deterministic build artifacts and integration into separate physical-verification stages. | P0 |
| EXT-018 | [nextpnr](https://github.com/YosysHQ/nextpnr) | Placement/routing, multi-seed timing, routing congestion, physical cost verification and reproducible machine-readable reports. | P0 |
| EXT-019 | [OpenROAD](https://github.com/The-OpenROAD-Project/OpenROAD) | ASIC RTL-to-layout evaluation, physical area/timing/power estimates, technology-specific constraints; assess a later independent ASIC evidence tier. | P1 |
| EXT-020 | [Tiny Tapeout](https://github.com/TinyTapeout) | Submission templates, shuttle requirements, published projects, practical fabrication/verification constraints, community contribution and eventual trophy-tile feasibility. | P1 |

## E. Broader accelerator architecture

| ID | Repository | Investigation focus | Priority |
| --- | --- | --- | --- |
| EXT-021 | [Vortex GPGPU](https://github.com/vortexgpgpu/vortex) | Full-stack RISC-V GPU, simulator vs RTL boundaries, memory organization, software stack, experimental extension points; identify affordable entry points. | P1 |
| EXT-022 | [Tiny-GPU](https://github.com/adam-maj/tiny-gpu) | Minimal Verilog GPU, educational test harness, kernel execution traces, onboarding quality, possible small research prototypes. | P2 |
| EXT-023 | [Gemmini](https://github.com/ucb-bar/gemmini) | Systolic array, banked scratchpad, DMA, dataflow choices and Chisel/Chipyard evaluation; compare alternative designs under equivalent budgets. | P1 |
| EXT-024 | [TinyGPU v2](https://github.com/pongsagon/tt_um_pongsagon_tinygpu_v2) | Example of a small graphics core going from FPGA prototype to reported fabricated ASIC; examine documentation, testability and physical constraints, not graphics acceleration claims for AI. | P2 |

## Progress

- **EXT-008 — INVESTIGATING:** [Pinned MoE-Infinity review and CPU-only comparison](moe-infinity-2026-12-20.md) completed. Exact upstream demand baselines validated; tested two-tier adapter underperforms current champion. Matched eviction-only ablation also rejected all variants; exact CostFit/CostFit3 replay found small hit gains with unmodeled switching residency changes. Next: migration-accounted switching, switch-mass semantic audit, realistic routing.

- **EXT-008 — REGRESSION CANDIDATE:** [Cache wrapper residency and keys audit](cache-wrapper-residency-fix/README.md): six broken keys interfaces, four variants reporting incorrect active residency; narrow patch eliminated all mismatches on a matched 64k trace with 8/8 unchanged decision digests. Independent of the CostFit decay fix. Review mutator contracts and full upstream tests before contribution.

- **EXT-008 — MIGRATION REPLAY COMPLETE:** [Migration-accounted replay](cache-migration-audit/README.md) evaluated six policies on 12 synthetic workloads. CostFit's 54 fewer Wingnut misses became 35 extra loads; FOLLOW had zero migration and saved only 48 loads, and fixed LCNU won all three independent longer traces. RotHead credited one nonresident hit; nested CostFit3 switches exceeded its outer count by four. Keep as independent demand-only baselines; reject shadow-hit-only comparison as physical performance. Next: causal migration-aware/lazy adaptation or EXT-009 KTransformers.

## Suggested investigation order

1. EXT-001/002/003: agentic hardware optimization and sustainable challenge/community architecture.
2. EXT-008/009/010: CAP-002 prior art, trace-driven independent baselines and competing CPU/GPU approaches.
3. EXT-012/013: compare CAP-003 with independent established logic synthesis tools.
4. EXT-015/016/017/018: arithmetic and physical implementation toolchain; calibrate proxy scores against actual area/timing.
5. Remaining entries: deeper architectural comparisons, fabrication feasibility, research methodology and upstream contributions.

P0 = immediate investigation; P1 = follow-on; P2 = exploration. Priorities are provisional and may be reordered by evidence or ongoing work.

## Cross-project deliverables and guardrails

- Create individual notes under `research/` for substantial investigations. Include a source/version table, architecture map, opportunities, prior-art assessment, reproducibility results, potential upstream contributions, and decision.
- Maintain a cross-project comparison matrix covering supported hardware, licensing, maturity, evidence level, reusable components, cost, and collaboration potential.
- For any proposed adoption, identify the smallest useful test/adapter and its acceptance and rejection criteria. Prefer independent baselines over rewriting working tooling.
- Keep scoring proxies separate from measured throughput, power or post-route timing. Use Wingnut's experiment receipt schema with an explicit evidence tier and negative controls.
- Never weaken or bypass existing verifier restrictions. Test external/untrusted code in an isolated environment; do not expose credentials or private data. Preserve project isolation and memory/GPU-lock requirements from `PROJECT_CONFIG.md`.
- No external repository changes, expensive runs, or purchases are implied by this queue. Propose specific, technically valuable upstream contributions after review.
- If local Cairn/`bd` tracking is active, record actionable follow-ups there without duplicating or conflicting with existing tasks.

## Completion criteria

This queue is complete only when every entry has a documented disposition, all significant reusable or contributable items have either a concrete follow-up or a reason for rejection, overlaps and gaps are consolidated into a roadmap recommendation, and any experimental performance claims have evidence receipts. Add newly discovered relevant upstream projects to the queue with stable IDs and source links.

