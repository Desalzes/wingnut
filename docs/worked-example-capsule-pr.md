# Worked example for a CAP-003 submission

CAP-003 asks for a small, shallow network of four-input lookup tables (LUT4s) implementing six Boolean outputs over 16 inputs. This example uses a measured baseline to show what belongs on the [scorecard](capsule-scorecard.md).

## 1. Pick or open an issue

Say you think the generic synthesis path can share more sub-terms between outputs. Open an issue (or comment on an existing one) with one paragraph: which capsule, the idea, and how you will know it worked. A maintainer replies within two days. For a capsule change this is optional, but it stops two people doing the same work.

## 2. Branch and record the starting score

Use a trusted checkout on Linux x86_64 or aarch64 with kernel isolation and Python 3.11 or newer. These commands assume `origin` is the project remote. Use the upstream remote for the base if you work from a fork. Stop on any command failure.

```bash
git fetch origin main
git switch -c feat/cap-003-yourhandle origin/main
base=$(git rev-parse origin/main)
echo "$base"
python3 -m wingnut_bench evaluate CAP-003
```

At `f1a46c8`, the public evaluation reported 41 LUT4s at depth 3 in `evaluation.details`. The score is `lut4_count * (10 + depth)` = 41 × 13 = 533. Lower is better. A 2% public improvement requires 522.34 or less. For illustration, removing one LUT at the same depth would give 40 × 13 = 520. That calculation alone tells us nothing about other instances.

## 3. Read the paired results

The gate compares each seeded submission with the same base on each published offset. Here is the baseline check. Use these instances for verification only. Do not tune to them.

```bash
python3 -m wingnut_bench.holdout_gate --base-ref "$base" --offsets 1 77
```

The following [PR template](../.github/PULL_REQUEST_TEMPLATE.md) rows come from running the unchanged submission against itself. These matches are expected on a clean branch and do not qualify for a PR.

**Capsule ID and base commit** · CAP-003 at `f1a46c80e95806fc484d89f9fd4ff0c0ccc3cb61`

| Offset | Reference | Candidate | Gain (%) | Status |
|---|---|---|---|---|
| 0 (public champion) | 533.0 | 533.0 | 0.0 | `MATCHES_CHAMPION_BASELINE` |
| 1 (PR base) | 546.0 | 546.0 | 0.0 | `MATCHES_BASELINE` |
| 77 (PR base) | 533.0 | 533.0 | 0.0 | `MATCHES_BASELINE` |

## 4. Iterate

Edit only `capsules/CAP-003/submission.py`. Try one idea at a time and re-score the public instance.

```bash
python3 -m wingnut_bench evaluate CAP-003
```

Keep a change only if the score improved and `exhaustive_65536_vectors_verified` is still `true`. Write down what did not work; it goes in the PR.

When scoring fails, look for the error code in the diagnostic.

- `E_SANDBOX_VIOLATION`: the submission tried something it may not, which is different from a wrong answer. The static check says which rule: `Disallowed import` (only `__future__`, `bisect`, `collections`, `dataclasses`, `functools`, `heapq`, `itertools`, `math` and `typing` are allowed), `Disallowed builtin reference` (`open`, `eval`, `exec` and similar, even without calling them), `Disallowed dunder attribute`, or `LOC limit exceeded` (more than 250 non-empty, non-comment lines). If the check passes but the worker is killed for a forbidden system call (opening a file, starting a program, using the network), the message says so.
- `E_VERIFICATION_FAILED`: the code ran and the verifier rejected the answer, for example a wrong truth table or a bad wire index.
- `E_TIMEOUT`: it exceeded the 5.0 s budget, or the worker hit its hard time limit.
- `E_RESOURCE_LIMIT`: it ran out of memory. `E_SUBMISSION_ERROR`: your own code raised an exception.
- `E_WORKER_CRASH`: the worker could not start or complete the run. Check the diagnostic and host requirements.

Every result also has a `containment` block. Before you report a score, check that `containment.enforced` is `true`. Scores marked `UNSANDBOXED_` are unverified. The full static rule list is at the top of `wingnut_bench/sandbox_guard.py`.

## 5. Check the final candidate

If main advanced, update your branch and refresh `base` as described in the [scorecard guide](capsule-scorecard.md). Use the same shell for the checks.

```bash
python3 -m wingnut_bench evaluate CAP-003
python3 -m wingnut_bench.holdout_gate --base-ref "$base" --offsets 1 77
python3 -m unittest discover -s tests
python3 -m wingnut_registry verify --root .
python3 -m wingnut_bench evaluate --all --strict
git status --short
git diff --name-only "$base"
```

Require a successful gate exit and `VERIFIED_IMPROVEMENT` on the public CAP-003 result and both CAP-003 offset rows. Each must improve by at least 2% under containment. Unchanged entries must match on each offset. Even a successful strict check alone cannot certify a new record.

## 6. Prepare the PR

Commit only `capsules/CAP-003/submission.py` after the checks pass. Confirm that the branch diff lists that one file and the working tree is clean.

```bash
git diff --name-only "$base"...HEAD
git status --short
```

Open the PR against main. Fill in the template with your actual base SHA, method, dead ends and measured rows. Include the evidence tier, commands and any missing checks. Maintainers handle the champion score and ledger after review.
