"""Stable error codes for capsule evaluation failures.

Every rejected submission fails with one `CapsuleEvaluationError` carrying a
machine-readable `code`, so CI, the holdout gate and contributors can tell a
sandbox escape from a timeout from an ordinary wrong answer.
"""

from __future__ import annotations

E_SANDBOX_VIOLATION = "E_SANDBOX_VIOLATION"
E_TIMEOUT = "E_TIMEOUT"
E_RESOURCE_LIMIT = "E_RESOURCE_LIMIT"
E_VERIFICATION_FAILED = "E_VERIFICATION_FAILED"
E_SUBMISSION_ERROR = "E_SUBMISSION_ERROR"
E_WORKER_CRASH = "E_WORKER_CRASH"

ERROR_CODES = (
    E_SANDBOX_VIOLATION,
    E_TIMEOUT,
    E_RESOURCE_LIMIT,
    E_VERIFICATION_FAILED,
    E_SUBMISSION_ERROR,
    E_WORKER_CRASH,
)


class CapsuleEvaluationError(RuntimeError):
    """A submission was rejected; `code` is one of ERROR_CODES."""

    def __init__(self, code: str, message: str) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"unknown evaluation error code {code!r}")
        super().__init__(f"{code}: {message}")
        self.code = code
        self.detail = message
