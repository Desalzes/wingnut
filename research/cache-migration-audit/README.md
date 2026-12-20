# EXT-008 — Migration-accounted shadow-policy replay

2026-12-20 • secondary CAP-002 / EXP-002 research • SOFTWARE_TRACE_SIM

## Question and source

Does the credited hit advantage of a shadow-cache arbiter survive synchronizing a single real expert cache at each policy change? Source: [EfficientMoE/MoE-Infinity at a306c25](https://github.com/EfficientMoE/MoE-Infinity/tree/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research). CostFit, CostFit3 and RotHead docstrings explicitly disclose that migration is not modeled; FOLLOW already implements lazy real-cache convergence. This is a quantified modeling limitation, not an undisclosed defect. Both earlier proposed patches remain separate; this replay uses unmodified pinned upstream.

## Accounting

Let B be the pre-access active leaf's resident set, A the selected leaf's post-access target, and k the requested expert. Resolve nested leaves recursively, not the wrapper's potentially incorrect public resident view. A demand transfer is necessary iff k is absent in B; extra migration transfers are the members of A minus B minus {k}. Sum these counts without double charging k. On a switch, retain common experts, evict non-target members, load missing targets including the demand if needed. All 72 policy/workload cells had the requested expert in the post-access target every time and remained within capacity. Thus this minimum-load construction is feasible as a serial, equal-slot, read-only demand+switch cache abstraction, not as a timed implementation. Terminal switch extras are excluded from cost totals (none are needed to serve a subsequent access). A weighted model uses demand loads + alpha * extra loads; alpha is a sensitivity parameter, not a measured overlap factor.

Independent five scripted controls cover absent-shadow-hit demand, target migration, overlap, no change and bypass. Per-access assertions verify no non-demand loads or mismatched hit counts on non-switches, exact hit/miss totals and capacity. FOLLOW uses the actual real resident mapping instead of shadow leaves. Each access's credited-hit digest, per-switch events and hashes are preserved.

## Results

Nine Wingnut public synthetic cases (three routing regimes x three seeds, 82,944 accesses per policy; 288 expert slots) and three upstream alternating-regime synthetic cases (three seeds, 192,000 accesses per policy; 64 slots). Six algorithms; 72 policy/workload cells, 1,649,664 total accesses. No GPU or actual trace/model weights.

| Policy | Wingnut reported misses | Actual demand | Extra migration | Total (alpha=1) | Upstream total (alpha=1) |
|---|---:|---:|---:|---:|---:|
| LCNU | 45024 | 45024 | 0 | 45024 | 48417 |
| S3FIFO | 45579 | 45579 | 0 | 45579 | 50948 |
| RotHead | 44896 | 44897 | 324 | 45221 | 49426 |
| CostFit | 44970 | 44970 | 89 | 45059 | 51399 |
| CostFit3 | 44970 | 44970 | 89 | 45059 | 50199 |
| FOLLOW | 44976 | 44976 | 0 | 44976 | 50668 |

CostFit's 54 fewer reported misses vs LCNU become 35 more loads after charging migration. Break-even alpha vs LCNU is 54/89 = 0.607; vs FOLLOW it is only 6/89 = 0.0674. RotHead break-even alpha vs LCNU is 127/324 = 0.392; vs FOLLOW it is 79/324 = 0.244. At equal transfer cost FOLLOW saves 48 loads vs LCNU (0.107%) on Wingnut, not enough to claim meaningful performance improvement. In the independent upstream workload LCNU wins all three seeds, and FOLLOW is 2,251 loads worse than LCNU (+4.65%). These are aggregate matched load counts, not latency. At the simulator's hypothetical 2.5 MiB per expert, CostFit's 89 extra loads represent 222.5 MiB input traffic, RotHead's 324 represent 810 MiB; actual device traffic and time remain unmeasured.

One precise RotHead boundary (Wingnut skewed, seed 20261224, zero-based index 4095) reports a hit on an absent expert at the LCNU->S3FIFO switch, requiring the demand load plus 50 other incoming experts. It credits the new leaf's pre-access history even though that leaf was not the pre-access active cache; this is consistent with its disclosed shadow model but not a real single-cache hit. On the longer cases CostFit3 changes active leaves 10 times despite only six outer switches; counting outer switches hides four nested changes. Using the old inner's *post*-access resident set for deltas can miscount demand and migration; this audit snapshots B before advancing the policy.

## Reproduce

Run from Wingnut repo root after checking out the pinned upstream in a separate reviewed CPU-only workspace:

    PYTHONPATH=research python research/cache-migration-audit/audit_migration.py --upstream /path/to/MoE-Infinity --runner wingnut_bench/runner.py > replay.json

The runner is the previously reviewed Wingnut source at 9592579f5d6e73439f65a3a52d1e566721c9de05; if changed, use that pinned revision. The script uses existing research/compare_cap002.py and extracts only the exact trace-generation functions. The result is one JSON document; saved artifacts split out rows by workload family and keep metadata/aggregate in summary.json. All assertions completed. Source hashes are in summary.json; receipt validates against the Wingnut schema.

## Decision

Reject direct adoption of shadow-hit scoring as a physically meaningful CAP-002 comparator. Retain LCNU and FOLLOW as independent demand-only baselines, with FOLLOW's small short-trace advantage treated as non-generalizing. For a future migration-aware policy, consider a causal break-even gate comparing predicted incremental hits over a dwell horizon against actual resident delta and estimated bandwidth cost, and use FOLLOW-style lazy convergence as the baseline. Validate against fixed LCNU and FOLLOW on held-out varied regimes, measured metadata overhead and exact two-tier queue semantics before any adoption. The existing two-tier champion, verifier, leaderboard, and official H2.2 verdict are unchanged. No upstream edits, no reproduction of their reported real-trace results, no measured latency/power, no claim of novelty.
