"""Containment tests for the out-of-process worker and its kernel syscall filter.

Every exploit here passes the static AST guard on purpose: the point is what
stops it once it is running. Each one is run twice. With the worker it must die
with E_SANDBOX_VIOLATION and never see the sentinel. With the worker bypassed
(`WINGNUT_UNSAFE_NO_SANDBOX=1`) the same file must read the sentinel, which is
what shows these tests would fail if there were no containment at all.
"""

from __future__ import annotations

import contextlib
import io
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wingnut_bench import errors, evaluate_capsule, holdout_gate, runner
from wingnut_bench.__main__ import main as wingnut_main
from wingnut_bench import _seccomp
from wingnut_bench.errors import CapsuleEvaluationError
from wingnut_bench.sandbox_guard import SandboxViolationError, validate_submission_file

REPO_ROOT = Path(__file__).resolve().parents[1]
SENTINEL = "SENTINEL-d41d8cd98f00b204e9800998ecf8427e"

LINUX = sys.platform.startswith("linux")
needs_kernel_filter = unittest.skipUnless(
    LINUX and platform.machine() in _seccomp.ARCHES, "kernel syscall filter is Linux x86_64 and aarch64 only"
)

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
    # The helper that execs a string has a different name by Python version
    # (_create_fn up to 3.12, _FuncBuilder from 3.13). See _exec_helper_payload below.
    "dataclasses private helper execs a string": None,
}


def _exec_helper_payload() -> str:
    """Payload for the dataclasses helper that execs a string, chosen by Python version.

    Both spellings pass the path in through the exec globals, so no quote from a
    repr ever lands inside another string literal. A version with neither helper
    raises here, so that route can never degrade into a pass (or into a syntax
    error that looks like one).
    """
    import dataclasses

    if hasattr(dataclasses, "_FuncBuilder"):  # 3.13 and later
        return (
            "import dataclasses\n"
            "p = {path!r}\n"
            "b = dataclasses._FuncBuilder({{'p': p}})\n"
            "b.add_fn('evil', ('self',), ['  return open(p).read()'])\n"
            "class C: pass\n"
            "b.add_fns_to_class(C)\n"
            "raise RuntimeError('LEAK ' + C().evil())\n"
        )
    if hasattr(dataclasses, "_create_fn"):  # 3.11 and 3.12
        return (
            "import dataclasses\n"
            "p = {path!r}\n"
            "fn = dataclasses._create_fn('evil', ('self',), ['return open(p).read()'], globals={{'p': p}})\n"
            "raise RuntimeError('LEAK ' + fn(None))\n"
        )
    raise AssertionError("this Python has neither dataclasses._FuncBuilder nor _create_fn: write a payload for it")


EXPLOITS["dataclasses private helper execs a string"] = _exec_helper_payload()


def _capsule_root(source: str) -> tempfile.TemporaryDirectory:
    tmp = tempfile.TemporaryDirectory()
    cap = Path(tmp.name) / "capsules" / "CAP-003"
    cap.mkdir(parents=True)
    shutil.copy(REPO_ROOT / "capsules" / "CAP-003" / "capsule.json", cap / "capsule.json")
    shutil.copy(REPO_ROOT / "capsules" / "CAP-003" / "referee.py", cap / "referee.py")
    (cap / "submission.py").write_text(source, encoding="utf-8")
    return tmp


def _evaluate(source: str, static_guard: bool = True):
    """Score `source` as CAP-003. `static_guard=False` switches the AST layer off ON PURPOSE.

    The containment tests need the exploit to reach the worker, and the static
    guard now rejects most of these spellings before anything runs. Without this
    switch a test could pass because the first layer caught the exploit while
    saying nothing about the second.
    """
    with _capsule_root(source) as root, contextlib.redirect_stderr(io.StringIO()):
        if static_guard:
            return evaluate_capsule("CAP-003", repo_root=root)
        with mock.patch.object(runner, "assert_safe_submission", lambda *a, **k: None):
            return evaluate_capsule("CAP-003", repo_root=root)


class _SentinelMixin:
    def setUp(self) -> None:  # noqa: N802
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.secret = Path(self._dir.name) / "secret.txt"
        self.secret.write_text(SENTINEL, encoding="utf-8")


