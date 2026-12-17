# Security policy

## Reporting a vulnerability

Report suspected vulnerabilities privately through GitHub's
**Security -> Report a vulnerability** form on this repository (private
vulnerability reporting is enabled). Please do not open a public issue for a
sandbox escape or a scoring bypass before it is fixed.

Include the capsule, the exact `submission.py` (or verifier input) that
triggers the problem, the command you ran, and what you expected.

## What counts

The capsule evaluator runs untrusted contributor code, so the following are in
scope:

- Escaping the capsule sandbox: reaching files, the network, subprocesses or
  the evaluator's own state from a `submission.py`, past the static guard
  (`wingnut_bench/sandbox_guard.py`) or the isolated worker
  (`wingnut_bench/_worker.py`).
- Making a submission score better than it is: forging the worker's result,
  passing a non-equivalent circuit, or reading holdout seeds.
- Bypassing the CI gates that keep verifier code and capsule submissions in
  separate pull requests.

## How submissions are isolated

1. A static AST check refuses disallowed imports, banned builtins (including
   aliases), dunder attributes and frame or code introspection.
2. The submission then runs in a separate `python3 -I -B` process with a
   5-second wall-clock kill, `RLIMIT_CPU`, a 512 MiB address-space limit where
   the OS supports it, a 0-byte file-size limit and restricted builtins.
3. For CAP-001 and CAP-003 the worker only returns plain integers; all
   verification runs in the parent process.

Failures carry a stable code (`E_SANDBOX_VIOLATION`, `E_TIMEOUT`,
`E_RESOURCE_LIMIT`, `E_VERIFICATION_FAILED`, `E_SUBMISSION_ERROR`,
`E_WORKER_CRASH`).

## Supported versions

Only `main` is supported.
