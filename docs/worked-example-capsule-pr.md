# Worked example: a CAP-003 improvement, from issue to merged PR

This walks one typical change end to end. The capsule is `CAP-003`: synthesize a 6-output Boolean function of 16 inputs as a network of 4-input lookup tables (LUT4s), as small and shallow as possible. The baseline numbers below are real output from main; the "after" numbers are an illustration of what a passing change looks like.

## 1. Pick or open an issue

Say you think the generic synthesis path can share more sub-terms between outputs. Open an issue (or comment on an existing one) with one paragraph: which capsule, the idea, and how you will know it worked. A maintainer replies within two days. For a capsule change this is optional, but it stops two people doing the same work.

## 2. Branch and record the starting score

```bash
git switch -c feat/cap-003-yourhandle origin/main
python3 -m wingnut_bench evaluate CAP-003
```

Main gives:

```json
"champion_score": 559.0,
"candidate_score": 559.0,
"status": "MATCHES_CHAMPION_BASELINE",
"details": { "lut4_count": 43, "critical_path_lut_depth": 3, "exhaustive_65536_vectors_verified": true }
```

The score is `lut4_count * (10 + depth)` = 43 x 13 = 559, lower is better. Merging needs at least 2% better, so 547.8 or less. Removing one LUT at the same depth gives 42 x 13 = 546, a 2.3% gain, which clears it.

## 3. Record the holdout baseline too

CI does not only score the public instance. It re-scores your submission and main's on hidden variants of the problem (seed offsets 1 and 77) and requires your version to be at least 2% better on **every** one. Run it before you start, so you know the numbers to beat:

```bash
python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77
```

On main, CAP-003 scores 741 at offset 1 and 728 at offset 77. Those are higher than 559 because the current submission carries a plan derived offline for the public instance; on any other instance that plan does not match and the code falls back to a generic synthesizer. So:

- a change that only edits the hard-coded plan improves offset 0 and leaves 1 and 77 unchanged, and **CI fails it**;
- a change to the generic path is what moves all three.

This is the most common reason a first capsule PR fails.

## 4. Iterate

Edit only `capsules/CAP-003/submission.py`. One hypothesis per iteration, then re-score:

```bash
python3 -m wingnut_bench evaluate CAP-003
```

Keep a change only if the score improved and `exhaustive_65536_vectors_verified` is still `true`. Write down what did not work; it goes in the PR.

If the run fails with `SandboxViolationError`, the message says why: `Disallowed import` means a module outside the allowed list (`math`, `typing`, `collections`, `dataclasses`, `itertools`, `functools`, `heapq`, `bisect`); `Disallowed builtin call` means `open`, `eval`, `exec` or similar; `LOC limit exceeded` means more than 250 non-empty, non-comment lines. The full list is at the top of `wingnut_bench/sandbox_guard.py`.

## 5. Check what CI will check

```bash
python3 -m wingnut_bench evaluate CAP-003
python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77
python3 -m unittest discover -s tests
git diff --name-only origin/main...HEAD
```

You want `VERIFIED_IMPROVEMENT` from the first two, no test failures, and exactly one changed file: `capsules/CAP-003/submission.py`. Any other changed file makes CI refuse the PR, including `capsule.json`. Maintainers update the champion score after merge.

## 6. Open the PR

```bash
git add capsules/CAP-003/submission.py
git commit -m "feat(cap-003): share XOR subsums across outputs in the generic path"
git push -u origin feat/cap-003-yourhandle
gh pr create --fill
```

The PR template asks for this; an example of a filled-in body:

> **Method.** The generic fallback now builds each 4-input XOR of shared monomials once and fans it out, instead of once per output.
>
> | Offset | main | this PR | gain |
> |---|---|---|---|
> | 0 (public) | 559 | 546 | 2.3% |
> | 1 | 741 | 702 | 5.3% |
> | 77 | 728 | 689 | 5.4% |
>
> **Evidence tier.** `SOFTWARE_TRACE_SIM`: exhaustive truth-table check over all 65,536 inputs.
>
> **Dead ends.** Greedy packing by monomial frequency made depth 4 on offset 77.
>
> **AI assistance.** The packing search was written with a coding agent; every candidate was checked by `wingnut_bench evaluate`.

## 7. Review and merge

A first-time contributor's CI run waits for a maintainer to approve it; that is a GitHub safety setting. Expect a reply within two days. Small asks are normal: a missing offset in the table, a dead end to spell out. Once `deterministic-gate` is green, a maintainer merges it and records the new champion in `capsule.json` and the ledger.
