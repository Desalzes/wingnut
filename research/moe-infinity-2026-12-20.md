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

## Executed follow-up — 2026-12-20 (software trace simulation)

**Reproduction artifacts:** [script](compare_cap002.py), [full results and source hashes](moe-infinity-cap002-comparison-2026-12-20.json), [experimental receipt](moe-infinity-cap002-comparison-receipt-2026-12-20.json). Wingnut source pinned to main commit `9592579f5d6e73439f65a3a52d1e566721c9de05`; upstream pin unchanged. CPU only, Python 3.12.16, no external datasets. Run with these checkouts using `python research/compare_cap002.py --wingnut /path/to/wingnut --upstream /path/to/MoE-Infinity`. The script imports the selected upstream policy and OPT implementations and evaluates the two exact Wingnut simulator functions independently; it does not modify or replace the verifier. No dependencies or upstream files are vendored.

### Check 1: exact upstream demand-only policies

Verified upstream Belady against independent exhaustive minimum-miss search on 400 small cases (including capacity 0). LRU loses to OPT on a cyclic negative-control trace. Default upstream LCNU shared-prefix cache decisions were invariant to a changed future suffix in a targeted check. All online demand hits <= OPT for all 27 CAP-derived workload/capacity cells.

Single-tier hit percentages, averaging 3 public seed bases, capacity 288 (initially empty, not Wingnut's tier initialization):

| Regime | LRU | LFU | upstream LCNU | offline OPT |
|---|---:|---:|---:|---:|
| Skewed | 57.14 | 66.64 | 62.77 | 77.03 |
| Phase shift | 46.47 | 50.38 | 50.96 | 70.98 |
| Uniform | 22.50 | 23.08 | 23.42 | 56.33 |

LFU wins stable skew; LCNU edges LFU under phase shift. OPT is a future-aware bound only, not implementable online. Full results include 96 and 576 capacity sweeps. These hit rates are not directly comparable to dual-tier latency.

### Check 2: two-tier Wingnut simulator comparison

Existing champion reproduces its published **10.232** exactly on the public default seed. The comparator uses the unchanged evaluator and the same noisy lookahead for prefetch-enabled policies. Three declared public seed bases 20261216, 20261220, 20261224; no official held-out/secret seeds accessed.

| Policy | 20261216 | 20261220 | 20261224 | Mean weighted penalized ms/token |
|---|---:|---:|---:|---:|
| Current champion | 10.2320 | 10.1561 | 10.0834 | 10.1572 |
| LRU demand only | 14.3838 | 14.4617 | 14.4873 | 14.4443 |
| LCNU-inspired two-tier demand | 14.1085 | 14.3503 | 14.0302 | 14.1630 |
| LCNU-inspired + fixed overlap-window prefetch | 13.9030 | 14.1035 | 13.7398 | 13.9154 |

The adapters are **independent approximations**, not exact MoE-Infinity runtime ports: layer-batch observation occurs after demand, externally managed two-tier residency, fixed prior and shared victim score, with predeclared per-step window budget. No kNN, probation buffer, dynamic telemetry, native runtime, or later costfit policy was ported. The LCNU+window comparator is **37.0% worse** than the current champion in mean modeled score. Relative to its own demand-only adapter it reduces the weighted score by ~1.75%, but uniform mean penalized ms/token worsens from 21.4357 to 23.4739 (~9.5%), making it unsuitable to promote. It is not a claim the champion beats upstream's full production system. The draft forecasts are synthetic and generated from future true routes with noise; compare like-for-like only within the benchmark.

No changes to capsule submissions, verifier, champion, or registry. The receipt is a secondary research comparison linked to EXP-002/H2.2, not a new official champion or registered experiment. Falsified only the tested candidate's improvement criterion, not the general hypothesis. All measurements are SOFTWARE_TRACE_SIM, not tokens/sec, hardware timing or proof of superiority.

### Next action

Maintain exact upstream LCNU and OPT single-tier baselines; investigate recent costfit and prefetch admission implementation, then test matched ablations (e.g. champion's same prefetch logic with only victim selection altered), held-out trace comparison, and actual consumer system calibration. Do not promote the weaker adapter. A full study of native upstream runtime and independent dual-tier realistic routing remains open.

## Follow-up: matched eviction ablation and exact CostFit replay (2026-12-20)

**Executed:** [ablation script](ablate_cap002.py), [ablation raw results](moe-infinity-cap002-ablation-2026-12-20.json), [CostFit replay script](compare_costfit.py), [CostFit raw results](moe-infinity-costfit-comparison-2026-12-20.json), [receipt](moe-infinity-cap002-ablation-receipt-2026-12-20.json). Same pinned Wingnut and upstream source as the first comparison. CPU-only Python 3.12.16. Source hashes are in each result. Run from the branch holding these scripts with `python research/ablate_cap002.py --wingnut /path/to/pinned-wingnut` and `python research/compare_costfit.py --wingnut /path/to/pinned-wingnut --upstream /path/to/pinned-moe-infinity`. Review source before importing it; the measured run used minimal exported, inspected upstream modules. No verifier or capsule modifications.

### A. Matched ablation: change only victim ranking

After the previous experiment confounded prefetch and eviction, retain the exact champion's inherited prefetch method, calibration, drift state, and queue logic. Adapt the upstream LCNU expected-next-use ranking to layer-batch observations, with champion recency guard and strongly protected forecast keys, on VRAM only, RAM only, or both. The shadow LCNU state is independent and observes the same events. It is not an exact upstream runtime port. Identity control disables both rank overrides; all three seeds reproduced every baseline regime metric exactly. Negative control removes guard/protection and detects an intentionally forbidden eviction. No parameter fitting after results.

| Variant | Weighted penalized ms/token | Relative to champion | Uniform penalized ms/token |
|---|---:|---:|---:|
| Champion / identity | 10.1572 | reference | 16.6173 |
| LCNU-inspired VRAM only | 10.2644 | +1.06% | 16.6026 |
| LCNU-inspired RAM only | 10.4773 | +3.15% | 16.6546 |
| LCNU-inspired both tiers | 10.5644 | +4.01% | 16.6303 |

Three public seed bases, no official holdouts. VRAM-only gives slight uniform improvement but worsens overall; all candidates fail the exploratory >=2% improvement criterion and lose overall on every seed. Retain champion. Primary bottleneck appears not to be addressed by directly swapping in this eviction formulation; avoid treating the benchmark as proof about physical hardware. This does not isolate the cause of the regression beyond victim-ranking intervention.

### B. CostFit / CostFit3: exact upstream code audit

Pinned sources:
- [CostFit](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/policies_costfit.py)
- [CostFit3](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/policies_costfit3.py)
- [RotHead](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/policies_rothead.py)
- [Shared-state implementation](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/policies_shared_costfit.py) and [ADDENDUM26](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/ADDENDUM26.md).

These are shadow-cache policy arbiters: evaluate competing logical caches concurrently, choose a policy according to a decaying hit-rate score and switch barrier. CostFit3 adds RotHead; shared-state implementations reduce duplicate per-key metadata at the cost of extra indirection. Upstream explicitly discloses that physical migration is not modeled.

Exact source replay on the same nine 9,216-access traces, initially empty single-tier cache, capacity 288; **82,944 expert accesses** in total.

| Policy | Aggregate demand hit rate | Observed active-policy switches | Newly resident keys at switches |
|---|---:|---:|---:|
| LCNU | 45.7176% | 0 | 0 |
| S3FIFO | 45.0485% | 0 | 0 |
| CostFit | 45.7827% | 2 | 90 |
| CostFit3 | 45.7827% | 2 | 90 |
| Shared CostFit | 45.7827% | 2 | 90 |
| Shared CostFit3 | 45.7827% | 2 | 90 |
| Offline OPT | 68.1110% | n/a | n/a |

Shared-state versions reproduced aggregate hit/miss/switch/incoming counts and the pre-access membership check in 18 paired cells. This is aggregate parity, not full decision sequence parity. No CostFit hit was credited absent from the resolved active inner cache immediately before access on these traces.

CostFit gains **54 hits** over LCNU (+0.0651 percentage points); both observed switches occur in skewed traces. At switches, the incoming shadow cache has 39 and 51 keys absent from the outgoing cache's post-access resident set. If realized by explicitly materializing the entire incoming set using CAP-002's 2.5 MiB expert assumption, the gross staging requirement is 225 MiB, or 90 transfers at a single-tier abstraction; actual source tier, residency, shared data, overlapped or lazy migration may change the cost. This is not an actual hardware measurement or proof the policy loses under a physically implemented switch. The two unmodeled migration events already exceed the extra hits in count, so naively optimizing hit-rate alone is questionable.

### Potential upstream contribution: switch-mass semantics

The pinned CostFit and CostFit3 docs describe a recent-switch mass that decays per access at the scoreboard's half-life. The implementation updates this mass only in the successful switching branch, using one decay multiplication per switch. There is no decay on ordinary accesses or no-switch arbitration. A targeted forced-switch test confirms the mass remains unchanged after ten no-switch arbitrations. This is a **source/doc semantic discrepancy**, not a validated performance bug. Before submitting upstream, check the latest branch, open issues/PRs and intended policy definitions. Proposed minimal regression: after a forced switch, feed a long stationary interval with no switches, then check whether the effective barrier returns toward the base margin as described. If intended, lazily decay using elapsed access count for equivalent per-access behavior, benchmark against pinned original, include tests and documentation. Do not open an upstream issue until scope and expected semantics are confirmed.

### Next queued research

- Implement residency-aware shadow switching in a separate experimental comparator: active physical cache stays fixed; shadow candidates may propose a new ranking, but no free shadow cache transfer. Charge actual migration or perform lazy admission; evaluate modeled latency, waste, bytes, and phase sensitivity. Compare against unchanged champion and no-switch baseline. Use longer causal real-model routing traces when available.
- Verify the switch-mass discrepancy on the latest upstream revision and compare original vs explained behavior without tuning on public challenge seeds.
- Calibrate both device transfer links locally before interpreting any modeled latency as throughput.

**Disposition:** do not promote any tested eviction-only variant or CostFit as a CAP-002 dependency. Keep upstream methods as independent baselines and the migration-accounting idea as a research candidate. No external writes. Receipt evidence tier SOFTWARE_TRACE_SIM.

## CostFit decay correction — follow-up

See [candidate fix, regression tests, patch, and receipts](costfit-decay-fix/README.md). Pinned main still exhibits non-decay. Minimal corrected recurrence passes targeted half-life checks in five policy variants and 30/30 synthetic before/after policy-trace replays; no hit-rate improvement demonstrated. Maintainer intent and real-trace stability still need confirmation. Upstream FOLLOW (PR #348) already solves the single-residency lazy migration problem; benchmark it before pursuing our own migration-aware approach. No upstream writes.
