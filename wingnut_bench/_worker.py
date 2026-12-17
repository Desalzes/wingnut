"""Isolated worker that runs one untrusted capsule submission.

`runner.py` starts this file as `python3 -I -B _worker.py` with a hard
wall-clock timeout and sends one JSON task on stdin. The worker:

1. imports the trusted evaluator and every allowed stdlib module first,
2. lowers its own POSIX limits (CPU seconds, 512 MiB address space, 0-byte
   file writes, no child processes) where the platform supports them,
3. executes the submission source with a restricted `__builtins__` whose
   dangerous entries are tripwires and whose `__import__` admits only the
   sandbox allow-list,
4. returns plain JSON data on its real stdout after one marker line.

The submission's own prints go to an in-memory buffer, so it cannot forge the
result line. For CAP-001 and CAP-003 the worker only calls the submission and
returns its output as exact ints and strings; the parent process does all of
the verification and scoring. CAP-002 is interactive (the policy is consulted
every simulated step), so its simulation runs here.
"""

from __future__ import annotations

import builtins
import io
import json
import sys
import time
import types
from pathlib import Path

RESULT_MARKER = "@@WINGNUT_WORKER_RESULT@@"
ADDRESS_SPACE_BYTES = 512 * 1024 * 1024

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from wingnut_bench import errors  # noqa: E402  (trusted, loaded before limits)
from wingnut_bench import runner  # noqa: E402
from wingnut_bench.sandbox_guard import ALLOWED_MODULES, BANNED_CALL_NAMES  # noqa: E402

for _mod in sorted(ALLOWED_MODULES):
    __import__(_mod)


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


def _load_submission(source: str, filename: str, module_name: str):
    module = types.ModuleType(module_name)
    ns = module.__dict__
    ns["__builtins__"] = _safe_builtins()
    ns["__file__"] = filename
    sys.modules[module_name] = module  # dataclasses and typing look modules up here
    code = compile(source, filename, "exec", dont_inherit=True)
    exec(code, ns)
    return module


def _exact_int(value, what: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{what} must be a plain int, got {type(value).__name__}")
    return value


def _run_cap001(module) -> dict:
    if not hasattr(module, "build_mul16_circuit"):
        raise ValueError("submission.py must define build_mul16_circuit()")
    t0 = time.perf_counter()
    nodes, outputs = module.build_mul16_circuit()
    elapsed_s = time.perf_counter() - t0
    if type(nodes) is not list or type(outputs) is not list:
        raise ValueError("Must return (nodes: list, outputs: list of 31 wire indices for c_0..c_30)")
    if len(nodes) > runner.CAP001_MAX_NODES or len(outputs) != 31:
        raise ValueError(
            f"Must return at most {runner.CAP001_MAX_NODES} nodes and exactly 31 outputs "
            f"(got {len(nodes)} nodes, {len(outputs)} outputs)"
        )
    plain_nodes = []
    for idx, node in enumerate(nodes):
        if type(node) is not tuple or len(node) != 3 or type(node[0]) is not str:
            raise ValueError(f"Node {idx} malformed: must be (op: str, u: int, v: int)")
        plain_nodes.append([node[0], _exact_int(node[1], f"Node {idx} u"), _exact_int(node[2], f"Node {idx} v")])
    plain_outputs = [_exact_int(o, f"output {k}") for k, o in enumerate(outputs)]
    return {"nodes": plain_nodes, "outputs": plain_outputs, "elapsed_s": elapsed_s}


def _run_cap003(module, num_vars: int, output_anf: list) -> dict:
    if not hasattr(module, "synthesize_lut4_netlist"):
        raise ValueError("submission.py must define synthesize_lut4_netlist(num_vars, output_anf)")
    t0 = time.perf_counter()
    luts, out_wires = module.synthesize_lut4_netlist(num_vars, [list(terms) for terms in output_anf])
    elapsed_s = time.perf_counter() - t0
    if type(luts) is not list or type(out_wires) is not list or len(out_wires) != len(output_anf):
        raise ValueError("Must return (luts: list, out_wires: list matching number of ANF outputs)")
    if len(luts) > runner.CAP003_MAX_LUTS:
        raise ValueError(f"Too many LUT4 gates: {len(luts)} > {runner.CAP003_MAX_LUTS}")
    plain_luts = []
    for g_idx, gate in enumerate(luts):
        if type(gate) is not tuple or len(gate) != 5:
            raise ValueError(f"LUT4 gate {g_idx} must be (in0, in1, in2, in3, mask16)")
        plain_luts.append([_exact_int(x, f"LUT4 gate {g_idx} field") for x in gate])
    plain_out = [_exact_int(w, f"output wire {i}") for i, w in enumerate(out_wires)]
    return {"luts": plain_luts, "out_wires": plain_out, "elapsed_s": elapsed_s}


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
    limits = _apply_limits(int(task.get("cpu_seconds", 5)))
    sys.stdout = io.StringIO()
    sys.stderr = io.StringIO()
    try:
        module = _load_submission(task["source"], task["filename"], task["module_name"])
        kind = task["capsule_id"]
        if kind == "CAP-001":
            payload = _run_cap001(module)
        elif kind == "CAP-002":
            payload = runner._verify_and_score_cap002(module, task["meta"], seed_base=task["seed_base"])
        elif kind == "CAP-003":
            payload = _run_cap003(module, task["num_vars"], task["output_anf"])
        else:
            raise ValueError(f"Unknown capsule_id: {kind}")
        if _tripped:
            raise SandboxRuntimeViolation(f"blocked runtime access: {', '.join(_tripped)}")
        reply = {"ok": True, "payload": payload, "limits": limits}
    except BaseException as exc:  # noqa: BLE001  (untrusted code may raise anything)
        reply = {
            "ok": False,
            "code": _classify(exc),
            "error": f"{type(exc).__name__}: {exc}"[:2000],
            "limits": limits,
        }
    real_stdout.write("\n" + RESULT_MARKER + json.dumps(reply) + "\n")
    real_stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
