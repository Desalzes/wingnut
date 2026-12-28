"""Generic, deterministic zero-trust runner for Wingnut Challenge Capsules.

The runner knows nothing about any one capsule. For each `capsules/CAP-xxx/` it:
1. statically checks `submission.py` (`wingnut_bench.sandbox_guard`) before anything runs,
2. loads the capsule's own grader, `referee.py` (see the contract below),
3. runs the submission in an isolated worker process and scores what comes back.

What each capsule checks (exact algebraic identity for CAP-001, the interactive MoE
simulation for CAP-002, all 2^16 truth-table rows for CAP-003) lives in that capsule's
referee, not here.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import _seccomp, errors
from ._referee import load_referee_module
from .errors import CapsuleEvaluationError
from .sandbox_guard import SandboxViolationError, assert_safe_submission

# Wall-clock ceiling for one worker, startup included. The 5.0 s budgets inside
# the verifiers time only the submission's own call; this is the kill switch.
WORKER_TIMEOUT_S = 10.0
_WORKER_PATH = Path(__file__).resolve().parent / "_worker.py"
_RESULT_MARKER = "@@WINGNUT_WORKER_RESULT@@"
# The one opt-in for people who cannot run the kernel filter (macOS, Windows, other
# CPUs) and are scoring a file they wrote. It imports the submission into this
# process with the static guard as the only protection, and the result says so:
# its status is prefixed and containment.enforced is false, so it is never a
# verified result. The containment tests also use it as their control.
UNSAFE_NO_SANDBOX_ENV = "WINGNUT_UNSAFE_NO_SANDBOX"
UNSANDBOXED_STATUS_PREFIX = "UNSANDBOXED_"
_PLATFORM_HELP = (
    "Scoring untrusted submissions is enforced only on Linux x86_64 and aarch64. "
    f"To score a file you wrote yourself anywhere else, set {UNSAFE_NO_SANDBOX_ENV}=1: "
    "the result is marked UNSANDBOXED and is not a verified result."
)


def _raise_evaluation_error(code: str, message: str) -> None:
    if code == errors.E_SANDBOX_VIOLATION:
        raise SandboxViolationError(message)
    raise CapsuleEvaluationError(code, message)


def _run_in_worker(task: Dict[str, Any], timeout_s: Optional[float] = None) -> Dict[str, Any]:
    """Run one untrusted submission in an isolated `python3 -I -B` subprocess.

    The child lowers its own rlimits, loads a kernel syscall filter and uses
    restricted builtins; this parent enforces the hard wall-clock limit and
    never imports the submission.
    """
    if timeout_s is None:
        timeout_s = WORKER_TIMEOUT_S
    task = dict(task)
    task.setdefault("cpu_seconds", max(1, int(timeout_s) - 2))
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"}
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(_WORKER_PATH)],
            input=json.dumps(task),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=env,
            cwd=str(_WORKER_PATH.parent),
        )
    except subprocess.TimeoutExpired:
        raise CapsuleEvaluationError(
            errors.E_TIMEOUT, f"submission exceeded the {timeout_s:.1f}s wall-clock limit"
        ) from None

    reply: Optional[Dict[str, Any]] = None
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith(_RESULT_MARKER):
            reply = json.loads(line[len(_RESULT_MARKER):])
            break
    if reply is None:
        rc = proc.returncode
        if rc == -signal.SIGSYS:
            _raise_evaluation_error(
                errors.E_SANDBOX_VIOLATION,
                "the kernel killed the worker for a forbidden system call while it was running the "
                "submission (opening a path, starting a program, networking or changing a file). "
                "Code that does one of those is the usual cause. If yours does not, this is a bug in "
                "the scorer: report it with the submission",
            )
        if rc in (-getattr(signal, "SIGXCPU", 24), -signal.SIGKILL):
            raise CapsuleEvaluationError(errors.E_TIMEOUT, f"worker hit its CPU limit (exit {rc})")
        if rc == -signal.SIGSEGV or "MemoryError" in proc.stderr:
            raise CapsuleEvaluationError(errors.E_RESOURCE_LIMIT, f"worker exceeded a resource limit (exit {rc})")
        tail = proc.stderr.strip().splitlines()[-1:] or ["no output"]
        raise CapsuleEvaluationError(errors.E_WORKER_CRASH, f"worker exited {rc} without a result: {tail[0][:300]}")
    if not reply.get("ok"):
        _raise_evaluation_error(reply.get("code", errors.E_WORKER_CRASH), reply.get("error", "unknown error"))
    reported = reply.get("containment") or {}
    if reported.get("kernel_filter") != "seccomp-bpf":
        # Never score a run the worker did not confirm was contained.
        raise CapsuleEvaluationError(errors.E_WORKER_CRASH, "the worker did not confirm the kernel filter was loaded")
    containment = {
        "enforced": True,
        "mode": "worker+kernel_filter",
        "static_guard": True,
        "kernel_filter": reported["kernel_filter"],
        "arch": reported.get("arch"),
        "denied_syscalls": reported.get("denied_syscalls"),
        "rlimits": reported.get("rlimits", []),
    }
    return reply["payload"], containment


def _load_submission_module(sub_path: Path, max_lines: int = 250) -> Any:
    assert_safe_submission(sub_path, max_nonempty_lines=max_lines)
    mod_name = f"wingnut_sub_{sub_path.parent.name.lower().replace('-', '_')}"
    spec = importlib.util.spec_from_file_location(mod_name, str(sub_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module spec from {sub_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Referee loading. Each capsule folder holds its own grader, capsules/CAP-xxx/referee.py:
#   INTERACTIVE: bool                       True when the simulator must call the submission
#                                           repeatedly (so it runs inside the worker).
#   REQUIRES_ISOLATION: bool (optional)     True to refuse the UNSAFE_NO_SANDBOX_ENV escape hatch.
#   prepare(meta, seed_base) -> dict        trusted parent; builds the instance (may be {}).
#   run(module, instance) -> dict           inside the sandboxed worker; calls the submission and
#                                           returns plain data (or, if INTERACTIVE, the final result).
#   score(instance, output) -> dict         trusted parent; verifies and prices the plain data.
#                                           Not defined for INTERACTIVE referees.
# The result dict carries primary_metric_name, score, lower_is_better and details.
# A referee is trusted maintainer code, like this file. See docs/referee-interface.md.
# ---------------------------------------------------------------------------
def _load_referee(cap_dir: Path) -> Any:
    ref_path = cap_dir / "referee.py"
    if not ref_path.exists():
        raise FileNotFoundError(f"Capsule {cap_dir.name} has no referee.py")
    return load_referee_module(ref_path, f"wingnut_referee_{cap_dir.name.lower().replace('-', '_')}")



# ---------------------------------------------------------------------------
# Public Dispatcher & Leaderboard Generator
# ---------------------------------------------------------------------------
def _evaluate_in_process(
    capsule_id: str, meta: Dict[str, Any], sub_path: Path, referee: Any, instance: Dict[str, Any]
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """UNSAFE: import the submission into this process. Only behind UNSAFE_NO_SANDBOX_ENV."""
    print(
        f"WARNING: {UNSAFE_NO_SANDBOX_ENV}=1. Running the {capsule_id} submission inside the scorer "
        "process with no worker and no kernel filter. This result is NOT verified.",
        file=sys.stderr,
    )
    module = _load_submission_module(sub_path, max_lines=meta.get("max_nonempty_lines", 250))
    output = referee.run(module, instance)
    res = output if referee.INTERACTIVE else referee.score(instance, output)
    return res, {
        "enforced": False,
        "mode": "UNSAFE_NO_SANDBOX",
        "static_guard": True,
        "kernel_filter": None,
        "arch": None,
        "denied_syscalls": None,
        "rlimits": [],
        "warning": (
            f"{UNSAFE_NO_SANDBOX_ENV}=1: scored inside the scorer process with no worker and no "
            "kernel filter. NOT a verified result."
        ),
    }


def _evaluate_isolated(
    capsule_id: str,
    meta: Dict[str, Any],
    sub_path: Path,
    sub_bytes: bytes,
    referee_path: Path,
    referee: Any,
    instance: Dict[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Statically check, then run the submission out-of-process and score its output."""
    assert_safe_submission(sub_path, max_nonempty_lines=meta.get("max_nonempty_lines", 250))
    unsupported = _seccomp.unsupported_reason()
    if unsupported:
        guidance = _PLATFORM_HELP
        if getattr(referee, "REQUIRES_ISOLATION", False):
            guidance = f"{capsule_id} requires an isolated worker on Linux x86_64 or aarch64."
        raise CapsuleEvaluationError(
            errors.E_WORKER_CRASH, f"cannot establish kernel isolation: {unsupported}. {guidance}"
        )
    task: Dict[str, Any] = {
        "capsule_id": capsule_id,
        "source": sub_bytes.decode("utf-8"),
        "filename": str(sub_path),
        "module_name": f"wingnut_sub_{capsule_id.lower().replace('-', '_')}",
        "referee_path": str(referee_path),
        "referee_module_name": f"wingnut_referee_{capsule_id.lower().replace('-', '_')}",
        "instance": instance,
    }
    try:
        out, containment = _run_in_worker(task)
        if referee.INTERACTIVE:
            return out, containment
        return referee.score(instance, out), containment
    except TimeoutError as exc:
        raise CapsuleEvaluationError(errors.E_TIMEOUT, str(exc)) from None
    except ValueError as exc:
        if isinstance(exc, CapsuleEvaluationError):
            raise
        raise CapsuleEvaluationError(errors.E_VERIFICATION_FAILED, str(exc)) from None


