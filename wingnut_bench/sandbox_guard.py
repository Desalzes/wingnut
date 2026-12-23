"""Static AST security scanner for untrusted contributor capsule submissions.

Blocks filesystem I/O, networking, subprocesses, reflection, oversized payloads,
and banned imports before a contributor `submission.py` is ever imported.
"""

from __future__ import annotations

import ast
import importlib
import re
import types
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
    # Generic attribute lookup on a module object: `mod.__dict__["sys"]` and
    # `mod.__getattribute__("sys")` reach the same objects as `mod.sys` while
    # naming no banned attribute, so they would sidestep BANNED_MODULE_ATTRS.
    "__dict__",
    "__getattribute__",
}

# Every other dunder attribute is refused too: dunder traversal (`len.__self__`,
# `x.__class__`, `e.__traceback__`) is how sandboxed Python reaches object
# internals, and a submission has no need of them. The few below are harmless
# and ordinary (`super().__init__()`, `cls.__name__`).
ALLOWED_DUNDER_ATTRS: Set[str] = {"__init__", "__name__", "__qualname__", "__doc__"}

# The only dunder names a submission may reference as a bare identifier.
ALLOWED_DUNDER_NAMES: Set[str] = {"__name__", "__slots__", "__all__"}

# Frame, generator, coroutine, traceback and code-object introspection. Any of
# these hands untrusted code a path back to the evaluator's frames, locals and
# builtins; `e.__traceback__.tb_frame.f_back.f_locals[...]` can rewrite a
# simulator's own variables, so a CAP-002 policy could forge its score.
BANNED_INTROSPECTION_ATTRS: Set[str] = {
    "gi_frame", "gi_code", "gi_yieldfrom",
    "cr_frame", "cr_code", "cr_await",
    "ag_frame", "ag_code", "ag_await",
    "f_globals", "f_builtins", "f_locals", "f_back", "f_code", "f_generator",
    "tb_frame", "tb_next",
    "co_consts", "co_code", "co_names",
}

# A str.format field that walks into a dunder attribute, e.g. "{0.__class__}".
_FORMAT_DUNDER = re.compile(r"\{[^{}]*__")


def _is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


def _module_valued_attrs() -> Set[str]:
    """Names on the allowlisted modules that are themselves module objects.

    `ALLOWED_MODULES` limits what a submission may *import*, not what it may
    reach by attribute: `dataclasses.sys` is the real `sys`, and from there
    `sys.modules["builtins"].open` needs no import and names no banned builtin.
    The set is computed from the allowlist and the running interpreter, so an
    alias a later Python adds is covered without editing this file.
    """
    found: Set[str] = set()
    for mod_name in sorted(ALLOWED_MODULES):
        mod = importlib.import_module(mod_name)
        for attr in dir(mod):
            if (attr.startswith("__") and attr.endswith("__")) or attr in ALLOWED_MODULES:
                continue  # dunders have their own rule; allowlisted modules are importable anyway
            if isinstance(getattr(mod, attr, None), types.ModuleType):
                found.add(attr)
    return found


BANNED_MODULE_ATTRS: Set[str] = _module_valued_attrs()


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

    # `d.copy()` and `self.re = 1` cannot hand a module to the submission: calling
    # a module raises TypeError and a store reads nothing. Every other read of a
    # module-valued name is refused whatever its base, so `m = dataclasses; m.sys`
    # is caught as well as `dataclasses.sys`.
    call_or_store = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    call_or_store |= {id(n) for n in ast.walk(tree) if isinstance(n, ast.Attribute) and not isinstance(n.ctx, ast.Load)}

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
            else:
                for alias in node.names:
                    if alias.name in BANNED_MODULE_ATTRS or alias.name == "*":
                        violations.append(
                            f"Line {node.lineno}: Disallowed from-import of module attribute "
                            f"'{alias.name}' from '{node.module}'"
                        )
        elif isinstance(node, ast.Attribute):
            if node.attr in BANNED_DUNDER_ATTRS or (_is_dunder(node.attr) and node.attr not in ALLOWED_DUNDER_ATTRS):
                violations.append(f"Line {node.lineno}: Disallowed dunder attribute '{node.attr}'")
            elif node.attr in BANNED_INTROSPECTION_ATTRS:
                violations.append(f"Line {node.lineno}: Disallowed introspection attribute '{node.attr}'")
            elif node.attr in BANNED_MODULE_ATTRS and id(node) not in call_or_store:
                violations.append(
                    f"Line {node.lineno}: Disallowed module attribute '{node.attr}' "
                    "(an allowed module must not be used to reach another module)"
                )
        elif isinstance(node, ast.Name):
            # Any reference, not only a call: `f = open`, `[open][0]` and
            # `g = getattr` alias a banned builtin without calling it by name.
            if node.id in BANNED_CALL_NAMES:
                violations.append(f"Line {node.lineno}: Disallowed builtin reference '{node.id}'")
            elif node.id in BANNED_DUNDER_ATTRS or (_is_dunder(node.id) and node.id not in ALLOWED_DUNDER_NAMES):
                violations.append(f"Line {node.lineno}: Disallowed dunder identifier '{node.id}'")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _FORMAT_DUNDER.search(node.value):
                violations.append(f"Line {node.lineno}: Disallowed dunder format field in string literal")

    return violations


def assert_safe_submission(path: Path | str, max_nonempty_lines: int = 250) -> None:
    violations = validate_submission_file(path, max_nonempty_lines=max_nonempty_lines)
    if violations:
        raise SandboxViolationError("; ".join(violations))
