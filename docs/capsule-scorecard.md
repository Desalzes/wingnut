# Reproduce a capsule PR scorecard

Run from the repository root on supported Linux with Python 3.11 or newer. Use the same base commit you branched from. If main advances, repeat against the new PR base before comparing your results with CI.

```bash
base=$(git rev-parse origin/main)
echo "$base"
python3 -m wingnut_bench evaluate CAP-002
python3 -m wingnut_bench.holdout_gate --base-ref "$base" --offsets 1 77
python3 -m unittest discover -s tests
```

Replace CAP-002 with your capsule ID. Run the offset comparison on the final candidate. It always prints both CAP-002 and CAP-003. Copy only your capsule's rows. CAP-001 has an algebraic check, so omit the offset command and the two offset rows for that submission.

| PR row | Reference | Required containment | Passing status for changed submission |
|---|---|---|---|
| Public | `champion_score` | `containment.enforced` is true | `VERIFIED_IMPROVEMENT` |
| Each applicable offset | `baseline_score` for that offset | `containment_enforced` is true | `VERIFIED_IMPROVEMENT` |

Copy `candidate_score`, `relative_improvement_pct` and `status` directly. The gain is rounded for display. Use the status to check the 2% threshold on each row individually. A successful public command alone can mean a tie or a marginal gain. An unchanged submission should report `MATCHES_CHAMPION_BASELINE` publicly and `MATCHES_BASELINE` on each applicable offset.

Include the base commit and explain the method, dead ends, evidence tier and how you checked any AI-assisted work. Mark missing results pending CI. Keep logs out of the submission commit. After committing, verify that the diff lists just your submission and the working tree is clean.

```bash
git diff --name-only "$base"...HEAD
git status --short
```

See the [worked CAP-003 example](worked-example-capsule-pr.md) for a sample table and error codes.
