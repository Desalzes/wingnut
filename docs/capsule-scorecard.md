# Reproduce a capsule PR scorecard

Run from a trusted repository root on Linux x86_64 or aarch64 with kernel isolation and Python 3.11 or newer. Stop if any command fails.

## Record the comparison base

For a new PR targeting main, fetch the project's main branch. These examples assume `origin` points to Wingnut. If it points to your fork, use the project remote instead.

```bash
git fetch origin main
base=$(git rev-parse origin/main)
echo "$base"
```

To reproduce a specific CI run, use the full PR base SHA from that run and the checkout it tested. The branch point and today's main can differ from that base. If the PR base advances, update your branch and repeat the checks before reporting new scores. Use a trusted base commit. On revisions that load capsule-local referees, grading code from the base can run outside submission containment.

## Check the final candidate

Replace CAP-002 with the open capsule you changed. For CAP-001, omit the offset command and the two offset rows from your scorecard. CI still checks the other seeded capsules.

```bash
python3 -m wingnut_bench evaluate CAP-002
python3 -m wingnut_bench.holdout_gate --base-ref "$base" --offsets 1 77
python3 -m unittest discover -s tests
```

The paired command checks every seeded capsule. Require a zero exit status even if it prints favorable JSON rows. Unchanged submissions should report `MATCHES_BASELINE` on each offset. Copy only your target's rows.

[CAP-006 (#65)](https://github.com/Desalzes/wingnut/issues/65) remains closed until maintainers explicitly open it. If the paired gate includes CAP-006, its base must already contain both the registered `capsule.json` and `submission.py`. Keep the frozen fixture checks intact. A successful replay is a baseline check only.

| PR row | Reference | Required containment | Passing status for changed submission |
|---|---|---|---|
| Public | `champion_score` | `containment.enforced` is true | `VERIFIED_IMPROVEMENT` |
| Each applicable offset | `baseline_score` for that offset | `containment_enforced` is true | `VERIFIED_IMPROVEMENT` |

Copy `candidate_score`, `relative_improvement_pct` and `status` directly. The percentage is rounded for display. Check the status on each row for the 2% threshold. Public evaluation can exit successfully on a tie or marginal gain, even with `--strict`.

Include the base commit, method, dead ends and evidence tier in the [PR template](../.github/PULL_REQUEST_TEMPLATE.md). Mark missing results pending CI. Keep logs out of the submission commit. After committing, verify that the diff lists just your submission and the working tree is clean.

```bash
git diff --name-only "$base"...HEAD
git status --short
```

See the [worked CAP-003 example](worked-example-capsule-pr.md) for a sample table and error codes.
