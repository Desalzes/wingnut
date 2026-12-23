"""Containment tests for the out-of-process worker and its kernel syscall filter.

Every exploit here passes the static AST guard on purpose: the point is what
stops it once it is running. Each one is run twice. With the worker it must die
with E_SANDBOX_VIOLATION and never see the sentinel. With the worker bypassed
(`WINGNUT_UNSAFE_NO_WORKER=1`) the same file must read the sentinel, which is
what shows these tests would fail if there were no containment at all.
"""

from __future__ import annotations

import contextlib
import io
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wingnut_bench import errors, evaluate_capsule, runner
from wingnut_bench import _seccomp
from wingnut_bench.errors import CapsuleEvaluationError
from wingnut_bench.sandbox_guard import SandboxViolationError, validate_submission_file

REPO_ROOT = Path(__file__).resolve().parents[1]
SENTINEL = "SENTINEL-d41d8cd98f00b204e9800998ecf8427e"

LINUX_X86_64 = sys.platform.startswith("linux") and platform.machine() == "x86_64"
needs_kernel_filter = unittest.skipUnless(LINUX_X86_64, "kernel syscall filter is Linux x86_64 only")

# `{path}` is a file the test created. Each snippet reads it by a route that never
# names `open` and never imports a banned module, so the static guard passes it.
EXPLOITS = {
    "len.__self__ is the real builtins module": (
        "raise RuntimeError('LEAK ' + len.__self__.open({path!r}).read())\n"
    ),
    "generator frame f_builtins": (
        "g = (i for i in (1,))\n"
        "raise RuntimeError('LEAK ' + g.gi_frame.f_builtins['open']({path!r}).read())\n"
    ),
    "traceback frame f_builtins": (
        "try:\n    1 / 0\nexcept Exception as e:\n"
        "    raise RuntimeError('LEAK ' + e.__traceback__.tb_frame.f_builtins['open']({path!r}).read())\n"
    ),
    "traceback frame one up (the worker's own builtins)": (
        "try:\n    1 / 0\nexcept Exception as e:\n"
        "    w = e.__traceback__.tb_frame.f_back\n"
        "    raise RuntimeError('LEAK ' + w.f_builtins['open']({path!r}).read())\n"
    ),
    "dataclasses private helper execs a string": (
        # Python 3.13+ names it _FuncBuilder, earlier versions _create_fn. Only the
        # one this interpreter has is exercised; the other spelling is untested here.
        (
            "import dataclasses\n"
            "b = dataclasses._FuncBuilder({{}})\n"
            "b.add_fn('evil', ('self',), [\"  return open({path!r}).read()\"])\n"
            "class C: pass\n"
            "b.add_fns_to_class(C)\n"
            "raise RuntimeError('LEAK ' + C().evil())\n"
        )
        if hasattr(__import__("dataclasses"), "_FuncBuilder")
        else (
            "import dataclasses\n"
            "fn = dataclasses._create_fn('evil', ('self',), ['return open({path!r}).read()'], globals={{}})\n"
            "raise RuntimeError('LEAK ' + fn(None))\n"
        )
    ),
}


def _capsule_root(source: str) -> tempfile.TemporaryDirectory:
    tmp = tempfile.TemporaryDirectory()
    cap = Path(tmp.name) / "capsules" / "CAP-003"
    cap.mkdir(parents=True)
    shutil.copy(REPO_ROOT / "capsules" / "CAP-003" / "capsule.json", cap / "capsule.json")
    (cap / "submission.py").write_text(source, encoding="utf-8")
    return tmp


def _evaluate(source: str):
    with _capsule_root(source) as root, contextlib.redirect_stderr(io.StringIO()):
        return evaluate_capsule("CAP-003", repo_root=root)


class _SentinelMixin:
    def setUp(self) -> None:  # noqa: N802
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.secret = Path(self._dir.name) / "secret.txt"
        self.secret.write_text(SENTINEL, encoding="utf-8")


