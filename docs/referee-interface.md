# The referee interface

A capsule is a folder. Everything needed to pose the problem and grade an answer is inside it:

```
capsules/CAP-xxx/
  capsule.json    metadata, metric, champion score
  submission.py   the one file a contributor edits
  referee.py      the grader for this capsule (maintainer-owned)
```

`wingnut_bench/runner.py` knows nothing about any one capsule. To add a capsule, add a folder with these three files; no edit to `wingnut_bench/` is needed.

## What `referee.py` defines

| Name | Runs | Does |
| :--- | :--- | :--- |
| `INTERACTIVE` | | `True` only when the simulator must call the submission over and over (CAP-002). |
| `prepare(meta, seed_base) -> dict` | trusted parent | Builds the instance for this seed (can be `{}`). Must be JSON-safe: it is sent to the worker. |
| `run(module, instance) -> dict` | inside the sandboxed worker | Calls the submission and returns **plain data** (ints, strings, lists, floats). If `INTERACTIVE`, it runs the whole simulation and returns the final result. |
| `score(instance, output) -> dict` | trusted parent | Verifies and prices the plain data. Not defined for interactive referees. |

The result carries `primary_metric_name`, `score`, `lower_is_better` and `details`. Raise `ValueError` for a wrong answer and `TimeoutError` for an over-budget call.

## Trust

- The submission only ever runs in the isolated worker (`_worker.py`, kernel syscall filter, restricted builtins). The worker loads `referee.py` before the filter is installed, then calls `run`.
- Keep the code that judges an answer in `score`, which runs outside the sandbox on plain data. Put in `run` only what must touch the submission.
- `referee.py` is trusted code, like `wingnut_bench/`. A submission PR may not change it (CI refuses a PR that edits a `submission.py` and any other file), and CODEOWNERS names the maintainer for it. Whoever can edit a referee can award themselves any score, so changes to one need the maintainer's review.
