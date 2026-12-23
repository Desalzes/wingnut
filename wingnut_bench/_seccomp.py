"""Kernel syscall filter for the capsule worker (Linux x86_64, standard library only).

The static AST guard is a first filter: Python cannot make an in-process sandbox
airtight, and `len.__self__` (the real `builtins` module), generator frames and
`dataclasses._FuncBuilder` (which `exec`s a string) all reach the real `open`
without naming it. The only barrier that does not depend on guessing Python
spellings is the kernel. After the worker has imported everything it needs,
`install()` loads a seccomp-bpf filter that kills the whole process with SIGSYS
the moment it asks for a file descriptor by path, starts a program, opens a
socket, or changes or removes a file. The parent maps death by SIGSYS to
E_SANDBOX_VIOLATION.

This is a denylist, not an allowlist: a syscall not named here is allowed.
Reading a path is stopped because every route to it goes through one of the
open-family calls below; existence checks (stat) and already-open descriptors
are not covered, and the worker inherits only stdin, stdout and stderr.
Only x86_64 is supported; anything else fails closed.
"""

from __future__ import annotations

import ctypes
import platform
import struct
import sys

SECCOMP_RET_KILL_PROCESS = 0x80000000
SECCOMP_RET_ALLOW = 0x7FFF0000
AUDIT_ARCH_X86_64 = 0xC000003E
X32_SYSCALL_BIT = 0x40000000
PR_SET_DUMPABLE = 4
PR_SET_NO_NEW_PRIVS = 38
PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2

# name -> x86_64 syscall number (checked against asm/unistd_64.h).
DENIED_SYSCALLS = {
    # a file descriptor from a path, or a new program
    "open": 2, "openat": 257, "openat2": 437, "creat": 85,
    "open_by_handle_at": 304, "name_to_handle_at": 303, "io_uring_setup": 425,
    "io_uring_enter": 426, "io_uring_register": 427, "memfd_create": 319,
    "execve": 59, "execveat": 322, "fork": 57, "vfork": 58,
    # network
    "socket": 41, "connect": 42, "bind": 49, "socketpair": 53,
    # change or remove files
    "unlink": 87, "unlinkat": 263, "rename": 82, "renameat": 264, "renameat2": 316,
    "mkdir": 83, "mkdirat": 258, "rmdir": 84, "symlink": 88, "symlinkat": 266,
    "link": 86, "linkat": 265, "chmod": 90, "fchmod": 91, "fchmodat": 268,
    "fchmodat2": 452, "chown": 92, "fchown": 93, "lchown": 94, "fchownat": 260,
    "truncate": 76, "utimes": 235, "utimensat": 280, "futimesat": 261,
    "mknod": 133, "mknodat": 259,
    # reaching other processes or the host
    "kill": 62, "tkill": 200, "tgkill": 234, "pidfd_open": 434,
    "pidfd_send_signal": 424, "ptrace": 101, "process_vm_readv": 310,
    "process_vm_writev": 311, "chroot": 161, "mount": 165, "umount2": 166,
    "pivot_root": 155, "setns": 308, "unshare": 272, "bpf": 321,
    "perf_event_open": 298, "userfaultfd": 323, "keyctl": 250, "add_key": 248,
    "request_key": 249, "fanotify_init": 300, "mq_open": 240,
}

_BPF_LD_W_ABS = 0x20
_BPF_JEQ_K = 0x15
_BPF_JSET_K = 0x45
_BPF_RET_K = 0x06


class IsolationUnavailable(RuntimeError):
    """The kernel filter could not be installed; the caller must not run the submission."""


def _insn(code: int, jt: int, jf: int, k: int) -> bytes:
    return struct.pack("HBBI", code, jt, jf, k)


def build_program(denied=DENIED_SYSCALLS) -> bytes:
    """seccomp-bpf: kill on a foreign ABI, on any x32 call, and on each denied syscall."""
    kill = _insn(_BPF_RET_K, 0, 0, SECCOMP_RET_KILL_PROCESS)
    prog = [
        _insn(_BPF_LD_W_ABS, 0, 0, 4),                       # A = seccomp_data.arch
        _insn(_BPF_JEQ_K, 1, 0, AUDIT_ARCH_X86_64),          # right ABI: skip the kill
        kill,
        _insn(_BPF_LD_W_ABS, 0, 0, 0),                       # A = seccomp_data.nr
        _insn(_BPF_JSET_K, 0, 1, X32_SYSCALL_BIT),           # x32 numbers dodge a denylist
        kill,
    ]
    for nr in sorted(denied.values()):
        prog += [_insn(_BPF_JEQ_K, 0, 1, nr), kill]
    prog.append(_insn(_BPF_RET_K, 0, 0, SECCOMP_RET_ALLOW))
    return b"".join(prog)


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]


def install() -> None:
    """Load the filter on this process (irreversible). Raises IsolationUnavailable."""
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        raise IsolationUnavailable(
            f"kernel isolation needs Linux x86_64 (this is {sys.platform}/{platform.machine()})"
        )
    program = build_program()
    buf = ctypes.create_string_buffer(program, len(program))
    fprog = _SockFprog(len(program) // 8, ctypes.addressof(buf))
    libc = ctypes.CDLL(None, use_errno=True)
    # A process killed by the filter would otherwise dump core. RLIMIT_CORE=0 is
    # ignored when core_pattern pipes to a helper (apport, systemd-coredump), so
    # the helper would run, slowly, once per rejected submission. Non-dumpable
    # processes are not dumped at all.
    libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise IsolationUnavailable(f"prctl(NO_NEW_PRIVS) failed: errno {ctypes.get_errno()}")
    if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(fprog), 0, 0) != 0:
        raise IsolationUnavailable(f"seccomp filter rejected: errno {ctypes.get_errno()}")