def meets_improvement_threshold(baseline: float, score: float, *, lower_is_better: bool) -> bool:
    """Compare the reported decimal scores at the inclusive 2% cutoff."""
    # Keep this parent-side dependency out of the isolated worker startup.
    from fractions import Fraction

    # For example (10.0 - 9.8) / 10.0 is just below 0.02 in binary.
    # Comparing exactly avoids both false rejections and an epsilon allowance.
    reference = Fraction(str(baseline))
    candidate = Fraction(str(score))
    gain = reference - candidate if lower_is_better else candidate - reference
    return gain * 100 >= reference * 2


def evaluate_capsule(
    capsule_id: str,
    repo_root: Path | str = ".",
    holdout_seed_offset: int = 0,
) -> Dict[str, Any]:
    root = Path(repo_root).resolve()
    cap_dir = root / "capsules" / capsule_id
    meta_path = cap_dir / "capsule.json"
    sub_path = cap_dir / "submission.py"
    referee_path = cap_dir / "referee.py"
    if not meta_path.exists() or not sub_path.exists():
        raise FileNotFoundError(f"Capsule {capsule_id} missing capsule.json or submission.py")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    champ = float(meta["champion_score"])
    if champ <= 0:
        raise ValueError("Champion score must be positive")
    sub_bytes = sub_path.read_bytes()
    sub_sha256 = hashlib.sha256(sub_bytes).hexdigest()

    referee = _load_referee(cap_dir)
    instance = referee.prepare(meta, 20261216 + holdout_seed_offset)

    if os.environ.get(UNSAFE_NO_SANDBOX_ENV) == "1":
        if getattr(referee, "REQUIRES_ISOLATION", False):
            raise CapsuleEvaluationError(errors.E_SANDBOX_VIOLATION, f"{capsule_id} requires an isolated worker")
        res, containment = _evaluate_in_process(capsule_id, meta, sub_path, referee, instance)
    else:
        res, containment = _evaluate_isolated(
            capsule_id, meta, sub_path, sub_bytes, referee_path, referee, instance
        )

    score = float(res["score"])
    rel_gain = (champ - score) / champ if res["lower_is_better"] else (score - champ) / champ
    if meets_improvement_threshold(champ, score, lower_is_better=res["lower_is_better"]):
        status = "VERIFIED_IMPROVEMENT"
    elif abs(rel_gain) <= 1e-6:
        status = "MATCHES_CHAMPION_BASELINE"
    elif rel_gain > 0:
        status = "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD"
    else:
        status = "REGRESSION_VS_CHAMPION"
    if not containment["enforced"]:
        # A score from an unsandboxed run must never read as a verified one, to
        # CI, the holdout gate or a person pasting the JSON.
        status = UNSANDBOXED_STATUS_PREFIX + status

    return {
        "capsule_id": capsule_id,
        "containment": containment,
        "track": meta["track"],
        "title": meta["title"],
        "submission_sha256": sub_sha256,
        "champion_score": champ,
        "candidate_score": score,
        "relative_improvement_pct": round(rel_gain * 100.0, 3),
        "status": status,
        "evaluation": res,
    }


