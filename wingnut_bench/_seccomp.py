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
Linux x86_64 and aarch64 are supported; anything else fails closed. The aarch64
table is checked against the kernel's generic syscall header but has not been
executed on aarch64 hardware.
"""

from __future__ import annotations

import ctypes
import platform
import struct
import sys

SECCOMP_RET_KILL_PROCESS = 0x80000000
SECCOMP_RET_ALLOW = 0x7FFF0000
AUDIT_ARCH_X86_64 = 0xC000003E
AUDIT_ARCH_AARCH64 = 0xC00000B7
X32_SYSCALL_BIT = 0x40000000
PR_SET_DUMPABLE = 4
PR_SET_NO_NEW_PRIVS = 38
PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2

# name -> syscall number, per architecture. Both are checked against the kernel's
# headers by tests (asm/unistd_64.h for x86_64, asm-generic/unistd.h for aarch64).
# The groups: a descriptor from a path or a new program or thread; the network;
# changing or removing files; reaching other processes or the host.
DENIED_SYSCALLS_X86_64 = {
    "open": 2, "openat": 257, "openat2": 437, "creat": 85,
    "open_by_handle_at": 304, "name_to_handle_at": 303, "io_uring_setup": 425,
    "io_uring_enter": 426, "io_uring_register": 427, "memfd_create": 319,
    "execve": 59, "execveat": 322, "fork": 57, "vfork": 58, "clone": 56, "clone3": 435,
    "socket": 41, "connect": 42, "bind": 49, "socketpair": 53,
    "unlink": 87, "unlinkat": 263, "rename": 82, "renameat": 264, "renameat2": 316,
    "mkdir": 83, "mkdirat": 258, "rmdir": 84, "symlink": 88, "symlinkat": 266,
    "link": 86, "linkat": 265, "chmod": 90, "fchmod": 91, "fchmodat": 268,
    "fchmodat2": 452, "chown": 92, "fchown": 93, "lchown": 94, "fchownat": 260,
    "truncate": 76, "utimes": 235, "utimensat": 280, "futimesat": 261,
    "mknod": 133, "mknodat": 259,
    "kill": 62, "tkill": 200, "tgkill": 234, "pidfd_open": 434,
    "pidfd_send_signal": 424, "ptrace": 101, "process_vm_readv": 310,
    "process_vm_writev": 311, "chroot": 161, "mount": 165, "umount2": 166,
    "pivot_root": 155, "setns": 308, "unshare": 272, "bpf": 321,
    "perf_event_open": 298, "userfaultfd": 323, "keyctl": 250, "add_key": 248,
    "request_key": 249, "fanotify_init": 300, "mq_open": 240,
}

# aarch64 has no open, creat, fork, vfork, unlink, rename, mkdir, rmdir, symlink,
# link, chmod, chown, lchown, utimes, futimesat or mknod: only the *at forms exist.
DENIED_SYSCALLS_AARCH64 = {
    "openat": 56, "openat2": 437, "open_by_handle_at": 265, "name_to_handle_at": 264,
    "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427,
    "memfd_create": 279, "execve": 221, "execveat": 281, "clone": 220, "clone3": 435,
    "socket": 198, "connect": 203, "bind": 200, "socketpair": 199,
    "unlinkat": 35, "renameat2": 276, "mkdirat": 34, "symlinkat": 36, "linkat": 37,
    "fchmod": 52, "fchmodat": 53, "fchmodat2": 452, "fchown": 55, "fchownat": 54,
    "truncate": 45, "utimensat": 88, "mknodat": 33,
    "kill": 129, "tkill": 130, "tgkill": 131, "pidfd_open": 434,
    "pidfd_send_signal": 424, "ptrace": 117, "process_vm_readv": 270,
    "process_vm_writev": 271, "chroot": 51, "mount": 40, "umount2": 39,
    "pivot_root": 41, "setns": 268, "unshare": 97, "bpf": 280,
    "perf_event_open": 241, "userfaultfd": 282, "keyctl": 219, "add_key": 217,
    "request_key": 218, "fanotify_init": 262, "mq_open": 180,
}

# machine -> (audit arch, denied syscalls, whether the x32 number bit must be refused)
ARCHES = {
    "x86_64": (AUDIT_ARCH_X86_64, DENIED_SYSCALLS_X86_64, True),
    "aarch64": (AUDIT_ARCH_AARCH64, DENIED_SYSCALLS_AARCH64, False),
}
# Kept for callers that predate the second architecture.
DENIED_SYSCALLS = DENIED_SYSCALLS_X86_64

_BPF_LD_W_ABS = 0x20
_BPF_JEQ_K = 0x15
_BPF_JSET_K = 0x45
_BPF_RET_K = 0x06


class IsolationUnavailable(RuntimeError):
    """The kernel filter could not be installed; the caller must not run the submission."""


def _insn(code: int, jt: int, jf: int, k: int) -> bytes:
    return struct.pack("HBBI", code, jt, jf, k)


def build_program(machine: str = "x86_64") -> bytes:
    """seccomp-bpf: kill on a foreign ABI, on any x32 call, and on each denied syscall."""
    audit_arch, denied, refuse_x32 = ARCHES[machine]
    kill = _insn(_BPF_RET_K, 0, 0, SECCOMP_RET_KILL_PROCESS)
    prog = [
        _insn(_BPF_LD_W_ABS, 0, 0, 4),                       # A = seccomp_data.arch
        _insn(_BPF_JEQ_K, 1, 0, audit_arch),                 # right ABI: skip the kill
        kill,
        _insn(_BPF_LD_W_ABS, 0, 0, 0),                       # A = seccomp_data.nr
    ]
    if refuse_x32:
        prog += [_insn(_BPF_JSET_K, 0, 1, X32_SYSCALL_BIT), kill]  # x32 numbers dodge a denylist
    for nr in sorted(denied.values()):
        prog += [_insn(_BPF_JEQ_K, 0, 1, nr), kill]
    prog.append(_insn(_BPF_RET_K, 0, 0, SECCOMP_RET_ALLOW))
    return b"".join(prog)


def unsupported_reason() -> "str | None":
    """Why the kernel filter cannot be used here, or None when it can."""
    if not sys.platform.startswith("linux"):
        return f"the kernel filter exists only on Linux (this is {sys.platform})"
    if platform.machine() not in ARCHES:
        return f"the kernel filter supports x86_64 and aarch64 (this is {platform.machine()})"
    return None


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]


def install() -> dict:
    """Load the filter on this process (irreversible). Raises IsolationUnavailable.

    Returns what was enforced, for the evaluation record.
    """
    reason = unsupported_reason()
    if reason:
        raise IsolationUnavailable(reason)
    machine = platform.machine()
    program = build_program(machine)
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
    return {"kernel_filter": "seccomp-bpf", "arch": machine, "denied_syscalls": len(ARCHES[machine][1])}
