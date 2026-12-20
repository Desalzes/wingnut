# EXT-008 — Cache wrapper residency and keys regression

2026-12-20 • Secondary CAP-002 / EXP-002 research • SOFTWARE_TRACE_SIM

Source: [MoE-Infinity pinned checkout](https://github.com/TorchMoE/MoE-Infinity/tree/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator). The six edited files are in research/ under that simulator, not Wingnut production code. This candidate is independent of the earlier CostFit decay patch.

## Defects

- CostFit, CostFit3, ShadowFit and DecayFit forward their keys property to a non-existent inner keys attribute; SharedCostFit and SharedCostFit3 inherit that failure. A single access and keys read reproduces AttributeError.
- RotHead and HotFit maintain shadow inner policies but expose the unused base OrderedDict as resident. The public resident view remains empty despite a nonempty selected cache. CostFit3 and SharedCostFit3 inherit the incorrect view while selecting RotHead. Harness capacity checks using the public view can consequently pass vacuously.
- Candidate: derive keys from the selected resident mapping and alias the active resident mapping after each RotHead/HotFit demand access.

## Reproduction

Use a clean checkout of the pinned revision in a separate environment. Run from this artifact directory, with UPSTREAM pointing to that checkout:

    python audit_residency.py --upstream "$UPSTREAM" --variant original > original-replay.json
    git -C "$UPSTREAM" apply "$PWD/cache-wrapper-residency.patch"
    python audit_residency.py --upstream "$UPSTREAM" --variant corrected > corrected-replay.json

The harness extracts the upstream gen_regime_flip function from tests/python/unit/test_shared_costfit_parity.py without invoking the entire upstream package test suite. Seed 1; 64,000 demand accesses, 8 layers, capacity 64, segment 12,288, rotate_p=1.0, prior=1/16. Each access compares the public mapping with the recursively selected leaf, including order, checks actual capacity, and verifies keys where declared. Original negative controls detect the failures explicitly. Raw JSON records source hashes and decision digests.

| Variant | Before mismatches | After | Hits (both) |
|---|---:|---:|---:|
| RotHead | 64000 | 0 | 47488 |
| HotFit | 64000 | 0 | 47488 |
| ShadowFit | 0 | 0 | 47688 |
| DecayFit | 0 | 0 | 46773 |
| CostFit | 0 | 0 | 46671 |
| CostFit3 | 39425 | 0 | 47029 |
| SharedCostFit | 0 | 0 | 46671 |
| SharedCostFit3 | 39425 | 0 | 47029 |

All six declared keys interfaces failed initially and succeeded after correction. Across all eight variants, hit/miss totals, switch counts, policy choice counts and hit/choice sequence SHA-256 matched exactly; up to 64 residents were previously hidden. No performance gain is claimed.

## Limits and contribution path

Only Python demand-only simulator behavior tested, on one synthetic trace, not full upstream CI, real GPU traces, migration accounting or physical capacity. Aliasing the mutable mapping is deliberately a narrow candidate for post-access reporting; it does not establish an eviction/prefetch mutation or composition contract. Review inherited mutators and possibly prefer a read-only view before generalizing. A contribution should add small unit tests for first access and forced policy switches, then run upstream CI. No issue/PR was filed upstream and no upstream files changed. Wingnut's champion, scoring and official H2.2 verdict remain unchanged.

Next: audit migration accounting during shadow-policy switches and clarify which wrappers support mutating operations; then evaluate separate public repos for independent baselines.
