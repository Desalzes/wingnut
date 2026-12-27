# Worked example for a CAP-003 submission

CAP-003 asks for a small, shallow network of four-input lookup tables (LUT4s) implementing six Boolean outputs over 16 inputs. This example uses a measured baseline to show what belongs on the [scorecard](capsule-scorecard.md).

## 1. Pick or open an issue

Suppose you want to share more subexpressions between outputs. Check existing issues first. An optional issue or comment can help avoid duplicate work. Name the capsule, describe your idea and explain how you would test it.

## 2. Branch and record the starting score

Use a trusted checkout on Linux x86_64 or aarch64 with kernel isolation and Python 3.11 or newer. These commands assume `origin` is the project remote. Use the upstream remote for the base if you work from a fork. Stop on any command failure.

```bash
git fetch origin refs/heads/main
base=$(git rev-parse --verify 'FETCH_HEAD^{commit}')
git switch -c feat/cap-003-yourhandle "$base"
echo "$base"
python3 -m wingnut_bench evaluate CAP-003
```

At `f1a46c8`, the public evaluation reported 41 LUT4s at depth 3 in `evaluation.details`. The score is `lut4_count * (10 + depth)` = 41 × 13 = 533. Lower is better. A 2% public improvement requires 522.34 or less. For illustration, removing one LUT at the same depth would give 40 × 13 = 520. That calculation alone tells us nothing about other instances.

## 3. Read the paired results

The gate compares CAP-003 and the other [listed capsules](capsule-scorecard.md#check-the-paired-rows) with the PR base on each published offset. Use these instances for verification only. Do not tune to them.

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

Keep a change only if the score improved and `exhaustive_65536_vectors_verified` is still `true`. Record unsuccessful ideas for the PR.

When scoring fails, look for the error code in the diagnostic.

| Code | What to check |
| --- | --- |
| `E_SANDBOX_VIOLATION` | Look for a disallowed import, built-in reference, dunder attribute, excess lines or a forbidden operation during execution. The limit is 250 non-empty, non-comment lines. |
| `E_VERIFICATION_FAILED` | Inspect the returned structure, wire indices and truth tables. The worker also uses this code for `ValueError` raised by the submission. |
| `E_TIMEOUT` | Check the 5.0 second synthesis budget and the worker's time limit. |
| `E_RESOURCE_LIMIT` | Check memory use and recursion depth. A worker segmentation fault also maps to this code. |
| `E_SUBMISSION_ERROR` | Inspect the remaining exceptions reported by the worker. |
| `E_WORKER_CRASH` | Check the failure diagnostic and host requirements. |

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