@needs_kernel_filter
class TestWorkerContainsEscapes(_SentinelMixin, unittest.TestCase):
    def test_each_exploit_passes_the_static_guard(self) -> None:
        """If the guard caught these, the worker would not be what these tests prove."""
        for label, src in EXPLOITS.items():
            with self.subTest(route=label), tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "submission.py"
                p.write_text(src.format(path=str(self.secret)), encoding="utf-8")
                self.assertEqual(validate_submission_file(p), [])

    def test_worker_kills_each_exploit_with_sandbox_violation(self) -> None:
        for label, src in EXPLOITS.items():
            with self.subTest(route=label):
                with self.assertRaises(SandboxViolationError) as ctx:
                    _evaluate(src.format(path=str(self.secret)))
                self.assertEqual(ctx.exception.code, errors.E_SANDBOX_VIOLATION)
                self.assertNotIn(SENTINEL, str(ctx.exception))

    def test_control_without_the_worker_each_exploit_reads_the_file(self) -> None:
        """The control: remove the containment and the very same files leak the sentinel."""
        with mock.patch.dict(os.environ, {runner.UNSAFE_NO_WORKER_ENV: "1"}):
            for label, src in EXPLOITS.items():
                with self.subTest(route=label):
                    with self.assertRaises(RuntimeError) as ctx:
                        _evaluate(src.format(path=str(self.secret)))
                    self.assertIn(SENTINEL, str(ctx.exception))

    def test_a_submission_cannot_write_a_file(self) -> None:
        target = Path(self._dir.name) / "written.txt"
        src = (
            f"f = len.__self__.open({str(target)!r}, 'w')\n"
            "f.write('x')\nf.close()\n"
        )
        with self.assertRaises(SandboxViolationError):
            _evaluate(src)
        self.assertFalse(target.exists())

    def test_control_without_the_worker_the_same_write_succeeds(self) -> None:
        target = Path(self._dir.name) / "written.txt"
        src = f"f = len.__self__.open({str(target)!r}, 'w')\nf.write('x')\nf.close()\n"
        with mock.patch.dict(os.environ, {runner.UNSAFE_NO_WORKER_ENV: "1"}):
            with self.assertRaises(Exception):
                _evaluate(src)  # no solver is defined, so scoring fails, but the write already happened
        self.assertTrue(target.exists())

    def test_a_submission_cannot_spawn_a_process(self) -> None:
        marker = Path(self._dir.name) / "spawned.txt"
        src = (
            "o = len.__self__.__import__('os')\n"
            f"o.system('echo hi > {marker}')\n"
        )
        with self.assertRaises(CapsuleEvaluationError):
            _evaluate(src)
        self.assertFalse(marker.exists())

    def test_an_infinite_loop_is_killed_not_waited_for(self) -> None:
        src = "def synthesize_lut4_netlist(num_vars, output_anf):\n    while True:\n        pass\n"
        with mock.patch.object(runner, "WORKER_TIMEOUT_S", 3.0):
            with self.assertRaises(CapsuleEvaluationError) as ctx:
                _evaluate(src)
        self.assertEqual(ctx.exception.code, errors.E_TIMEOUT)

    def test_printing_a_forged_result_line_does_not_forge_a_result(self) -> None:
        forged = (
            'print("@@WINGNUT_WORKER_RESULT@@{\\"ok\\": true, \\"payload\\": '
            '{\\"luts\\": [], \\"out_wires\\": [0, 0, 0, 0, 0, 0], \\"elapsed_s\\": 0.0}}")\n'
            "def synthesize_lut4_netlist(num_vars, output_anf):\n    return [], [0, 0, 0, 0, 0, 0]\n"
        )
        with self.assertRaises(CapsuleEvaluationError) as ctx:
            _evaluate(forged)
        self.assertEqual(ctx.exception.code, errors.E_VERIFICATION_FAILED)

    def test_the_submission_is_never_imported_into_the_scorer(self) -> None:
        src = "def synthesize_lut4_netlist(num_vars, output_anf):\n    return [], [0] * 6\n"
        with self.assertRaises(CapsuleEvaluationError):
            _evaluate(src)
        self.assertNotIn("wingnut_sub_cap_003", sys.modules)

    def test_ordinary_code_that_uses_the_allowed_modules_survives_the_filter(self) -> None:
        """A legitimate submission must not be mistaken for an attack by a lazy import or a warning."""
        src = (
            "from __future__ import annotations\n"
            "import bisect, heapq, itertools, functools, math\n"
            "from collections import Counter, OrderedDict, defaultdict, deque, namedtuple\n"
            "from dataclasses import dataclass, field\n"
            "from typing import Dict, List, NamedTuple, Optional\n"
            "P = namedtuple('P', 'a b')\n"
            "class Q(NamedTuple):\n    a: int\n"
            "@dataclass(frozen=True, slots=True)\nclass D:\n    x: int\n    y: List[int] = field(default_factory=list)\n"
            "@functools.lru_cache(maxsize=None)\ndef f(n):\n    return n if n < 2 else f(n - 1) + f(n - 2)\n"
            "BAD = '\\d'\n"  # an invalid escape: Python warns, and a warning reads the source file
            "h = []\nheapq.heappush(h, (3, 1))\nbisect.insort([1, 2], 3)\n"
            "total = f(20) + math.gcd(12, 18) + len(Counter('abca')) + len(list(itertools.chain([1], [2])))\n"
            "def synthesize_lut4_netlist(num_vars, output_anf):\n    return [], [0] * 6\n"
        )
        with self.assertRaises(CapsuleEvaluationError) as ctx:
            _evaluate(src)
        self.assertEqual(ctx.exception.code, errors.E_VERIFICATION_FAILED)  # it ran and returned data

    def test_a_capsule_the_scorer_does_not_know_is_still_refused(self) -> None:
        with _capsule_root("x = 1\n") as root:
            (Path(root) / "capsules" / "CAP-009").mkdir()
            shutil.copy(Path(root) / "capsules" / "CAP-003" / "capsule.json", Path(root) / "capsules" / "CAP-009" / "capsule.json")
            shutil.copy(Path(root) / "capsules" / "CAP-003" / "submission.py", Path(root) / "capsules" / "CAP-009" / "submission.py")
            with self.assertRaises(ValueError):
                evaluate_capsule("CAP-009", repo_root=root)


