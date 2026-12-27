# Reproduce a capsule PR scorecard

Run from a trusted repository root on Linux x86_64 or aarch64 with kernel isolation and Python 3.11 or newer. Stop if any command fails.

## Record the comparison base

For a new PR targeting main, fetch the project's main branch. These examples assume `origin` points to Wingnut. If it points to your fork, use the project remote instead.

```bash
git fetch origin refs/heads/main
base=$(git rev-parse --verify 'FETCH_HEAD^{commit}')
echo "$base"
```

To reproduce a specific CI run, use the full PR base SHA from that run and the checkout it tested. The branch point and today's main can differ from that base. If the PR base advances, update your branch and repeat the checks before reporting new scores. Use a trusted base commit. On revisions that load capsule-local referees, grading code from the base can run outside submission containment.

## Check the final candidate

Replace CAP-002 with the open capsule you changed. For CAP-001, omit the offset command and the two offset rows from your scorecard. CI still runs the paired gate for the other capsules.

```bash
python3 -m wingnut_bench evaluate CAP-002
python3 -m wingnut_bench.holdout_gate --base-ref "$base" --offsets 1 77
python3 -m unittest discover -s tests
```

## Check the paired rows

The [paired gate](../wingnut_bench/holdout_gate.py) selects its own comparison list. At offsets 1 and 77, expect two rows per listed capsule. Require a zero exit status even if the command prints favorable rows.

| CAP-006 stage in the checkout | Capsules compared with the PR base | Total rows |
|---|---|---:|
| Absent, fixture only or source staged | CAP-002, CAP-003 | 4 |
| Registered for public evaluation, pairing pending | CAP-002, CAP-003 | 4 |
| Included in the paired gate | CAP-002, CAP-003, CAP-006 | 6 |

Registration makes CAP-006 visible to `evaluate --all`. A test comparing the greedy source to a fixture in the same checkout cannot establish a comparison against the PR base. Once pairing is enabled, stop if either CAP-006 row is missing.

[CAP-006 (#65)](https://github.com/Desalzes/wingnut/issues/65) remains closed until maintainers explicitly open it. Its paired comparison requires a base containing both the registered `capsule.json` and `submission.py`. If the base uses capsule-local referees, check for its `referee.py` too. Keep the frozen fixture checks intact.

## Fill in the scorecard

Unchanged submissions should report `MATCHES_BASELINE` at each offset. Copy only your target's rows.

| PR row | Reference | Required containment | Passing status for changed submission |
|---|---|---|---|
| Public | `champion_score` | `containment.enforced` is true | `VERIFIED_IMPROVEMENT` |
| Each applicable offset | `baseline_score` for that offset | `containment_enforced` is true | `VERIFIED_IMPROVEMENT` |

Copy `candidate_score`, `relative_improvement_pct` and `status` directly. The percentage is rounded for display. Check the status on each row for the 2% threshold. Public evaluation can exit successfully on a tie or marginal gain, even with `--strict`.

For a local check of changed CAP-001, CAP-002 and CAP-003 working files, run the following from the same trusted root with the full reviewed base SHA above.

```bash
python3 -m wingnut_bench.public_check --base-ref "$base"
```

The check reads the current files, including unstaged edits. A changed source requires the same metadata as the base and a contained `VERIFIED_IMPROVEMENT` against its public champion. The reported digest must match the bytes scored. The current scorer and any current referees must be trusted. No source from the base is executed by this command.

**A zero exit alone does not establish a win.** Identical source bytes return `UNCHANGED` without evaluation, even if metadata changed. Check your own row. A public win compares against the metadata champion, which can differ from the score of the base submission. This optional check does not run the paired gate, validate a PR's file list, check closed capsules or grant eligibility to merge.

Include the base commit, method, dead ends and evidence tier in the [PR template](../.github/PULL_REQUEST_TEMPLATE.md). Mark missing results pending CI. Keep logs out of the submission commit. After committing, verify that the diff lists just your submission and the working tree is clean.

```bash
git diff --name-only "$base"...HEAD
git status --short
```

See the [worked CAP-003 example](worked-example-capsule-pr.md) for a sample table and error codes.