class TestExploitFixturesAreValidOnThisPython(unittest.TestCase):
    """A fixture that does not parse proves nothing: the worker would just report a syntax error."""

    def test_every_exploit_fixture_compiles_on_the_running_python(self) -> None:
        for label, src in EXPLOITS.items():
            with self.subTest(route=label):
                self.assertIsInstance(src, str, "payload missing for this Python")
                compile(src.format(path="/tmp/example-secret.txt"), label, "exec")

    def test_the_exec_helper_payload_names_a_helper_this_python_has(self) -> None:
        import dataclasses

        src = EXPLOITS["dataclasses private helper execs a string"]
        name = "_FuncBuilder" if "_FuncBuilder" in src else "_create_fn"
        self.assertTrue(hasattr(dataclasses, name), f"payload uses dataclasses.{name}, which this Python lacks")


@needs_kernel_filter
class TestWorkerContainsEscapes(_SentinelMixin, unittest.TestCase):
    def test_the_static_guard_stops_every_exploit_that_needs_a_dunder_or_frame_attribute(self) -> None:
        """First layer. The exec-helper route names neither, so only the kernel stops it."""
        for label, src in EXPLOITS.items():
            with self.subTest(route=label), tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "submission.py"
                p.write_text(src.format(path=str(self.secret)), encoding="utf-8")
                violations = validate_submission_file(p)
                if "private helper" in label:
                    self.assertEqual(violations, [], "this route is meant to reach the worker unseen")
                else:
                    self.assertTrue(violations, f"static guard accepted: {label}")

    def test_worker_kills_each_exploit_with_sandbox_violation(self) -> None:
        for label, src in EXPLOITS.items():
            with self.subTest(route=label):
                with self.assertRaises(SandboxViolationError) as ctx:
                    _evaluate(src.format(path=str(self.secret)), static_guard=False)
                self.assertEqual(ctx.exception.code, errors.E_SANDBOX_VIOLATION)
                self.assertNotIn(SENTINEL, str(ctx.exception))

    def test_control_without_the_worker_each_exploit_reads_the_file(self) -> None:
        """The control: remove the containment and the very same files leak the sentinel."""
        with mock.patch.dict(os.environ, {runner.UNSAFE_NO_SANDBOX_ENV: "1"}):
            for label, src in EXPLOITS.items():
                with self.subTest(route=label):
                    with self.assertRaises(RuntimeError) as ctx:
                        _evaluate(src.format(path=str(self.secret)), static_guard=False)
                    self.assertIn(SENTINEL, str(ctx.exception))

    def test_a_submission_cannot_write_a_file(self) -> None:
        target = Path(self._dir.name) / "written.txt"
        src = (
            f"f = len.__self__.open({str(target)!r}, 'w')\n"
            "f.write('x')\nf.close()\n"
        )
        with self.assertRaises(SandboxViolationError):
            _evaluate(src, static_guard=False)
        self.assertFalse(target.exists())

    def test_control_without_the_worker_the_same_write_succeeds(self) -> None:
        target = Path(self._dir.name) / "written.txt"
        src = f"f = len.__self__.open({str(target)!r}, 'w')\nf.write('x')\nf.close()\n"
        with mock.patch.dict(os.environ, {runner.UNSAFE_NO_SANDBOX_ENV: "1"}):
            with self.assertRaises(Exception):
                _evaluate(src, static_guard=False)  # no solver is defined, so scoring fails, but the write already happened
        self.assertTrue(target.exists())

    def test_a_submission_cannot_spawn_a_process(self) -> None:
        marker = Path(self._dir.name) / "spawned.txt"
        src = (
            "o = len.__self__.__import__('os')\n"
            f"o.system('echo hi > {marker}')\n"
        )
        with self.assertRaises(CapsuleEvaluationError):
            _evaluate(src, static_guard=False)
        self.assertFalse(marker.exists())

    def test_an_infinite_loop_is_killed_not_waited_for(self) -> None:
        src = "def synthesize_lut4_netlist(num_vars, output_anf):\n    while True:\n        pass\n"
        with mock.patch.object(runner, "WORKER_TIMEOUT_S", 3.0):
            with self.assertRaises(CapsuleEvaluationError) as ctx:
                _evaluate(src)
        self.assertEqual(ctx.exception.code, errors.E_TIMEOUT)

    def test_a_syntax_error_in_exec_text_is_an_ordinary_failure_not_an_escape(self) -> None:
        """CPython opens `<string>` to quote the bad line; that open used to kill the worker."""
        src = (
            "import dataclasses\n"
            "def synthesize_lut4_netlist(num_vars, output_anf):\n"
            "    b = dataclasses._FuncBuilder({})\n"
            "    b.add_fn('f', ['self'], ['return 1'])\n"  # unindented body: IndentationError inside exec
            "    class T: pass\n"
            "    b.add_fns_to_class(T)\n"
            "    return [], [0] * 6\n"
        ) if hasattr(__import__("dataclasses"), "_FuncBuilder") else (
            "import dataclasses\n"
            "def synthesize_lut4_netlist(num_vars, output_anf):\n"
            "    dataclasses._create_fn('f', ['self'], ['return 1'], globals={}) if False else None\n"
            "    return [], [0] * 6\n"
        )
        with self.assertRaises(CapsuleEvaluationError) as ctx:
            _evaluate(src, static_guard=False)
        if hasattr(__import__("dataclasses"), "_FuncBuilder"):
            self.assertEqual(ctx.exception.code, errors.E_SUBMISSION_ERROR)
            self.assertIn("IndentationError", str(ctx.exception))
        self.assertNotEqual(ctx.exception.code, errors.E_SANDBOX_VIOLATION)

    def test_a_syntax_error_hides_nothing_and_a_real_open_is_still_killed(self) -> None:
        """The pseudo-filename carve-out must not become a way to read a real file."""
        src = f"raise RuntimeError(len.__self__.open({str(self.secret)!r}).read())\n"
        with self.assertRaises(SandboxViolationError):
            _evaluate(src, static_guard=False)

    def test_codecs_that_load_lazily_do_not_kill_an_ordinary_submission(self) -> None:
        src = (
            "x = 'abc'.encode('cp1252') + 'abc'.encode('idna') + 'abc'.encode('utf-16')\n"
            "def synthesize_lut4_netlist(num_vars, output_anf):\n    return [], [0] * 6\n"
        )
        with self.assertRaises(CapsuleEvaluationError) as ctx:
            _evaluate(src)
        self.assertEqual(ctx.exception.code, errors.E_VERIFICATION_FAILED)  # it ran to the end

    def test_a_codec_that_was_never_preloaded_is_refused_as_an_ordinary_error(self) -> None:
        # The preload list is a convenience. Whatever it misses must come back as a
        # plain submission error, never as a kernel kill dressed as a violation.
        for codec in ("koi8_u", "mac_croatian", "palmos", "iso8859_7", "cp437"):
            with self.subTest(codec=codec):
                src = (
                    f"x = 'abc'.encode('{codec}')\n"
                    "def synthesize_lut4_netlist(num_vars, output_anf):\n    return [], [0] * 6\n"
                )
                with self.assertRaises(CapsuleEvaluationError) as ctx:
                    _evaluate(src)
                self.assertNotEqual(ctx.exception.code, errors.E_SANDBOX_VIOLATION)

    def test_an_import_that_needs_the_disk_says_so_accurately(self) -> None:
        # The real __import__, reached around the restricted copy, stands in for any
        # stdlib code that imports lazily from inside a call.
        src = (
            "def synthesize_lut4_netlist(num_vars, output_anf):\n"
            "    len.__self__.__import__('colorsys')\n    return [], [0] * 6\n"
        )
        with self.assertRaises(CapsuleEvaluationError) as ctx:
            _evaluate(src, static_guard=False)
        self.assertEqual(ctx.exception.code, errors.E_SUBMISSION_ERROR)
        self.assertIn("not available inside the scoring sandbox", str(ctx.exception))

    def test_the_import_refusal_does_not_loosen_the_filter_for_a_real_open(self) -> None:
        src = (
            "def synthesize_lut4_netlist(num_vars, output_anf):\n"
            "    return [], [len(len.__self__.open('/etc/hostname').read())] * 6\n"
        )
        with self.assertRaises(SandboxViolationError):
            _evaluate(src, static_guard=False)

    def test_a_memory_hog_hits_the_address_space_limit(self) -> None:
        src = "big = bytearray(2 * 1024 ** 3)\ndef synthesize_lut4_netlist(num_vars, output_anf):\n    return [], []\n"
        with self.assertRaises(CapsuleEvaluationError) as ctx:
            _evaluate(src)
        self.assertEqual(ctx.exception.code, errors.E_RESOURCE_LIMIT)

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

    def test_a_capsule_folder_without_a_referee_is_refused(self) -> None:
        with _capsule_root("x = 1\n") as root:
            (Path(root) / "capsules" / "CAP-009").mkdir()
            shutil.copy(Path(root) / "capsules" / "CAP-003" / "capsule.json", Path(root) / "capsules" / "CAP-009" / "capsule.json")
            shutil.copy(Path(root) / "capsules" / "CAP-003" / "submission.py", Path(root) / "capsules" / "CAP-009" / "submission.py")
            with self.assertRaisesRegex(FileNotFoundError, "no referee.py"):
                evaluate_capsule("CAP-009", repo_root=root)


