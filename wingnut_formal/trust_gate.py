# SPDX-License-Identifier: Apache-2.0
"""Zero-trust security & axiom-audit gates for Wingnut Formal Challenge Capsules (`CAP-004+`)."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Set

ALLOWED_LEAN_STANDARD_AXIOMS: Set[str] = {
    "propext",
    "Classical.choice",
    "Quot.sound",
}

BANNED_LEAN_TOKENS: Sequence[tuple[str, str]] = (
    (r"\baxiom\b", "Custom 'axiom' declarations are forbidden"),
    (r"\bopaque\b", "Opaque constant declarations are forbidden"),
    (r"\bsorry\b", "Unfinished proof token 'sorry' is forbidden"),
    (r"\badmit\b", "Unfinished proof token 'admit' is forbidden"),
    (r"skipKernelTC", "Disabling kernel typechecking ('skipKernelTC') is forbidden"),
    (r"trustCompiler", "Option 'trustCompiler' is forbidden"),
    (r"\bnative_decide\b", "Unrestricted 'native_decide' is forbidden; use 'bv_decide' or 'decide'"),
    (r"ofReduceBool", "Direct 'Lean.ofReduceBool' invocation is forbidden"),
    (r"@\[extern", "FFI '@[extern]' attributes are forbidden"),
    (r"@\[implemented_by", "Runtime replacement '@[implemented_by]' attributes are forbidden"),
    (r"\bunsafe\b", "'unsafe' definitions are forbidden"),
)

ALLOWED_AMARANTH_MODULES: Set[str] = {
    "amaranth",
    "math",
    "typing",
    "collections",
    "dataclasses",
    "itertools",
    "functools",
    "__future__",
}

BANNED_AMARANTH_SYMBOLS: Set[str] = {
    "Assert",
    "Assume",
    "Cover",
    "Instance",
}

BANNED_PYTHON_CALLS: Set[str] = {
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

BANNED_DUNDERS: Set[str] = {
    "__subclasses__",
    "__bases__",
    "__mro__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__loader__",
    "__spec__",
}


class FormalTrustViolationError(ValueError):
    """Raised when a formal capsule submission violates Lean axiom or AST sandbox rules."""


def _is_working_lean(bin_path: str) -> bool:
    try:
        proc = subprocess.run(
            [bin_path, "--version"],
            capture_output=True,
            text=True,
            timeout=3.0,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def find_lean_binary() -> str:
    candidates: List[Path] = []
    env_bin = os.environ.get("LEAN_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which_bin = shutil.which("lean")
    if which_bin:
        candidates.append(Path(which_bin))
    candidates.extend([
        Path.home() / ".cache" / "wingnut-lean-4.37.0" / "lean-4.37.0-linux" / "bin" / "lean",
        Path.home() / ".cache" / "wingnut-lean" / "lean-4.37.0-linux" / "bin" / "lean",
    ])
    elan_toolchains = Path.home() / ".elan" / "toolchains"
    if elan_toolchains.exists():
        matches = sorted(
            elan_toolchains.glob("leanprover--lean4---v4.*/bin/lean"),
            key=lambda p: (p.parent.parent.name == "leanprover--lean4---v4.37.0", p.parent.parent.name),
            reverse=True,
        )
        candidates.extend(matches)
    candidates.append(Path.home() / ".elan" / "bin" / "lean")

    seen: Set[str] = set()
    for candidate in candidates:
        cand_str = str(candidate)
        if cand_str in seen:
            continue
        seen.add(cand_str)
        if candidate.exists() and _is_working_lean(cand_str):
            return cand_str

    raise FileNotFoundError(
        "Working Lean 4 binary ('lean') not found via LEAN_BIN, PATH, ~/.cache, or ~/.elan/toolchains. Install Lean 4.37.0+ first."
    )


def strip_lean_comments(src: str) -> str:
    no_block = re.sub(r"/-.*?-/", "", src, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", "", no_block)


def assert_safe_lean_source(
    lean_file: Path | str,
    max_nonempty_lines: int = 250,
) -> List[str]:
    """Run static Lean 4 token and LOC checks without invoking the Lean compiler."""
    fp = Path(lean_file).resolve()
    raw_src = fp.read_text(encoding="utf-8")
    stripped = strip_lean_comments(raw_src)
    nonempty = [ln for ln in stripped.splitlines() if ln.strip()]

    if len(nonempty) > max_nonempty_lines:
        raise FormalTrustViolationError(
            f"Lean LOC limit exceeded: {len(nonempty)} non-empty lines > {max_nonempty_lines}"
        )

    for pattern, reason in BANNED_LEAN_TOKENS:
        if re.search(pattern, stripped):
            raise FormalTrustViolationError(f"Static Lean trust rejection in {fp.name}: {reason}")
    return nonempty


def audit_lean_submission(
    lean_file: Path | str,
    required_theorems: Sequence[str],
    extra_lean_paths: Sequence[Path | str] = (),
    max_nonempty_lines: int = 250,
    timeout_s: float = 10.0,
) -> Dict[str, Any]:
    """Verify a Lean 4 file in a locked harness and validate `#print axioms` output."""
    fp = Path(lean_file).resolve()
    raw_src = fp.read_text(encoding="utf-8")
    nonempty = assert_safe_lean_source(fp, max_nonempty_lines=max_nonempty_lines)

    lean_bin = find_lean_binary()
    t0 = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="wingnut_lean_audit_") as tmpd:
        tmp_dir = Path(tmpd)
        for dep in extra_lean_paths:
            dep_p = Path(dep).resolve()
            shutil.copy2(dep_p, tmp_dir / dep_p.name)

        target_copy = tmp_dir / fp.name
        shutil.copy2(fp, target_copy)

        footer_lines = [raw_src, "", "-- Locked Wingnut CI Axiom Audit Footer"]
        for thm in required_theorems:
            footer_lines.append(f"#print axioms {thm}")
        audit_driver = tmp_dir / f"_Audit_{fp.name}"
        audit_driver.write_text("\n".join(footer_lines) + "\n", encoding="utf-8")

        proc = subprocess.run(
            [lean_bin, str(audit_driver)],
            cwd=str(tmp_dir),
            env=dict(os.environ),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    combined_out = (proc.stdout + "\n" + proc.stderr).strip()
    if proc.returncode != 0:
        raise FormalTrustViolationError(
            f"Lean 4 kernel rejected {fp.name} (rc={proc.returncode}, {elapsed_ms} ms):\n{combined_out}"
        )

    axiom_map: Dict[str, List[str]] = {}
    for match in re.finditer(
        r"'([^']+)' depends on axioms:\s*\[([^\]]*)\]", combined_out, flags=re.MULTILINE
    ):
        thm_name = match.group(1)
        axs = [a.strip() for a in match.group(2).replace("\n", " ").split(",") if a.strip()]
        axiom_map[thm_name] = axs

    for match in re.finditer(r"'([^']+)' does not depend on any axioms", combined_out):
        axiom_map[match.group(1)] = []

    for req in required_theorems:
        if req not in axiom_map:
            raise FormalTrustViolationError(
                f"Required theorem '{req}' was not found or audited in {fp.name}"
            )
        for ax in axiom_map[req]:
            is_std = ax in ALLOWED_LEAN_STANDARD_AXIOMS
            is_bv_lrat = "._native.bv_decide." in ax
            if not (is_std or is_bv_lrat):
                raise FormalTrustViolationError(
                    f"Disallowed axiom '{ax}' detected in theorem '{req}'! "
                    f"Permitted: standard kernel axioms + bv_decide LRAT certificates."
                )

    return {
        "lean_binary": lean_bin,
        "verified_theorems": axiom_map,
        "nonempty_lines": len(nonempty),
        "kernel_check_ms": elapsed_ms,
    }


def validate_amaranth_submission(path: Path | str, max_nonempty_lines: int = 250) -> List[str]:
    """Static AST scanner for untrusted Amaranth `Elaboratable` capsule submissions."""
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
                if root_mod not in ALLOWED_AMARANTH_MODULES:
                    violations.append(f"Line {node.lineno}: Disallowed import '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if node.level != 0 or mod not in ALLOWED_AMARANTH_MODULES:
                violations.append(f"Line {node.lineno}: Disallowed from-import '{node.module}'")
            for alias in node.names:
                if alias.name in BANNED_AMARANTH_SYMBOLS or alias.asname in BANNED_AMARANTH_SYMBOLS:
                    violations.append(
                        f"Line {node.lineno}: Formal/blackbox primitive '{alias.name}' is reserved for the locked harness"
                    )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id in BANNED_PYTHON_CALLS or node.func.id in BANNED_AMARANTH_SYMBOLS:
                    violations.append(f"Line {node.lineno}: Disallowed call '{node.func.id}()'")
        elif isinstance(node, ast.Attribute):
            if node.attr in BANNED_DUNDERS or node.attr in BANNED_AMARANTH_SYMBOLS:
                violations.append(f"Line {node.lineno}: Disallowed attribute '{node.attr}'")
        elif isinstance(node, ast.Name):
            if node.id in BANNED_DUNDERS:
                violations.append(f"Line {node.lineno}: Disallowed identifier '{node.id}'")

    return violations


def assert_safe_amaranth_submission(path: Path | str, max_nonempty_lines: int = 250) -> None:
    violations = validate_amaranth_submission(path, max_nonempty_lines=max_nonempty_lines)
    if violations:
        raise FormalTrustViolationError("; ".join(violations))
