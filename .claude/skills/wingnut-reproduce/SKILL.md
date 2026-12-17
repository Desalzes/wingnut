---
name: wingnut-reproduce
description: Independently re-score a Wingnut claim, either a capsule PR's submission or a champion score in capsule.json, on the public seed and fresh holdout offsets, and report whether it reproduces. Use when asked to "check this PR's score", "reproduce CAP-00N", "does this champion hold up", or to review someone else's submission.
---

# Reproduce a claim

The goal is a yes or no with numbers, not a review of style. Work read-only: do not push, comment or edit `capsule.json` without the user's go-ahead.

1. Get the code under test without touching your own work: `git worktree add ../wingnut-repro <ref>`, where `<ref>` is the PR head (`gh pr checkout <N>` inside the worktree) or `origin/main` for a champion check. Run everything below from that worktree.
2. Record the environment: `python3 --version`, the commit hash, and for synthesis-based capsules the tool versions (`yosys -V`). Many disagreements are version drift, and the report must say which.
3. Score it:
   - `python3 -m wingnut_bench evaluate <CAP-ID>` (offset 0, the public seed)
   - `--holdout-offset 1`, `--holdout-offset 77`, and one offset nobody has used, for example 9001.
   - For a PR: `python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77 9001`.
4. Compare with the claim (PR description or `champion_score`). A claim reproduces if the numbers match exactly for exhaustive capsules (CAP-001, CAP-003) and within the stated tolerance for seeded ones.
5. Run one negative control where it is cheap: break the submission in a small way (flip an operation, drop a term) and confirm the verifier rejects it. A verifier that accepts a broken submission makes every score meaningless.

## Report

One table: claimed versus measured at each offset, with environment. Then a verdict: reproduces, reproduces with a different margin (give it), or does not reproduce (give the cause if found). If it does not reproduce, offer to open an issue with the table; do not open it unasked. Remove the worktree when done (`git worktree remove ../wingnut-repro`).