def evaluate_all_capsules(repo_root: Path | str = ".", holdout_seed_offset: int = 0) -> List[Dict[str, Any]]:
    root = Path(repo_root).resolve()
    caps_dir = root / "capsules"
    cap_ids = sorted(p.name for p in caps_dir.iterdir() if p.is_dir() and (p / "capsule.json").exists())
    return [evaluate_capsule(cid, repo_root=root, holdout_seed_offset=holdout_seed_offset) for cid in cap_ids]


def render_leaderboard_markdown(repo_root: Path | str = ".") -> str:
    root = Path(repo_root).resolve()
    evals = evaluate_all_capsules(root)
    lb_path = root / "results" / "leaderboard.json"
    lb_data = json.loads(lb_path.read_text(encoding="utf-8")) if lb_path.exists() else {"entries": []}

    lines = [
        "# Wingnut Challenge Capsule Leaderboard",
        "",
        "Spend spare AI coding-agent tokens (`Claude Code`, `Codex`, `Gemini CLI`, `Cursor`) or local compute advancing open hardware architecture benchmarks. Every pull request modifying `capsules/CAP-xxx/submission.py` is scored deterministically from scratch under `wingnut_bench`'s AST sandbox and formal/holdout verifiers (`AGENTS.md`).",
        "",
        "> **Note on rewards:** Right now Wingnut is an open benchmark and scoreboard--there are no bounties, points, or funding pledges attached. Every merged improvement is permanently credited on this leaderboard and in git history. If the project gets enough real traffic and active contributors, I plan to add a concrete reward system later.",
        "",
        "## Active Challenge Capsules",
        "",
        "| Capsule | Track | Challenge & Physical Constraint | Objective Metric (Lower = Better) | Best Score | Champion |",
        "| :--- | :--- | :--- | :--- | :---: | :--- |",
    ]
    active_crowns: Dict[str, int] = {}
    for ev in evals:
        meta = json.loads((root / "capsules" / ev["capsule_id"] / "capsule.json").read_text(encoding="utf-8"))
        champ_handle = meta["champion_handle"]
        active_crowns[champ_handle] = active_crowns.get(champ_handle, 0) + 1
        lines.append(
            f"| `{ev['capsule_id']}` | `{ev['track']}` | {ev['title']} | `{ev['evaluation']['primary_metric_name']}` | "
            f"**{ev['champion_score']}** | `@{champ_handle}` |"
        )

    lines.extend(
        [
            "",
            "## Contributors",
            "",
            "| Rank | Contributor | Active Crowns | Merged Records | Best Single Gain |",
            "| :---: | :--- | :---: | :---: | :---: |",
        ]
    )
    stats: Dict[str, List[float]] = {}
    for handle, crowns in active_crowns.items():
        stats[handle] = [float(crowns), 0.0, 0.0]

    for entry in lb_data.get("entries", []):
        h = entry["github_handle"]
        if h not in stats:
            stats[h] = [float(active_crowns.get(h, 0)), 0.0, 0.0]
        stats[h][1] += 1.0
        gain = entry.get("improvement_pct")
        if gain is not None and float(gain) > stats[h][2]:
            stats[h][2] = float(gain)

    ranked = sorted(
        stats.items(),
        key=lambda kv: (-int(kv[1][0]), -int(kv[1][1]), -kv[1][2], kv[0]),
    )
    for rank, (handle, (crowns, records, best_gain)) in enumerate(ranked, start=1):
        gain_str = f"+{best_gain:.1f}%" if best_gain > 0 else "Baseline"
        lines.append(f"| {rank} | `@{handle}` | **{int(crowns)}** | {int(records)} | {gain_str} |")

    research = lb_data.get("research_contributions", [])
    if research:
        lines.extend([
            "",
            "## Research Contributions",
            "",
            "Verified findings and verifier fixes are credited separately from capsule rankings.",
            "",
        ])
        for entry in sorted(research, key=lambda e: (e["timestamp_utc"], e["record_id"])):
            lines.append(
                f"- `@{entry['github_handle']}` — {entry['summary']} "
                f"({entry['reference']})."
            )

    restatements = lb_data.get("restatements", [])
    if restatements:
        lines.extend([
            "",
            "## Restated Scores",
            "",
            "Scores below were restated after a verifier correction. The original records above and in "
            "`results/leaderboard.json` are kept unchanged; the figures that were published then are shown here.",
            "",
        ])
        for entry in sorted(restatements, key=lambda e: (e["date"], e["capsule_id"])):
            lines.append(
                f"- `{entry['capsule_id']}` ({entry['date']}): {entry['summary']} "
                f"Champion {entry['old_champion_score']} -> {entry['new_champion_score']}; "
                f"baseline {entry['old_baseline_score']} -> {entry['new_baseline_score']}. "
                f"({entry['reference']})"
            )

    lines.append("")
    return "\n".join(lines)
