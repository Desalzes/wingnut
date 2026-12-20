# Candidate upstream fix — CostFit switch-cost decay

**Date:** 2026-12-20 | **Status:** candidate patch validated in synthetic tests; maintainer intent and original real-trace results pending. No upstream writes. Source pin: [EfficientMoE/MoE-Infinity @ a306c25df26f0669d3d3636cf1e417e48bf057c1](https://github.com/EfficientMoE/MoE-Infinity/commit/a306c25df26f0669d3d3636cf1e417e48bf057c1). Upstream main still pointed to this commit when checked.

## Defect and evidence

[CostFit](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/policies_costfit.py#L8-L11) and [CostFit3](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/policies_costfit3.py) describe a switch penalty that decays with access count. The original only multiplies the mass by the per-access decay constant when a policy switches, which effectively accumulates lifetime switch count, not recent switch count. Both versions use half-life 32,768 accesses / arbitration every 4,096.

The expected recurrence is:
- At each access, mass <- mass * decay.
- If arbitration switches at that access, mass <- mass + 1.
- The threshold is base margin + gamma * current mass.

The change in the [patch](costfit-switch-mass-decay.patch) is exactly these two substitutions in each of CostFit and CostFit3. SharedCostFit and SharedCostFit3 inherit the corresponding controller; FOLLOW constructs CostFit and therefore picks up the correction without new source edits. This is an experimental controller correction, not a fix to engine default eviction or GPU execution.

Search of accessible upstream issues/PRs for CostFit and "switch mass" found no matching issue; existing PRs [#342](https://github.com/EfficientMoE/MoE-Infinity/pull/342) and [#348](https://github.com/EfficientMoE/MoE-Infinity/pull/348) already introduce experimental CostFit policies and a single-resident-set FOLLOW realization. **Correction to our prior research direction:** FOLLOW already implements demand-only lazy convergence to shadow policy residency with no bulk migration. Study FOLLOW as a competing baseline instead of claiming this architectural idea is novel.

## Controlled reproduction

After forced first switch, feed equal-result dummy policy accesses, using actual default half-life. Then inject a lead of 0.6 percentage points into the challenger and call the arbitration method. The controlled test isolates controller behavior; the injected rates are not a model trace.

| Check | Original | Corrected |
| --- | ---: | ---: |
| Immediately after first switch | 1 | 1 |
| After 32,768 accesses | 1 | 0.5 |
| After 65,536 accesses | 1 | 0.25 |
| Required lead after 65,536 accesses | 0.75 pp | 0.5625 pp |
| Switch back on 0.6 pp lead | No | Yes |
| Mass after returning switch | 1 (no switch) | 1.25 |

All five policy/controller forms (CostFit, CostFit3, both shared variants and FOLLOW) exhibited the same verified distinction within floating-point tolerance.

## Regression replay

Six deterministic synthetic workloads, 283,024 expert accesses per policy/version (2,830,240 replayed accesses across five policy variants before/after). Five new explicit synthetic layer-cyclic cases plus the exact 64,000-access upstream multi-switch generator from `tests/python/unit/test_shared_costfit_parity.py`. No model weights, real captures or CUDA used.

**30/30 policy/workload before-after hit/choice digests identical.** Shared-vs-unshared parity (recorded aggregate hits/misses, switch sequences, mass, and hit/choice digest) passed; FOLLOW's actual residency invariants and offline OPT bound passed.

| Upstream multi-switch stress trace | Original hits | Corrected hits | Switches in both |
| --- | ---: | ---: | ---: |
| CostFit / Shared | 46,671 | 46,671 | 4 |
| CostFit3 / Shared | 47,029 | 47,029 | 2 |
| FOLLOW | 46,926 | 46,926 | 4 |

The four CostFit mass checkpoints changed from ~1, 2, 3, 4 to 1, 1.8409, 2.5480, 2.9648. Choices remain unchanged on these sampled traces, but the controlled threshold example proves a decision difference is possible. No performance gain claimed.

## Reproduce

1. Obtain the pinned upstream checkout in two isolated directories; review code before running. Apply `git apply --check /path/to/costfit-switch-mass-decay.patch` then apply in the candidate checkout only.
2. Run both:
   - `python audit_costfit_decay.py --upstream /path/to/original --variant original > original.json`
   - `python audit_costfit_decay.py --upstream /path/to/candidate --variant corrected > corrected.json`
   - `python audit_costfit_multiswitch.py --upstream /path/to/original > multi-original.json`
   - `python audit_costfit_multiswitch.py --upstream /path/to/candidate > multi-corrected.json`
3. Review exact source hashes and outputs committed here. The run used reviewed minimal exports of the relevant upstream Python modules and test-generator source, not a full checkout. No pytest installed; full upstream tests were not run.

## Upstream handoff (draft, not posted)

Suggested title: "CostFit: switch penalty does not decay during accesses without switching"

- Explain documented vs implemented recurrence and provide the tiny half-life regression.
- Determine whether the original behavior is intentional: [Addendum16](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/ADDENDUM16.md) and [Addendum17](https://github.com/EfficientMoE/MoE-Infinity/blob/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research/ADDENDUM17.md) concern sealed experiment logic and published results. A semantic change may worsen oscillation; do not silently alter historical frozen artifacts.
- Ask maintainers whether to clarify docs and preserve existing policy as legacy, or introduce a versioned decaying-policy variant and rerun original stability/near-dominance experiments. Real trace files and entire upstream CI are still needed before proposing a production change.
- Candidate acceptance: full upstream tests, original real-trace sweeps including exp667/668 stability gates, versioned provenance, and FOLLOW replay. No benefit guaranteed.

**Disposition:** candidate correction supported at synthetic software-test tier; unresolved upstream design choice, not a definitive real-workload improvement. No Wingnut champion or evaluator changed. [Secondary verification receipt](receipt.json).
