"""Static AST security scanner for untrusted contributor capsule submissions.

Blocks filesystem I/O, networking, subprocesses, reflection, oversized payloads,
and banned imports before a contributor `submission.py` is ever imported.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import List, Set

ALLOWED_MODULES: Set[str] = {
    "math",
    "typing",
    "collections",
    "dataclasses",
    "itertools",
    "functools",
    "heapq",
    "bisect",
    "__future__",
}

BANNED_CALL_NAMES: Set[str] = {
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "input",
    "breakpoint",
}

BANNED_DUNDER_ATTRS: Set[str] = {
    "__subclasses__",
    "__bases__",
    "__mro__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__loader__",
    "__spec__",
}


class SandboxViolationError(ValueError):
    """Raised when a capsule submission violates static AST safety rules."""


def validate_submission_file(path: Path | str, max_nonempty_lines: int = 250) -> List[str]:
    """Return a list of AST violation strings (empty list means clean)."""
    fp = Path(path)
    source = fp.read_text(encoding="utf-8")
    nonempty = [ln for ln in source.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    violations: List[str] = []

    if len(nonempty) > max_nonempty_lines:
        violations.append(
            f"LOC limit exceeded: {len(nonempty)} non-comment lines > max {max_nonempty_lines}"
        )

    try:
        tree = ast.parse(source, filename=str(fp))
    except SyntaxError as exc:
        return [f"SyntaxError: {exc}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod not in ALLOWED_MODULES:
                    violations.append(f"Line {node.lineno}: Disallowed import '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if node.level != 0 or mod not in ALLOWED_MODULES:
                violations.append(f"Line {node.lineno}: Disallowed from-import '{node.module}'")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in BANNED_CALL_NAMES:
                violations.append(f"Line {node.lineno}: Disallowed builtin call '{node.func.id}()'")
        elif isinstance(node, ast.Attribute):
            if node.attr in BANNED_DUNDER_ATTRS:
                violations.append(f"Line {node.lineno}: Disallowed dunder attribute '{node.attr}'")
        elif isinstance(node, ast.Name):
            if node.id in BANNED_DUNDER_ATTRS:
                violations.append(f"Line {node.lineno}: Disallowed dunder identifier '{node.id}'")

    return violations


def assert_safe_submission(path: Path | str, max_nonempty_lines: int = 250) -> None:
    violations = validate_submission_file(path, max_nonempty_lines=max_nonempty_lines)
    if violations:
        raise SandboxViolationError("; ".join(violations))