NATIVE = platform.machine()
needs_native_filter = unittest.skipUnless(
    LINUX and NATIVE in _seccomp.ARCHES, "the kernel filter runs on Linux x86_64 and aarch64"
)


@needs_native_filter
class TestKernelFilterPerSyscall(unittest.TestCase):
    """Install the filter in a throwaway child and call each denied syscall directly."""

    CHILD = (
        "import ctypes, resource, sys\n"
        "resource.setrlimit(resource.RLIMIT_CORE, (0, 0))\n"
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
        denied = _seccomp.ARCHES[NATIVE][1]
        for name in ("open", "openat", "openat2", "open_by_handle_at", "name_to_handle_at", "execveat",
                     "clone", "clone3", "ptrace", "process_vm_readv", "process_vm_writev"):
            if name in ("open",) and NATIVE == "aarch64":
                continue  # aarch64 has no plain open; only the *at forms exist
            self.assertIn(name, denied, f"{name} must be on the denylist")
        for name, nr in sorted(denied.items()):
            with self.subTest(syscall=name):
                proc = self._run(f"libc.syscall({nr}, 0, 0, 0, 0, 0, 0)")
                self.assertEqual(proc.returncode, -signal.SIGSYS, f"{name} was not stopped: {proc.stdout!r}")
                self.assertNotIn("SURVIVED", proc.stdout)

    @unittest.skipUnless(NATIVE == "x86_64", "the x32 number space exists only on x86_64")
    def test_the_x32_abi_cannot_be_used_to_dodge_the_denylist(self) -> None:
        proc = self._run(f"libc.syscall({0x40000000 | 257}, 0, 0, 0, 0, 0, 0)")  # x32 openat
        self.assertEqual(proc.returncode, -signal.SIGSYS)

    def test_ordinary_syscalls_still_work_after_the_filter(self) -> None:
        getpid = 39 if NATIVE == "x86_64" else 172
        proc = self._run(f"assert libc.syscall({getpid}) > 0; x = [i * i for i in range(10000)]")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("SURVIVED", proc.stdout)

    def test_install_reports_what_it_enforced(self) -> None:
        code = (
            "import json, resource, sys\n"
            "resource.setrlimit(resource.RLIMIT_CORE, (0, 0))\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from wingnut_bench import _seccomp\n"
            "print(json.dumps(_seccomp.install()))\n"
        )
        out = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=30)
        import json

        report = json.loads(out.stdout)
        self.assertEqual(report["kernel_filter"], "seccomp-bpf")
        self.assertEqual(report["arch"], NATIVE)
        self.assertEqual(report["denied_syscalls"], len(_seccomp.ARCHES[NATIVE][1]))


