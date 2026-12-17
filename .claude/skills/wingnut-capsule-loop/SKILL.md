---
name: wingnut-capsule-loop
description: Work on a Wingnut challenge capsule (CAP-001, CAP-002, CAP-003). Edit only that capsule's submission.py, evaluate after every change, and stop at a verified 2% gain over the champion or when the budget runs out. Use when asked to "work on CAP-00N", "beat the champion", "improve the submission", or to spend spare tokens on a capsule.
---

# Capsule improvement loop

`AGENTS.md` at the repository root is the source of truth for the rules. Read it first; this skill only adds the working order.

## Setup

1. Read `AGENTS.md`, `capsules/<CAP-ID>/capsule.json` (the formula, `champion_score`, `lower_is_better`, `max_nonempty_lines`) and the current `capsules/<CAP-ID>/submission.py`.
2. Branch from an up-to-date main: `git switch -c feat/<cap-id-lowercase>-<handle> origin/main`, for example `feat/cap-001-alice`. On a `feat/cap-NNN-*` branch the repo's Claude Code hook refuses edits to any repo file except `capsules/CAP-NNN/submission.py`.
3. Record the starting point: `python3 -m wingnut_bench evaluate <CAP-ID>`. Note `candidate_score` and `status`.
4. Agree on a budget with the user (iterations or time) if they have not given one.

## Each iteration

1. Form one hypothesis in a sentence: what changes and why it should lower (or raise) the score.
2. Edit only `capsules/<CAP-ID>/submission.py`. Allowed imports: `math`, `typing`, `collections`, `dataclasses`, `itertools`, `functools`, `heapq`, `bisect`. No I/O, reflection, randomness without a fixed seed, or wall-clock branching. The hook reports sandbox violations right after the edit.
3. Run `python3 -m wingnut_bench evaluate <CAP-ID>` and read `status`, `candidate_score`, `relative_improvement_pct`.
4. Keep the change if the score improved and stays exact; otherwise revert it (`git checkout -- capsules/<CAP-ID>/submission.py`) and log it as a dead end.
5. Commit kept changes locally with the score in the message, so any step can be undone.

Keep a short log outside the repository (or in the conversation) of what was tried and the score each time. A dead end is a result: say what failed, so the next person does not retry it.

## Stop when

- `status` is `VERIFIED_IMPROVEMENT` (at least 2.0% better than `champion_score`). Then check robustness before calling it done:
  - CAP-002 and CAP-003 use seeded instances: run `python3 -m wingnut_bench evaluate <CAP-ID> --holdout-offset 1` and `--holdout-offset 77`, then `python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77`, which is what CI runs. A gain that only holds at offset 0 is memorization.
  - Run `python3 -m unittest discover -s tests` once.
  - Then hand over to the `wingnut-submit` skill.
- The budget is spent. Report the best score reached, the gap to the 2% bar, and the dead ends.
- A result looks too good (for example a large jump from a small change). Stop and check exactness first; never loosen a check to make a score pass.

## Never

- Edit `wingnut_bench/`, `capsule.json`, `tests/`, `experiments/` or `results/` in a capsule PR. A verifier bug is reported as an issue or a separate PR.
- Hardcode answers to the public seeds.
- Claim a hardware speed, area or power figure from these scores. They are model scores; state the evidence tier (`SOFTWARE_TRACE_SIM` or `ANALYTICAL_MODEL`).
