"""Isolated worker that runs one untrusted capsule submission.

`runner.py` starts this file as `python3 -I -B _worker.py` with a hard
wall-clock timeout and sends one JSON task on stdin. The worker:

1. imports the trusted evaluator and every module it will need first, so the
   submission never triggers a lazy import after the filter is on,
2. lowers its own POSIX limits (CPU seconds, address space, 0-byte file writes,
   no child processes, no core dumps),
3. loads a kernel seccomp filter (see `_seccomp.py`): any attempt to open a
   path, start a program, open a socket or change a file kills the process
   with SIGSYS, which the parent reports as E_SANDBOX_VIOLATION. This is the
   real boundary; steps 4 and 5 are defence in depth,
4. executes the submission with a restricted `__builtins__` whose dangerous
   entries are tripwires and whose `__import__` admits only the allow-list,
5. returns plain JSON data on its real stdout after one marker line.

The submission's own prints go to an in-memory buffer, so it cannot forge the
result line by printing. For CAP-001, CAP-003 and CAP-006 the worker calls the
submission and returns its output as plain ints and strings; the parent does
all of the verification and scoring. CAP-002 is interactive (the policy is
consulted every simulated step), so its simulation runs here.
"""

from __future__ import annotations

import builtins
import io
import json
import sys
import time
import types
import warnings
from pathlib import Path

RESULT_MARKER = "@@WINGNUT_WORKER_RESULT@@"
ADDRESS_SPACE_BYTES = 512 * 1024 * 1024

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from wingnut_bench import _seccomp  # noqa: E402  (trusted, loaded before limits)
from wingnut_bench import errors  # noqa: E402
from wingnut_bench import runner  # noqa: E402
from wingnut_bench.sandbox_guard import ALLOWED_MODULES, BANNED_CALL_NAMES  # noqa: E402

# Everything the allowed modules and the evaluator can import lazily, loaded now
# because after the filter an import that opens a file would kill the worker.
for _mod in sorted(ALLOWED_MODULES) + [
    "abc", "contextlib", "copy", "copyreg", "enum", "inspect", "keyword", "operator",
    "random", "re", "reprlib", "string", "types", "warnings", "weakref", "encodings.utf_8",
]:
    __import__(_mod)


# A codec module is imported from disk the first time it is used, and that open is
# a forbidden syscall once the filter is on: `'x'.encode('cp1252')` would kill a
# harmless submission. Load every standard codec now (about 60 ms).
import codecs  # noqa: E402
import encodings.aliases  # noqa: E402

for _codec in sorted(set(encodings.aliases.aliases.values()) | {"idna", "punycode", "unicode_escape", "raw_unicode_escape", "utf_8_sig"}):
    try:
        codecs.lookup(_codec)
    except LookupError:
        pass


import _imp  # noqa: E402


def _audit(event, args):
    """Refuse two things that would otherwise end in a kernel kill misread as an escape.

    First, opening a file named like a pseudo-filename, e.g. `<string>`.

    When text compiled in file mode has a syntax error, CPython opens the file named
    by the code's filename to quote the offending line, and for exec'd text that name
    is `<string>`. The open is only a courtesy and its failure is ignored, but with
    the kernel filter on the syscall itself kills the worker, so a typo inside
    exec'd text read as an escape attempt. CPython raises this audit event before it
    makes the syscall and clears whatever the hook raises, so the SyntaxError comes
    through intact. No real file is named `<...>`, so nothing legitimate is refused.
    """
    if event == "open" and args and isinstance(args[0], str) and args[0].startswith("<") and args[0].endswith(">"):
        raise OSError("pseudo-filename")
    if event == "import" and args and isinstance(args[0], str):
        # CPython raises this event only for a module that is not in sys.modules yet,
        # before it looks on disk. Everything the scorer allows is preloaded above,
        # so what reaches here would be read from disk, which the kernel filter would
        # answer with a kill that reads as a security violation. Refuse it with an
        # ordinary ImportError instead. Builtin and frozen modules need no disk.
        name = args[0]
        if not (_imp.is_builtin(name) or _imp.is_frozen(name)):
            raise ModuleNotFoundError(
                f"module '{name}' is not available inside the scoring sandbox "
                "(only modules the scorer preloaded can be imported)",
                name=name,
            )


class SandboxRuntimeViolation(Exception):
    """Raised when a submission reaches a blocked builtin or import at runtime."""


_tripped: list = []


def _tripwire(name: str):
    def _blocked(*_args, **_kwargs):
        _tripped.append(name)
        raise SandboxRuntimeViolation(f"builtin '{name}' is not available to submissions")

    _blocked.__name__ = name
    return _blocked


_real_import = builtins.__import__