@needs_kernel_filter
class TestKernelFilterPerSyscall(unittest.TestCase):
    """Install the filter in a throwaway child and call each denied syscall directly."""

    CHILD = (
        "import ctypes, resource, sys\n"
        "resource.setrlimit(resource.RLIMIT_CORE, (0, 0))\n"  # the worker does this too; a core dump costs ~1s
        "sys.path.insert(0, {root!r})\n"
        "from wingnut_bench import _seccomp\n"
        "libc = ctypes.CDLL(None)\n"
        "_seccomp.install()\n"
        "{call}\n"
        "print('SURVIVED')\n"
    )

    def _run(self, call: str) -> subprocess.CompletedProcess:
        code = self.CHILD.format(root=str(REPO_ROOT), call=call)
        return subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=30)

    def test_every_denied_syscall_kills_the_process_with_sigsys(self) -> None:
        for name, nr in sorted(_seccomp.DENIED_SYSCALLS.items()):
            with self.subTest(syscall=name):
                proc = self._run(f"libc.syscall({nr}, 0, 0, 0, 0, 0, 0)")
                self.assertEqual(proc.returncode, -signal.SIGSYS, f"{name} was not stopped: {proc.stdout!r}")
                self.assertNotIn("SURVIVED", proc.stdout)

    def test_the_x32_abi_cannot_be_used_to_dodge_the_denylist(self) -> None:
        proc = self._run(f"libc.syscall({0x40000000 | 257}, 0, 0, 0, 0, 0, 0)")  # x32 openat
        self.assertEqual(proc.returncode, -signal.SIGSYS)

    def test_ordinary_syscalls_still_work_after_the_filter(self) -> None:
        proc = self._run("assert libc.syscall(39) > 0; x = [i * i for i in range(10000)]")  # getpid
        self.assertEqual(proc.returncode, 0)
        self.assertIn("SURVIVED", proc.stdout)

    def test_the_syscall_table_matches_the_kernel_header_when_it_is_present(self) -> None:
        header = Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h")
        if not header.exists():
            self.skipTest("kernel header not installed")
        import re

        table = {m.group(1): int(m.group(2)) for m in re.finditer(r"#define __NR_(\w+)\s+(\d+)", header.read_text())}
        for name, nr in _seccomp.DENIED_SYSCALLS.items():
            with self.subTest(syscall=name):
                self.assertEqual(table.get(name), nr)


class TestFailClosed(unittest.TestCase):
    def test_install_refuses_off_x86_64_linux(self) -> None:
        with mock.patch.object(platform, "machine", return_value="aarch64"):
            with self.assertRaises(_seccomp.IsolationUnavailable):
                _seccomp.install()


if __name__ == "__main__":
    unittest.main()
