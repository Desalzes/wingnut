"""Static AST security scanner for untrusted contributor capsule submissions.

Blocks filesystem I/O, networking, subprocesses, reflection, oversized payloads,
and banned imports before a contributor `submission.py` is ever imported.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import List, Set

from .errors import E_SANDBOX_VIOLATION, CapsuleEvaluationError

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
    "help",
    "exit",
    "quit",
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

# Frame, generator, coroutine, traceback and code-object introspection. Any of
# these hands untrusted code a path back to the evaluator's globals or builtins.
BANNED_INTROSPECTION_ATTRS: Set[str] = {
    "gi_frame",
    "gi_code",
    "gi_yieldfrom",
    "cr_frame",
    "cr_code",
    "cr_await",
    "ag_frame",
    "ag_code",
    "ag_await",
    "f_globals",
    "f_builtins",
    "f_locals",
    "f_back",
    "f_code",
    "tb_frame",
    "tb_next",
    "co_consts",
    "co_code",
    "co_names",
}

# The only dunder names a submission may reference as a bare identifier.
ALLOWED_DUNDER_NAMES: Set[str] = {"__name__", "__slots__", "__all__"}

# A str.format field that walks into a dunder attribute, e.g. "{0.__class__}".
_FORMAT_DUNDER = re.compile(r"\{[^{}]*__")


def _is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


class SandboxViolationError(CapsuleEvaluationError, ValueError):
    """Raised when a capsule submission violates static AST safety rules."""

    def __init__(self, message: str) -> None:
        super().__init__(E_SANDBOX_VIOLATION, message)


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
        elif isinstance(node, ast.Attribute):
            # Every dunder attribute access is refused, not just a deny-list:
            # dunder traversal is how sandboxed Python reaches object internals.
            if _is_dunder(node.attr) or node.attr in BANNED_DUNDER_ATTRS:
                violations.append(f"Line {node.lineno}: Disallowed dunder attribute '{node.attr}'")
            elif node.attr in BANNED_INTROSPECTION_ATTRS:
                violations.append(f"Line {node.lineno}: Disallowed introspection attribute '{node.attr}'")
        elif isinstance(node, ast.Name):
            # Any reference, not only a direct call: `imp = __import__` and
            # `[open][0](...)` alias a banned builtin without calling it by name.
            if node.id in BANNED_CALL_NAMES:
                violations.append(f"Line {node.lineno}: Disallowed builtin reference '{node.id}'")
            elif _is_dunder(node.id) and node.id not in ALLOWED_DUNDER_NAMES:
                violations.append(f"Line {node.lineno}: Disallowed dunder identifier '{node.id}'")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _FORMAT_DUNDER.search(node.value):
                violations.append(f"Line {node.lineno}: Disallowed dunder format field in string literal")

    return violations


def assert_safe_submission(path: Path | str, max_nonempty_lines: int = 250) -> None:
    violations = validate_submission_file(path, max_nonempty_lines=max_nonempty_lines)
    if violations:
        raise SandboxViolationError("; ".join(violations))