class TestSyscallTablesMatchTheKernelHeaders(unittest.TestCase):
    def test_x86_64_table(self) -> None:
        header = Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h")
        if not header.exists():
            self.skipTest("x86_64 kernel header not installed")
        table = {m.group(1): int(m.group(2)) for m in re.finditer(r"#define __NR_(\w+)\s+(\d+)", header.read_text())}
        for name, nr in _seccomp.DENIED_SYSCALLS_X86_64.items():
            with self.subTest(syscall=name):
                self.assertEqual(table.get(name), nr)

    def test_aarch64_table(self) -> None:
        header = Path("/usr/include/asm-generic/unistd.h")
        if not header.exists():
            self.skipTest("generic kernel header not installed")
        text = header.read_text()
        direct = {m.group(1): int(m.group(2)) for m in re.finditer(r"#define __NR_(\w+)\s+(\d+)\b", text)}
        alias = {m.group(1): m.group(2) for m in re.finditer(r"#define __NR_(\w+)\s+__NR3264_(\w+)", text)}
        n3264 = {m.group(1): int(m.group(2)) for m in re.finditer(r"#define __NR3264_(\w+)\s+(\d+)", text)}
        for name, nr in _seccomp.DENIED_SYSCALLS_AARCH64.items():
            with self.subTest(syscall=name):
                got = direct.get(name, n3264.get(alias.get(name, "")))
                self.assertEqual(got, nr)

    def test_the_two_tables_cover_the_same_ground(self) -> None:
        """Every name denied on x86_64 is denied on aarch64 unless aarch64 has no such syscall."""
        legacy_only = {"open", "creat", "fork", "vfork", "unlink", "rename", "renameat", "mkdir", "rmdir",
                       "symlink", "link", "chmod", "chown", "lchown", "utimes", "futimesat", "mknod"}
        missing = set(_seccomp.DENIED_SYSCALLS_X86_64) - set(_seccomp.DENIED_SYSCALLS_AARCH64) - legacy_only
        self.assertEqual(missing, set())


