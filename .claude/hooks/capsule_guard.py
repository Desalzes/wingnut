#!/usr/bin/env python3
"""Optional Claude Code hooks for Wingnut capsule work.

`pre`  (PreToolUse on Edit/Write/NotebookEdit): on a capsule branch
       (`feat/cap-NNN-*`) or with WINGNUT_GUARD=capsule, refuse edits to any
       file inside the repository other than capsules/CAP-NNN/submission.py.
       This mirrors the CI rule that a capsule PR may change only that file.
       WINGNUT_GUARD=off disables the guard.
`post` (PostToolUse on Edit/Write): after a submission.py changes, run the
       same AST sandbox check the benchmark runs, and report violations to the
       agent before it spends an evaluation on them.

Exit code 2 sends the stderr message back to the agent. This file is a
convenience only: CI is the authority and does not depend on it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

STDLIB_SUBMISSION_RE = re.compile(r"^capsules/CAP-\d{3}/submission\.py$")
FORMAL_AMARANTH_RE = re.compile(r"^formal_capsules/CAP-\d{3}/submission_amaranth\.py$")
FORMAL_LEAN_RE = re.compile(r"^formal_capsules/CAP-\d{3}/Submission\.lean$")
SUBMISSION_RE = re.compile(
    r"^(?:capsules/CAP-\d{3}/submission\.py|"
    r"formal_capsules/CAP-\d{3}/(?:Submission\.lean|submission_amaranth\.py))$"
)
CAPSULE_BRANCH_RE = re.compile(r"^feat/cap-\d{3}-")


def current_branch(root: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=root, capture_output=True, text=True, timeout=5,
        )
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def guard_active(branch: str, env: dict) -> bool:
    mode = env.get("WINGNUT_GUARD", "").strip().lower()
    if mode == "off":
        return False
    if mode == "capsule":
        return True
    return bool(CAPSULE_BRANCH_RE.match(branch))


def repo_relative(file_path: str, root: Path) -> str | None:
    """Path relative to the repo root, or None when the file is outside it."""
    p = Path(file_path)
    if not p.is_absolute():
        p = root / p
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def check_edit(file_path: str, root: Path, branch: str, env: dict) -> str | None:
    """Return a refusal message, or None when the edit may go ahead."""
    if not file_path or not guard_active(branch, env):
        return None
    rel = repo_relative(file_path, root)
    if rel is None or SUBMISSION_RE.match(rel):
        return None
    return (
        f"Wingnut capsule guard: refused edit to '{rel}'. On a capsule branch "
        f"('{branch or 'WINGNUT_GUARD=capsule'}') only capsules/CAP-NNN/submission.py "
        "or formal_capsules/CAP-NNN/{Submission.lean,submission_amaranth.py} may change; "
        "CI rejects a capsule PR that touches anything else. "
        "Put notes outside the repository, or set WINGNUT_GUARD=off if you are "
        "deliberately working on the verifier in a separate PR."
    )


def check_submission(file_path: str, root: Path) -> str | None:
    rel = repo_relative(file_path, root) if file_path else None
    if rel is None or not SUBMISSION_RE.match(rel):
        return None
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    meta_path = root / Path(rel).parent / "capsule.json"
    max_lines = 250
    try:
        max_lines = int(json.loads(meta_path.read_text(encoding="utf-8")).get("max_nonempty_lines", 250))
    except (OSError, ValueError):
        pass

    if STDLIB_SUBMISSION_RE.match(rel):
        try:
            from wingnut_bench.sandbox_guard import validate_submission_file
        except ImportError:
            return None
        violations = validate_submission_file(root / rel, max_nonempty_lines=max_lines)
        if not violations:
            return None
        return "Wingnut sandbox check failed for " + rel + ":\n  " + "\n  ".join(violations)

    try:
        from wingnut_formal.trust_gate import (
            FormalTrustViolationError,
            assert_safe_amaranth_submission,
            assert_safe_lean_source,
        )
    except ImportError:
        return None

    try:
        if FORMAL_AMARANTH_RE.match(rel):
            assert_safe_amaranth_submission(root / rel, max_nonempty_lines=max_lines)
        elif FORMAL_LEAN_RE.match(rel):
            assert_safe_lean_source(root / rel, max_nonempty_lines=max_lines)
    except FormalTrustViolationError as exc:
        return f"Wingnut formal sandbox check failed for {rel}:\n  {exc}"
    return None


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".")
    tool_input = event.get("tool_input") or {}
    file_path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""

    if mode == "pre":
        msg = check_edit(file_path, root, current_branch(root), dict(os.environ))
    elif mode == "post":
        msg = check_submission(file_path, root)
    else:
        return 0
    if msg:
        print(msg, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
