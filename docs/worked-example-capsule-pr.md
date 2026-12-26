# Worked example: a CAP-003 improvement, from issue to merged PR

This walks one typical change end to end. The capsule is `CAP-003`: synthesize a 6-output Boolean function of 16 inputs as a network of 4-input lookup tables (LUT4s), as small and shallow as possible. The baseline numbers below are real output from main (commit `aad7b59`); the "after" numbers are arithmetic for one fewer LUT4 at depth 3, an illustration of what a passing change looks like, not a measured result.

## 1. Pick or open an issue

Say you think the generic synthesis path can share more sub-terms between outputs. Open an issue (or comment on an existing one) with one paragraph: which capsule, the idea, and how you will know it worked. A maintainer replies within two days. For a capsule change this is optional, but it stops two people doing the same work.

## 2. Branch and record the starting score

```bash
git switch -c feat/cap-003-yourhandle origin/main
python3 -m wingnut_bench evaluate CAP-003
```

Main gives:

```json
"champion_score": 533.0,
"candidate_score": 533.0,
"status": "MATCHES_CHAMPION_BASELINE",
"details": { "lut4_count": 41, "critical_path_lut_depth": 3, "exhaustive_65536_vectors_verified": true }
```

The score is `lut4_count * (10 + depth)` = 41 x 13 = 533, lower is better. Merging needs at least 2% better, so 522.34 or less. Removing one LUT at the same depth gives 40 x 13 = 520, a 2.4% gain, which clears it.

## 3. Record the holdout baseline too

CI does not only score the public instance (offset 0). `wingnut_bench.holdout_gate` also scores your submission and main's on two more instances of the same problem family, made by adding the seed offsets 1 and 77 to the public seed, and requires your version to be at least 2% better on **every** one. The offsets are not secret: they are printed in the command below and in `.github/workflows/verify-capsules.yml`. What you cannot do is tune to them by hand, because the instances differ from the public one. Run it before you start, so you know the numbers to beat:

```bash
python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77
```

On main, CAP-003 scores 546 at offset 1 (42 LUT4) and 533 at offset 77 (41 LUT4), against 533 on the public instance. The current submission has no instance-specific tables: it synthesizes whatever ANF system it is given, with a seeded, bounded search, so its result varies a little from instance to instance. So:

- a change that only helps the public instance (for example by special-casing its structure or tuning a search seed to it) improves offset 0 and leaves 1 and 77 unchanged, and **CI fails it**, because the gate requires at least 2% on both offsets;
- one LUT4 at depth 3 is 13 points, about 2.4%, so a real general improvement has to remove a LUT4 on each of the three instances.

This is the most common reason a first capsule PR fails.

## 4. Iterate

Edit only `capsules/CAP-003/submission.py`. One hypothesis per iteration, then re-score:

```bash
python3 -m wingnut_bench evaluate CAP-003
```

Keep a change only if the score improved and `exhaustive_65536_vectors_verified` is still `true`. Write down what did not work; it goes in the PR.

If the run fails, the error starts with a code that says what kind of failure it is, and the codes are not interchangeable:

- `E_SANDBOX_VIOLATION`: the submission tried something it may not, which is different from a wrong answer. The static check says which rule: `Disallowed import` (only `__future__`, `bisect`, `collections`, `dataclasses`, `functools`, `heapq`, `itertools`, `math` and `typing` are allowed), `Disallowed builtin reference` (`open`, `eval`, `exec` and similar, even without calling them), `Disallowed dunder attribute`, or `LOC limit exceeded` (more than 250 non-empty, non-comment lines). If the check passes but the worker is killed for a forbidden system call (opening a file, starting a program, using the network), the message says so.
- `E_VERIFICATION_FAILED`: the code ran and the verifier rejected the answer, for example a wrong truth table or a bad wire index.
- `E_TIMEOUT`: it exceeded the 5.0 s budget, or the worker hit its hard time limit.
- `E_RESOURCE_LIMIT`: it ran out of memory. `E_SUBMISSION_ERROR`: your own code raised an exception.
- `E_WORKER_CRASH`: the scorer could not run the submission at all, which is not a fault in your code. Scoring runs only on Linux x86_64 or aarch64; see the README quickstart.

Every result also has a `containment` block. Before you report a score, check that `containment.enforced` is `true`; a status starting `UNSANDBOXED_` is not a verified result. The full static rule list is at the top of `wingnut_bench/sandbox_guard.py`.

## 5. Check what CI will check

```bash
python3 -m wingnut_bench evaluate CAP-003
python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77
python3 -m unittest discover -s tests
git status --short
git diff --name-only origin/main
```

Look for `VERIFIED_IMPROVEMENT` on the public CAP-003 result and both CAP-003 offset rows. Unchanged CAP-002 should show `MATCHES_BASELINE`. Check for zero test failures and exactly one changed file, including uncommitted work: `capsules/CAP-003/submission.py`. Any other changed file makes CI refuse the PR, including `capsule.json`. Maintainers update the champion score after merge.

## 6. Open the PR

```bash
git add capsules/CAP-003/submission.py
git commit -m "feat(cap-003): share XOR subsums across outputs in the generic path"
git diff --name-only origin/main...HEAD
git status --short
# Continue only if the diff lists the one submission and status is clean.
git push -u origin feat/cap-003-yourhandle
gh pr create --fill
```

The PR template asks for this; an example of a filled-in body:

> **Method.** The generic fallback now builds each 4-input XOR of shared monomials once and fans it out, instead of once per output.
>
> | Offset | main | this PR | gain |
> |---|---|---|---|
> | 0 (public) | 533 | 520 | 2.4% |
> | 1 | 546 | 533 | 2.4% |
> | 77 | 533 | 520 | 2.4% |
>
> **Evidence tier.** `SOFTWARE_TRACE_SIM`: exhaustive truth-table check over all 65,536 inputs.
>
> **Dead ends.** Greedy packing by monomial frequency made depth 4 on offset 77.
>
> **AI assistance.** The packing search was written with a coding agent; every candidate was checked by `wingnut_bench evaluate`.

## 7. Review and merge

A first-time contributor's CI run waits for a maintainer to approve it; that is a GitHub safety setting. Expect a reply within two days. Small asks are normal: a missing offset in the table, a dead end to spell out. Once `deterministic-gate` is green, a maintainer merges it and records the new champion in `capsule.json` and the ledger.
