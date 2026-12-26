# CostFit switch penalty · independent CPU reproduction

Checked 2026-12-26 against [MoE-Infinity main at a306c25d](https://github.com/EfficientMoE/MoE-Infinity/tree/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research). The test runs on the simulator modules. It requires no GPU. The candidate patch is local to the comparison copy.

## Draft upstream issue

**CostFit and CostFit3 retain the full switch penalty after two half-lives**

The CostFit module describes a switch count that decays at the same rate as its per-access scoreboard. Both controllers currently update the count only when they switch. Is the intended unit elapsed accesses or switches?

In the [CPU regression](regression_costfit.py), only S3-FIFO hits during the first arbitration segment. After the first switch, every policy misses. The controllers receive the same synthetic 0.6 percentage point challenger lead in independent trials immediately after the switch and 65,536 accesses later.

| Observation | Current implementation | Per-access candidate |
| --- | ---: | ---: |
| Switch mass after 32,768 accesses | 1 | 0.5 |
| Switch mass after 65,536 accesses | 1 | 0.25 |
| Lead required after 65,536 accesses | 0.75 pp | 0.5625 pp |
| Return immediately | No | No |
| Return after 65,536 accesses | No | Yes |
| Mass after delayed decision | 1 | 1.25 |

Would you prefer a separate policy version to preserve the published experiments, or a documentation clarification if the current behavior is intentional?

## Reproduce from Wingnut

Use a clean, detached checkout of the linked revision. These commands leave that checkout unchanged. Set MOE to its absolute path.

```bash
set -eu
test "$(git -C "$MOE" rev-parse HEAD)" = a306c25df26f0669d3d3636cf1e417e48bf057c1
test -z "$(git -C "$MOE" status --porcelain)"
case_dir="$PWD/research/costfit-decay-fix"
tmp=$(mktemp -d)
git -C "$MOE" archive HEAD benchmarks | tar -x -C "$tmp"
run_test() {
    (cd "$1" && python -m unittest discover -s "$case_dir" -p regression_costfit.py -v)
}
# Inspect the four expected assertion failures before interpreting the comparison.
run_test "$MOE" || echo 'Check the failures against the table above'
(cd "$tmp" && git apply "$case_dir/costfit-switch-mass-decay.patch")
run_test "$tmp"
```

## Validation and scope

Python 3.12.16, selected simulator sources fetched at the pin. Four subtests failed on the original for the expected reasons. Both test methods passed with the isolated [candidate](costfit-switch-mass-decay.patch). This is a controller-level test with synthetic outcomes and injected rates.

The existing [audit](audit_costfit_decay.py) also completed on both copies. Across five workloads totaling 219,024 accesses per policy, all five policies kept identical replay results except for final switch mass. No speedup or cache hit improvement was observed in those runs. Real traces, upstream CI and GPU tests remain unverified.

Keep the [residency candidate](../cache-wrapper-residency-fix/README.md) separate. Its mutable mapping alias could bypass inner eviction bookkeeping when prefetch operations mutate it. Test nested wrappers and victim removal before considering that change upstream.
