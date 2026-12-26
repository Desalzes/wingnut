# CostFit switch penalty · independent CPU reproduction

Checked 2026-12-26 against [MoE-Infinity main at a306c25d](https://github.com/EfficientMoE/MoE-Infinity/tree/a306c25df26f0669d3d3636cf1e417e48bf057c1/benchmarks/cache_simulator/research). The test runs on the simulator modules. It requires no GPU. The candidate patch is local to the comparison copy.

## Draft upstream issue

**CostFit and CostFit3 retain the full switch penalty after two half-lives**

The CostFit module describes a switch count that decays at the same rate as its per-access scoreboard. Both controllers currently update the count only when they switch. Is the intended unit elapsed accesses or switches?

In the [CPU regression](https://github.com/Desalzes/wingnut/blob/d95c6a67ae4110ed33ff77b652e417c843037883/research/costfit-decay-fix/regression_costfit.py), only S3-FIFO hits during the first arbitration segment. After the first switch, every policy misses. The controllers receive the same synthetic 0.6 percentage point challenger lead in independent trials immediately after the switch and 65,536 accesses later.

| Observation | Current implementation | Per-access candidate |
| --- | ---: | ---: |
| Switch mass after 32,768 accesses | 1 | 0.5 |
| Switch mass after 65,536 accesses | 1 | 0.25 |
| Lead required after 65,536 accesses | 0.75 pp | 0.5625 pp |
| Return immediately | No | No |
| Return after 65,536 accesses | No | Yes |
| Mass after delayed decision | 1 | 1.25 |

These are experimental cache controllers. The comparison makes no claim about production inference throughput. Would you prefer a separate policy version to preserve the published experiments, or a documentation clarification if the current behavior is intentional?

## Reproduce from Wingnut

Run in Bash from the Wingnut root with CPython 3.12. Set `MOE` to a local MoE-Infinity clone containing the pinned revision. Git extracts only the four controller dependencies into a temporary directory. This skips package initializers and optional dependencies, leaves both working trees unchanged and tests the original and patched versions separately. The checks require the precise baseline failures, so an import error, unexpected pass or empty test suite stops the comparison.

```bash
set -euo pipefail
case_dir="$PWD/research/costfit-decay-fix"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/original" "$tmp/candidate"
pin=a306c25df26f0669d3d3636cf1e417e48bf057c1
git -C "$MOE" archive "$pin" \
    benchmarks/cache_simulator/policies.py \
    benchmarks/cache_simulator/research/policies_{costfit,costfit3,rothead}.py \
    | tar -x -C "$tmp/original"
cp -R "$tmp/original/benchmarks" "$tmp/candidate/"
(cd "$tmp/candidate" && git apply "$case_dir/costfit-switch-mass-decay.patch")
run_test() {
    (cd "$1" && python3 -E -B -S -m unittest discover -s "$case_dir" -p regression_costfit.py -v)
}
# Require the two specific failures in each controller. Any other error stops the run.
status=0
run_test "$tmp/original" >"$tmp/baseline.log" 2>&1 || status=$?
cat "$tmp/baseline.log"
test "$status" -eq 1
grep -Fxq 'FAILED (failures=4)' "$tmp/baseline.log"
test "$(grep -Fc "AssertionError: 's3fifo' != 'lcnu'" "$tmp/baseline.log")" -eq 2
test "$(grep -Fc 'AssertionError: 1.0 != 0.5 within 9 places' "$tmp/baseline.log")" -eq 2
run_test "$tmp/candidate" >"$tmp/candidate.log" 2>&1 || { cat "$tmp/candidate.log"; exit 1; }
cat "$tmp/candidate.log"
grep -Eq '^Ran 2 tests in ' "$tmp/candidate.log"
```

## Validation and scope

Python 3.12.16. The four simulator source files matched their Git blob IDs at the upstream pin. The archive procedure was exercised in a local Git fixture containing those files. Four subtests failed on the original for the expected reasons. Both test methods passed with the isolated [candidate](costfit-switch-mass-decay.patch). This is a controller-level test with synthetic outcomes and injected rates.

The existing [audit](audit_costfit_decay.py) also completed on both copies. Across five workloads totaling 219,024 accesses per policy, all five policies kept identical replay results except for final switch mass. No speedup or cache hit improvement was observed in those runs. Real traces, upstream CI and GPU tests remain unverified.

Keep the [residency candidate](../cache-wrapper-residency-fix/README.md) separate. Its mutable mapping alias could bypass inner eviction bookkeeping when prefetch operations mutate it. Test nested wrappers and victim removal before considering that change upstream.
