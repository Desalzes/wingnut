# The referee interface

A capsule is a folder. Everything needed to pose the problem and grade an answer is inside it:

```
capsules/CAP-xxx/
  capsule.json    metadata, metric, champion score
  submission.py   the one file a contributor edits
  referee.py      the grader for this capsule (maintainer-owned)
```

The runner discovers a capsule from its folder. To try one locally, put these
three files in a trusted checkout. To register one for competition, first
agree on the grader, fixtures, baseline and any paired checks with a maintainer.
CI requires a separate change for the submission. The inventory tests and
holdout gate also need to cover the new capsule before it opens.

## What `referee.py` defines

| Name | Runs | Does |
| :--- | :--- | :--- |
| `INTERACTIVE` | | `True` only when the simulator must call the submission over and over (CAP-002). |
| `REQUIRES_ISOLATION` | | Optional. `True` refuses the `WINGNUT_UNSAFE_NO_SANDBOX=1` escape hatch for this capsule. |
| `prepare(meta, seed_base) -> dict` | trusted parent | Builds the instance for this seed (can be `{}`). Must be JSON-safe: it is sent to the worker. |
| `run(module, instance) -> dict` | inside the sandboxed worker | Calls the submission and returns **plain data** (ints, strings, lists, floats). If `INTERACTIVE`, it runs the whole simulation and returns the final result. |
| `score(instance, output) -> dict` | trusted parent | Verifies and prices the plain data. Not defined for interactive referees. |

The result carries `primary_metric_name`, `score`, `lower_is_better` and `details`. Raise `ValueError` for a wrong answer and `TimeoutError` for an over-budget call.

## Trust

- Use a trusted checkout for `--root` and a reviewed commit for `--base-ref`.
  The parent imports `referee.py` to prepare and score a problem. The worker
  imports it before installing the kernel filter. This applies to leaderboard
  rendering and to any referee loaded from the comparison base.
- To check someone else's submission, copy only their `submission.py` into a
  clean worktree from the reviewed base. Keep isolation enabled and check
  `containment.enforced`. The kernel filter protects the submission step.
- The gate resolves the base once and records that Git object ID on every
  row. Save the ID with the scores so a later branch update cannot change
  the meaning of a comparison.
- For a base with the legacy inline graders, no referee loader and no
  capsule referees, the gate reports the fallback on stderr and uses the
  checkout's referee on both sides. A missing referee in a migrated base
  stops the comparison. Check a migration by comparing the old and new
  evaluators directly, including their rejection of invalid outputs.
- Keep the code that judges an answer in `score`, which runs outside the sandbox on plain data. Put in `run` only what must touch the submission.
- `referee.py` is trusted code, like `wingnut_bench/`. A submission PR may not change it (CI refuses a PR that edits a `submission.py` and any other file), and CODEOWNERS names the maintainer for it. Whoever can edit a referee can award themselves any score, so changes to one need the maintainer's review.