class _RestrictedModule:
    """An allowlisted module with its module-valued attributes removed.

    Defence in depth behind the static guard's `BANNED_MODULE_ATTRS`. The
    static rule refuses the *spelling* `dataclasses.sys`; this refuses the
    *reach*, so a vector the AST pass does not anticipate still finds nothing
    on the far side. The real module is untouched: only the submission's view
    of it is wrapped, because the evaluator itself still needs a working
    `dataclasses`.
    """

    __slots__ = ("_wn_mod", "_wn_name")

    def __init__(self, mod, name: str):
        object.__setattr__(self, "_wn_mod", mod)
        object.__setattr__(self, "_wn_name", name)

    def __getattr__(self, attr):
        value = getattr(object.__getattribute__(self, "_wn_mod"), attr)
        # A submodule of an allowed package stays allowed (`collections.abc`);
        # a sibling module re-exported as an attribute does not (`dataclasses.sys`).
        if isinstance(value, types.ModuleType) and value.__name__.split(".")[0] not in ALLOWED_MODULES:
            owner = object.__getattribute__(self, "_wn_name")
            _tripped.append(f"{owner}.{attr}")
            raise SandboxRuntimeViolation(
                f"attribute '{attr}' of '{owner}' resolves to module "
                f"'{value.__name__}', which is not allowed"
            )
        return value

    def __setattr__(self, attr, value):
        raise SandboxRuntimeViolation("submissions may not mutate an imported module")

    def __dir__(self):
        return dir(object.__getattribute__(self, "_wn_mod"))


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    root = name.split(".")[0]
    if level != 0 or root not in ALLOWED_MODULES:
        _tripped.append(f"import {name}")
        raise SandboxRuntimeViolation(f"import of '{name}' is not allowed")
    mod = _real_import(name, globals, locals, fromlist, level)
    return _RestrictedModule(mod, name)


def _safe_builtins() -> dict:
    safe = dict(builtins.__dict__)
    blocked = set(BANNED_CALL_NAMES) | {"memoryview", "__loader__", "__spec__"}
    blocked.discard("__import__")
    for name in blocked:
        if name in safe:
            safe[name] = _tripwire(name)
    safe["__import__"] = _guarded_import
    return safe


def _apply_limits(cpu_seconds: int) -> list:
    applied = []
    try:
        import resource
        import signal
    except ImportError:  # non-POSIX: the parent's wall-clock kill still applies
        return applied
    # Writes past RLIMIT_FSIZE raise OSError instead of killing the worker.
    if hasattr(signal, "SIGXFSZ"):
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    wanted = [
        ("RLIMIT_CPU", (cpu_seconds, cpu_seconds + 1)),
        ("RLIMIT_AS", (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES)),
        ("RLIMIT_FSIZE", (0, 0)),
        ("RLIMIT_NPROC", (0, 0)),
        ("RLIMIT_CORE", (0, 0)),
    ]
    for name, limits in wanted:
        lim = getattr(resource, name, None)
        if lim is None:
            continue
        try:
            resource.setrlimit(lim, limits)
            applied.append(name)
        except (ValueError, OSError):
            pass  # e.g. RLIMIT_AS on macOS
    return applied


def _compile_submission(source: str, filename: str):
    return compile(source, filename, "exec", dont_inherit=True)


def _run_submission_source(code, filename: str, module_name: str):
    module = types.ModuleType(module_name)
    ns = module.__dict__
    ns["__builtins__"] = _safe_builtins()
    ns["__file__"] = filename
    sys.modules[module_name] = module  # dataclasses and typing look modules up here
    exec(code, ns)
    return module


def _int_or_none(value):
    return value if type(value) is int else None


def _run_cap001(module) -> dict:
    if not hasattr(module, "build_mul16_circuit"):
        raise ValueError("submission.py must define build_mul16_circuit()")
    t0 = time.perf_counter()
    nodes, outputs = module.build_mul16_circuit()
    elapsed_s = time.perf_counter() - t0
    if elapsed_s > 5.0:
        raise TimeoutError(f"build_mul16_circuit() took {elapsed_s:.2f}s > 5.0s limit")
    if type(nodes) is not list or type(outputs) is not list or len(outputs) != 31:
        raise ValueError("Must return (nodes: list, outputs: list of 31 wire indices for c_0..c_30)")
    if len(nodes) > runner.CAP001_MAX_NODES:
        raise ValueError(f"Circuit too large: {len(nodes)} nodes > {runner.CAP001_MAX_NODES} max")
    plain_nodes = []
    for node in nodes:
        if type(node) is tuple and len(node) == 3:
            op, u, v = node
            plain_nodes.append([op if type(op) is str else None, _int_or_none(u), _int_or_none(v)])
        else:
            plain_nodes.append(None)  # the parent reports "Node i malformed"
    return {"nodes": plain_nodes, "outputs": [_int_or_none(o) for o in outputs], "elapsed_s": elapsed_s}