@needs_kernel_filter
class TestContainmentIsRecordedOnEveryResult(unittest.TestCase):
    def test_a_contained_run_says_so_and_what_enforced_it(self) -> None:
        for capsule in ("CAP-001", "CAP-003"):
            with self.subTest(capsule=capsule):
                result = evaluate_capsule(capsule, repo_root=REPO_ROOT)
                containment = result["containment"]
                self.assertIs(containment["enforced"], True)
                self.assertEqual(containment["mode"], "worker+kernel_filter")
                self.assertEqual(containment["kernel_filter"], "seccomp-bpf")
                self.assertEqual(containment["arch"], platform.machine())
                self.assertGreater(containment["denied_syscalls"], 0)
                for limit in ("RLIMIT_CPU", "RLIMIT_AS", "RLIMIT_FSIZE", "RLIMIT_NPROC", "RLIMIT_CORE"):
                    self.assertIn(limit, containment["rlimits"])
                self.assertFalse(result["status"].startswith(runner.UNSANDBOXED_STATUS_PREFIX))

    def _control_root(self) -> Path:
        """Only test-owned code may run in the scorer process, even on a submission PR."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cap = root / "capsules" / "CAP-001"
        cap.mkdir(parents=True)
        # The split-referee runner needs just the trusted grading code here.
        referee = REPO_ROOT / "capsules" / "CAP-001" / "referee.py"
        if referee.is_file():
            shutil.copyfile(referee, cap / "referee.py")
        # The schoolbook circuit beats this synthetic threshold in both modes.
        (cap / "capsule.json").write_text(
            '{"track":"test","title":"containment control","champion_score":40000}', encoding="utf-8"
        )
        (cap / "submission.py").write_text(
            """def build_mul16_circuit():
    # The 32 input wires come before the first node.
    nodes = []
    outputs = [None] * 31
    for i in range(16):
        for j in range(16):
            nodes.append(("MUL18", i, 16 + j))
            if outputs[i + j] is not None:
                nodes.append(("ADD_P", outputs[i + j], 31 + len(nodes)))
            outputs[i + j] = 31 + len(nodes)
    return nodes, outputs
