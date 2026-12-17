---
name: wingnut-submit
description: Package a verified Wingnut capsule improvement as a pull request. Checks the gain, that only submission.py changed, and the holdout seeds, then opens the PR with the score table. Use after the capsule loop reaches VERIFIED_IMPROVEMENT, or when asked to "submit", "open the PR" or "send this in" for a capsule.
---

# Submit a capsule improvement

Rules come from `AGENTS.md` and `CONTRIBUTING.md`. Opening a PR is a public action: show the user the title and body and get a yes before pushing.

## Checks (all must pass; stop and report the first that fails)

1. Branch is `feat/cap-NNN-<handle>` and is based on current main: `git fetch origin && git merge-base --is-ancestor origin/main HEAD`. If not, rebase onto `origin/main` and re-run everything below.
2. Only the submission changed: `git diff --name-only origin/main...HEAD` lists exactly `capsules/CAP-NNN/submission.py`. CI rejects anything else in a capsule PR.
3. `python3 -m wingnut_bench evaluate CAP-NNN` reports `status: VERIFIED_IMPROVEMENT`.
4. Holdout robustness: `python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77` passes.
5. `python3 -m unittest discover -s tests` passes and `python3 -m wingnut_bench evaluate --all --strict` exits 0.

## The pull request

Squash the local iteration commits into one if the user agrees. Title: `CAP-NNN: <one-line method>, <old> -> <new> (<pct>%)`.

Body, in this order:

- **Method**: what changed in plain words, and any prior art it builds on (CONTRIBUTING.md asks for this).
- **Scores**: a table of champion and candidate at offsets 0, 1 and 77 with relative gain.
- **Evidence tier**: `SOFTWARE_TRACE_SIM` or `ANALYTICAL_MODEL`; no hardware claims.
- **Dead ends**: approaches tried and dropped, with their scores.
- **AI assistance**: which parts were AI-assisted and how they were verified (CONTRIBUTING.md section 3).

Then `git push -u origin HEAD` and `gh pr create` (from a fork if the user has no write access). Report the PR link and the first CI result. Do not edit `capsule.json` to record the new champion: maintainers do that after merge.
