# EXT-008 — MoE-Infinity source review and Wingnut CAP-002 opportunities

Date: 2026-12-20 | Status: INVESTIGATING / static review complete, execution pending | Priority: P0

## Source pin and scope

- Upstream: https://github.com/EfficientMoE/MoE-Infinity
- Inspected commit: [a306c25df26f0669d3d3636cf1e417e48bf057c1](https://github.com/EfficientMoE/MoE-Infinity/commit/a306c25df26f0669d3d3636cf1e417e48bf057c1) (2026-11-20).
- Top-level LICENSE is Apache-2.0; inspect file-level licenses and dependencies before reuse.
- Read pinned simulator docs, policies, timing model, research results and runtime Python entry points. Also inspected repository structure, contribution guidance and current open issues. No upstream writes, installation, CUDA runs, trace downloads or independent performance reproduction.
- Wingnut main CAP-002 capsule metadata at intake: champion **10.232 weighted penalized ms/token**; inspect current main before experiments as this can change. Its public synthetic score is not directly comparable to upstream's one-link trace replay results.

## Key finding: two overlapping research programs

MoE-Infinity is not merely an inference runtime. Its `benchmarks/cache_simulator/` is an offline expert-cache research lab with autonomous coding-agent runbooks, explicit experimental questions, held-out routing captures, multiple policy baselines, failure analysis and cost-model work. This is directly analogous to Wingnut's challenge-based research approach. We should treat its work as prior art and an independent comparator, not reimplement old work blindly.

## Source map

| Pinned source | What was observed / possible use |
| --- | --- |
| [simulator README](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/README.md) | Offline replay of layer-qualified expert accesses; separate demand hit and prefetch coverage metrics; real and synthetic streams. |
| [auto_research_policies.md](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/auto_research_policies.md) | Literature extraction, executable baselines, independent OPT checks and simulator acceleration work split by dependency. |
| [auto_research_prefetch_eviction.md](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/auto_research_prefetch_eviction.md) | Composable eviction/prefetch/admission design, holdouts, causality tests, wasted transfer and stall metrics. |
| [policies.py](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/policies.py) | LRU, LFU, ARC, LIRS, SIEVE, S3-FIFO, W-TinyLFU, per-layer policies, LCNU and oracle variants. Some policy variants explicitly consume future traces and are **bounds only**. |
| [belady_cache_simulator.py](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/belady_cache_simulator.py) | Offline optimal demand cache; pure-Python core supports known-answer tests without GPU. |
| [prefetch_eviction_study.md](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/prefetch_eviction_study.md) | Admission/preemption policy research, single-link simulation, real-trace tuning/test separation. |
| [default_policy_study.md](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/default_policy_study.md) and [recommendations](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/recommendations.md) | Decode-only LCNU, nearest-neighbour routing history, probationary admissions. These are study-specific recommendations, not necessarily the latest best policy. |
| [EXPERIMENTS.md](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/EXPERIMENTS.md) | Large continuing research ledger; later costfit/shared_costfit entries and addenda mean the three early rounds are not the whole research frontier. Many entries specify dirty commits; recover exact code and fixture provenance before independent reproduction. |
| [timing_model.py](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/timing_model.py) | Parameterized serial host-to-device transfer replay, demand priority, cancellation of queued requests, wasted transfer accounting, measured link assumptions distinct from predicted stall. |
| [expert_predictor.py](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/moe_infinity/memory/expert_predictor.py) | Runtime predictor uses activation trace similarity, masks past layers and applies a distance decay. |
| [expert_prefetcher.py](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/moe_infinity/memory/expert_prefetcher.py) | Native capabilities, demand/route-ahead/background priority bands, per-phase policy telemetry. |
| [overlap_budget.py](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/moe_infinity/memory/overlap_budget.py) | Adaptive prefetch budget from measured compute windows, bandwidth, queue waits, issue overhead and in-flight bytes; deterministic candidate sorting and bounded cold start. |
| [offloading_policy.py](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/moe_infinity/memory/offloading_policy.py) | Python LRU and ARC interfaces; distinguish these from native runtime policy authority. |

Tests located: `tests/python/unit/test_cache_simulator_{belady,policies,prefetchers,mrc}.py`, `test_overlap_budget.py`, native queue accounting and eviction tests under `tests/cpp/unit/prefetch/`. Read and run selected tests before making integration claims.

## What upstream reports (not independently reproduced)

The Round 3 report evaluates real batch-1 Qwen3 routing captures using a modeled serial transfer link. Compared against LCNU eviction alone, its default policy reportedly reduced simulated stall by 15–31% on Qwen3-30B-A3B and 9–16% on Qwen3-235B, with held-out requests. Against an approximation of the earlier runtime policy, reported reductions were larger. These are modeled stall results, not measured tokens/s or consumer-card throughput. The study tunes on the first half of 30B requests and tests on the second half plus held-out 235B requests. Trace data is git-ignored in the runbooks; availability must be verified.

Key ideas: layer-cycle-aware expected next use (LCNU); prefill not treated as ordinary decode routing evidence; nearest-neighbour matching on past routing trajectories; speculative experts kept on probation with capacity charged until actual demand; queued demand outranks speculative transfers; avoid same-ID cross-layer predictions where expert IDs are layer-specific.

Do not conclude these are novel Wingnut ideas or universally optimal. Later costfit experiments in the ledger require a dedicated review.

## Wingnut overlap and potential differentiation

| Dimension | Upstream | Wingnut CAP-002 |
| --- | --- | --- |
| Cache key | (layer, expert) | (layer, expert) |
| Main comparator | Real-routing replay + synthetic traces; independent optimal bounds | Synthetic skewed / phase-shift / uniform holdouts |
| Transfer model | Reviewed simulator is a single serial host-GPU link | Separate NVMe-to-RAM and RAM-to-VRAM queues |
| Objective | Demand hits, coverage, waste, modeled stall | Weighted effective latency with PCIe waste penalty |
| Predictor | Online routing history (plus separately labeled oracles) | Existing challenge-provided confidence-ranked lookahead; champion calibrates confidence |
| Platform | Study link parameters from RTX PRO 6000; runtime supports host/SSD | Consumer-system research; calibrate actual PCIe, NVMe, and GPU budgets |
| Current control | Study policy combinations, runtime measured-overlap budgeting | Online confidence calibration, frequency decay, regime detection, capped queue budgets |

Potential niche: demonstrate whether explicit two-tier queue coordination, online drift handling and calibrated admission improve latency/waste **beyond strong established eviction and prefetch baselines** under realistic consumer constraints. The fact that the simulator reviewed uses one modeled link does not prove the upstream runtime lacks multi-tier scheduling or that our method is novel. Audit native I/O, scheduler and recent experiments next.

## Proposed experiments

1. Source-pin a minimal stand-alone cache simulator checkout; run Belady/policy/prefetch tests and small synthetic traces (CPU only, no heavy dependency installs without review). Verify hit/miss accounting against a brute-force known-answer oracle and permutation-of-future causality control. No untrusted pickle/PT inputs.
2. Create a **separate** research comparator, not a CAP-002 submission or verifier change: matched causal traces, layer keys, cache capacity, sufficient/insufficient working-set regimes, no-prefetch LRU/LFU/LCNU, probation, and oracle bounds separately labeled. Track predictor cost and charged speculative capacity.
3. Adapt measured-overlap budgeting as a candidate control principle: use available queue timing safely, bound speculative issuance by expected useful compute window, compare with current champion without changing challenge information access. Keep independent fixtures and unchanged hidden verifier.
4. Add two-link calibrated fixture comparing RAM hit, SSD miss, late/canceled prefetch, duplicate transfers, contention and phase transitions. Report per-link bytes, queue residence, p50/p95 latency, stalls, peak memory, accuracy, waste and total latency; avoid conflating hit rate and realized throughput. Validate no regression under uniform routing and use existing Wingnut advance/kill gates.
5. Once lightweight work passes, collect local routing traces from a small compatible MoE model and measure PCIe/NVMe/compute parameters on the consumer GPU under resource lock and bounded memory. Do not assume RTX PRO 6000 link results transfer.

## Contribution candidates

Upstream [CONTRIBUTING.md](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/CONTRIBUTING.md) accepts code, tests, documentation and performance improvements. For major behavior changes, discuss scope before implementation.

Current issue sample (read-only, titles inspected 2026-12-20):
- [#297 Blackwell hot-path roofline tracking](https://github.com/EfficientMoE/MoE-Infinity/issues/297), [#315 router launch/sync bottlenecks](https://github.com/EfficientMoE/MoE-Infinity/issues/315), [#311 offloaded GPT-OSS dequantization](https://github.com/EfficientMoE/MoE-Infinity/issues/311), [#308 gate/up GEMM fusion](https://github.com/EfficientMoE/MoE-Infinity/issues/308). These are plausible later GPU-performance investigations; no fixes are claimed.
- More immediate potential contribution: reproducible consumer-GPU link calibration and independent two-tier trace comparison, a compact non-GPU simulator regression test, or documentation clarifying modeled versus measured results. Check whether a corresponding ticket or pending PR already exists; offer evidence first. Do not file speculative bug reports.

## Disposition and next action

CANDIDATE for independent baseline and methodology reuse; not approved as a production dependency. Start CPU-only simulator reproduction and compare latest costfit/LCNU policies before tuning Wingnut. Keep this as an explicitly separate experiment and preserve negative findings. Use `PROJECT_CONFIG.md` resource rules and receipt schema for actual results. No numerical claims in this note are local verification receipts.