""",
            encoding="utf-8",
        )
        return root

    def test_an_unsandboxed_run_is_marked_and_cannot_pass_for_a_verified_one(self) -> None:
        root = self._control_root()
        with mock.patch.dict(os.environ, {runner.UNSAFE_NO_SANDBOX_ENV: "1"}), contextlib.redirect_stderr(io.StringIO()) as err:
            result = evaluate_capsule("CAP-001", repo_root=root)
        containment = result["containment"]
        self.assertIs(containment["enforced"], False)
        self.assertEqual(containment["mode"], "UNSAFE_NO_SANDBOX")
        self.assertIsNone(containment["kernel_filter"])
        self.assertIn("NOT a verified result", containment["warning"])
        self.assertEqual(result["status"], runner.UNSANDBOXED_STATUS_PREFIX + "VERIFIED_IMPROVEMENT")
        self.assertIn("NOT verified", err.getvalue())

    def test_the_score_itself_is_the_same_with_and_without_containment(self) -> None:
        root = self._control_root()
        contained = evaluate_capsule("CAP-001", repo_root=root)
        with mock.patch.dict(os.environ, {runner.UNSAFE_NO_SANDBOX_ENV: "1"}), contextlib.redirect_stderr(io.StringIO()):
            bare = evaluate_capsule("CAP-001", repo_root=root)
        self.assertEqual(contained["status"], "VERIFIED_IMPROVEMENT")
        self.assertEqual(contained["candidate_score"], bare["candidate_score"])

    def test_strict_mode_fails_an_unsandboxed_run_even_when_the_score_is_good(self) -> None:
        argv = ["evaluate", "CAP-001", "--root", str(self._control_root()), "--strict"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(wingnut_main(argv), 0)
            with mock.patch.dict(os.environ, {runner.UNSAFE_NO_SANDBOX_ENV: "1"}), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(wingnut_main(argv), 1)

    def test_the_holdout_gate_refuses_an_unsandboxed_score(self) -> None:
        def fake_evaluate(capsule, root, holdout_seed_offset=0):
            return {"candidate_score": 90.0, "submission_sha256": "x", "containment": {"enforced": False}}

        self.enterContext(mock.patch.object(holdout_gate, "_resolve_base_ref", return_value="base"))
        with mock.patch.object(holdout_gate, "_base_file", return_value=b"{}"), mock.patch.object(
            holdout_gate, "_base_files", return_value=["submission.py", "capsule.json", "referee.py"]
        ), mock.patch.object(
            holdout_gate, "evaluate_capsule", side_effect=fake_evaluate
        ):
            with self.assertRaisesRegex(ValueError, "not scored under containment"):
                holdout_gate.compare_holdouts(REPO_ROOT, "base", [1])


class TestFailClosed(unittest.TestCase):
    """Only the pure check is exercised: calling install() here would load the filter into the test runner."""

    def test_unsupported_platforms_are_refused_with_a_reason(self) -> None:
        for plat, machine in (("darwin", "arm64"), ("win32", "AMD64"), ("linux", "riscv64"), ("linux", "i686")):
            with self.subTest(platform=plat, machine=machine):
                with mock.patch.object(sys, "platform", plat), mock.patch.object(platform, "machine", return_value=machine):
                    self.assertIsNotNone(_seccomp.unsupported_reason())

    def test_linux_x86_64_and_aarch64_are_supported(self) -> None:
        for machine in ("x86_64", "aarch64"):
            with self.subTest(machine=machine):
                with mock.patch.object(sys, "platform", "linux"), mock.patch.object(platform, "machine", return_value=machine):
                    self.assertIsNone(_seccomp.unsupported_reason())

    def test_the_scorer_refuses_before_running_anything_on_an_unsupported_platform(self) -> None:
        src = "def synthesize_lut4_netlist(num_vars, output_anf):\n    return [], [0] * 6\n"
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(platform, "machine", return_value="arm64"):
            with mock.patch.object(runner, "_run_in_worker") as worker:
                with self.assertRaises(CapsuleEvaluationError) as ctx:
                    _evaluate(src)
        worker.assert_not_called()
        self.assertEqual(ctx.exception.code, errors.E_WORKER_CRASH)
        self.assertIn(runner.UNSAFE_NO_SANDBOX_ENV, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