def _run_cap003(module, num_vars: int, output_anf: list) -> dict:
    if not hasattr(module, "synthesize_lut4_netlist"):
        raise ValueError("submission.py must define synthesize_lut4_netlist(num_vars, output_anf)")
    # The task crossed JSON, which turns tuples into lists; restore the exact
    # shapes `_generate_cap003_anf_target` produces so the submission sees what
    # it always has: a list per output, each holding monomial tuples.
    anf = [[tuple(mon) for mon in terms] for terms in output_anf]
    t0 = time.perf_counter()
    luts, out_wires = module.synthesize_lut4_netlist(num_vars, [list(terms) for terms in anf])
    elapsed_s = time.perf_counter() - t0
    if elapsed_s > 5.0:
        raise TimeoutError(f"synthesize_lut4_netlist() exceeded 5.0s limit ({elapsed_s:.2f}s)")
    if type(luts) is not list or type(out_wires) is not list or len(out_wires) != len(anf):
        raise ValueError("Must return (luts: list, out_wires: list matching number of ANF outputs)")
    if len(luts) > runner.CAP003_MAX_LUTS:
        raise ValueError(f"Too many LUT4 gates: {len(luts)} > {runner.CAP003_MAX_LUTS}")
    plain_luts = []
    for gate in luts:
        if type(gate) is tuple and len(gate) == 5:
            plain_luts.append([_int_or_none(x) for x in gate])
        else:
            plain_luts.append(None)  # the parent reports "LUT4 gate i must be ..."
    return {"luts": plain_luts, "out_wires": [_int_or_none(w) for w in out_wires], "elapsed_s": elapsed_s}


def _run_cap006(module, graphs: list) -> dict:
    """Map all three public or transformed graphs under one cumulative budget."""
    if not hasattr(module, "map_aig_to_lut4"):
        raise ValueError("submission.py must define map_aig_to_lut4(num_inputs, and_gates, output_lits)")
    elapsed = 0.0
    nets = []
    for n_in, gates, outputs in graphs:
        # Restore the AIGER parser's tuple pairs after JSON transport.
        pairs = [tuple(g) for g in gates]
        output_count = len(outputs)
        start = time.perf_counter()
        luts, wires = module.map_aig_to_lut4(n_in, pairs, list(outputs))
        elapsed += time.perf_counter() - start
        if elapsed > runner.cap006.MAP_SECONDS:
            raise TimeoutError("map_aig_to_lut4() exceeded 5.0s cumulative limit")
        if type(luts) is not list or type(wires) is not list or len(wires) != output_count:
            raise ValueError("Expected LUT list and one output wire per AIG output")
        if len(luts) > runner.cap006.MAX_LUTS:
            raise ValueError("Too many LUT4 gates")
        plain = []
        for gate in luts:
            if type(gate) is not tuple or len(gate) != 5:
                raise ValueError("Expected a five-integer LUT4 tuple")
            plain.append([_int_or_none(pin) for pin in gate])
        nets.append({"luts": plain, "out_wires": [_int_or_none(w) for w in wires]})
    return {"netlists": nets, "elapsed_s": elapsed}


def _classify(exc: BaseException) -> str:
    if _tripped or isinstance(exc, SandboxRuntimeViolation):
        return errors.E_SANDBOX_VIOLATION
    if isinstance(exc, TimeoutError):
        return errors.E_TIMEOUT
    if isinstance(exc, (MemoryError, RecursionError)):
        return errors.E_RESOURCE_LIMIT
    if isinstance(exc, ValueError):
        return errors.E_VERIFICATION_FAILED
    return errors.E_SUBMISSION_ERROR


def main() -> int:
    real_stdout = sys.stdout
    task = json.loads(sys.stdin.read())
    limits = _apply_limits(int(task.get("cpu_seconds", 8)))
    sys.stdout = io.StringIO()
    sys.stderr = io.StringIO()
    # A warning prints the offending source line, which opens the file: with the
    # kernel filter on, that would kill a legitimate submission.
    warnings.simplefilter("ignore")
    try:
        code = _compile_submission(task["source"], task["filename"])
        sys.addaudithook(_audit)
        try:
            containment = _seccomp.install()
        except _seccomp.IsolationUnavailable as exc:
            raise RuntimeError(f"cannot establish kernel isolation: {exc}") from None
        containment["rlimits"] = list(limits)
        module = _run_submission_source(code, task["filename"], task["module_name"])
        kind = task["capsule_id"]
        if kind == "CAP-001":
            payload = _run_cap001(module)
        elif kind == "CAP-002":
            payload = runner._verify_and_score_cap002(module, task["meta"], seed_base=task["seed_base"])
        elif kind == "CAP-003":
            payload = _run_cap003(module, task["num_vars"], task["output_anf"])
        elif kind == "CAP-006":
            payload = _run_cap006(module, task["graphs"])
        else:
            raise ValueError(f"Unknown capsule_id: {kind}")
        if _tripped:
            raise SandboxRuntimeViolation(f"blocked runtime access: {', '.join(_tripped)}")
        reply = {"ok": True, "payload": payload, "containment": containment}
    except BaseException as exc:  # noqa: BLE001  (untrusted code may raise anything)
        reply = {
            "ok": False,
            "code": errors.E_WORKER_CRASH if isinstance(exc, RuntimeError) and "kernel isolation" in str(exc)
            else _classify(exc),
            "error": f"{type(exc).__name__}: {exc}"[:2000],
        }
    real_stdout.write("\n" + RESULT_MARKER + json.dumps(reply) + "\n")
    real_stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
