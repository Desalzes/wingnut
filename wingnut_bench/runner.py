"""Deterministic zero-trust evaluator for Wingnut Challenge Capsules (CAP-001..003 and CAP-006).

Verifies:
1. Static AST sandbox safety (`wingnut_bench.sandbox_guard`) before import.
2. Exact mathematical equivalence:
   - CAP-001: Symbolic bilinear polynomial identity over ALL 2^512 256-bit input pairs
     AND physical signed 18-bit [-131072, +131071] Lattice ECP5 MULT18X18D range bounds.
   - CAP-002: Dual-queue NVMe (io_uring) + PCIe (DDR5->VRAM) MoE simulation across
     skewed, mid-stream topic shift, and uniform routing regimes with hard capacity checks.
   - CAP-003: Exhaustive 65,536-row (all 2^16 inputs) bit-parallel truth-table formal
     equivalence checking of synthesized 4-input FPGA LUT4 netlists.
   - CAP-006: Exhaustive verification of three EPFL AIGs mapped to LUT4 networks.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import random
import signal
import subprocess
import sys
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from . import _seccomp, cap006, errors
from .errors import CapsuleEvaluationError
from .sandbox_guard import SandboxViolationError, assert_safe_submission

CAP001_MAX_NODES = 4000
CAP003_MAX_LUTS = 2000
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
# CAP-001 Verifier: 16-Limb (256-Bit) -> Signed 18x18 DSP Bilinear Circuit
# Cost weights. A wide product add (ADD_P/SUB_P, ~40-bit) is priced at 2.1x a narrow limb add
# (ADD_A/SUB_A/ADD_B/SUB_B, ~18-bit). The 2.1 is 21 CCU2C / 10 CCU2C from
# docs/cost-model-validation.md and was NOT re-measured; it needs the pinned synthesis toolchain.
CAP001_DSP_WEIGHT = 120.0
CAP001_NARROW_ADD_WEIGHT = 1.0
CAP001_WIDE_ADD_WEIGHT = 2.1
# ---------------------------------------------------------------------------
def _verify_and_score_cap001(module: Any, cap_meta: Dict[str, Any]) -> Dict[str, Any]:
    if not hasattr(module, "build_mul16_circuit"):
        raise ValueError("submission.py must define build_mul16_circuit()")

    t0 = time.perf_counter()
    nodes, outputs = module.build_mul16_circuit()
    elapsed_s = time.perf_counter() - t0
    return _score_cap001_circuit(nodes, outputs, elapsed_s)


def _score_cap001_circuit(nodes: Any, outputs: Any, elapsed_s: float) -> Dict[str, Any]:
    """Verify and score a CAP-001 bilinear DAG given as plain data (no submission code runs here)."""
    if elapsed_s > 5.0:
        raise TimeoutError(f"build_mul16_circuit() took {elapsed_s:.2f}s > 5.0s limit")

    if not isinstance(nodes, list) or not isinstance(outputs, list) or len(outputs) != 31:
        raise ValueError("Must return (nodes: list, outputs: list of 31 wire indices for c_0..c_30)")
    if len(nodes) > 4000:
        raise ValueError(f"Circuit too large: {len(nodes)} nodes > 4000 max")

    # Wire representation:
    # - A-linear wire: ("A", tuple of 16 integer coefficients alpha_0..alpha_15)
    # - B-linear wire: ("B", tuple of 16 integer coefficients beta_0..beta_15)
    # - P-bilinear wire: ("P", tuple of 256 integer coefficients M[i*16 + j] for a_i * b_j)
    wires: List[Tuple[str, Tuple[int, ...]]] = []
    for i in range(16):
        vec = [0] * 16
        vec[i] = 1
        wires.append(("A", tuple(vec)))
    for j in range(16):
        vec = [0] * 16
        vec[j] = 1
        wires.append(("B", tuple(vec)))

    dsp18_muls = 0
    add_sub_ops = 0
    narrow_add_ops = 0
    wide_add_ops = 0
    max_dsp_input_mag = 0

    for idx, node in enumerate(nodes):
        if not isinstance(node, tuple) or len(node) != 3:
            raise ValueError(f"Node {idx} malformed: {node}")
        op, u, v = node
        cur_len = len(wires)
        if not (isinstance(u, int) and isinstance(v, int) and 0 <= u < cur_len and 0 <= v < cur_len):
            raise ValueError(f"Node {idx} ({op}) references invalid wire index ({u}, {v}) >= {cur_len}")

        ku, vu = wires[u]
        kv, vv = wires[v]

        if op in ("ADD_A", "SUB_A"):
            if ku != "A" or kv != "A":
                raise ValueError(f"Node {idx} ({op}) requires two A-linear wires")
            sgn = 1 if op == "ADD_A" else -1
            wires.append(("A", tuple(vu[k] + sgn * vv[k] for k in range(16))))
            add_sub_ops += 1
            narrow_add_ops += 1
        elif op in ("ADD_B", "SUB_B"):
            if ku != "B" or kv != "B":
                raise ValueError(f"Node {idx} ({op}) requires two B-linear wires")
            sgn = 1 if op == "ADD_B" else -1
            wires.append(("B", tuple(vu[k] + sgn * vv[k] for k in range(16))))
            add_sub_ops += 1
            narrow_add_ops += 1
        elif op == "MUL18":
            if ku != "A" or kv != "B":
                raise ValueError(f"Node {idx} (MUL18) requires (A-wire, B-wire), got ({ku}, {kv})")
            # Exact worst-case signed range over a_i, b_j in [0, 65535] for ECP5 MULT18X18D [-131072, 131071]
            a_max = sum(c * 65535 for c in vu if c > 0)
            a_min = sum(c * 65535 for c in vu if c < 0)
            b_max = sum(c * 65535 for c in vv if c > 0)
            b_min = sum(c * 65535 for c in vv if c < 0)
            if a_max > 131071 or a_min < -131072 or b_max > 131071 or b_min < -131072:
                raise ValueError(
                    f"Node {idx} (MUL18) overflows signed 18-bit MULT18X18D [-131072, 131071]: "
                    f"A_range=[{a_min}, {a_max}], B_range=[{b_min}, {b_max}]"
                )
            max_dsp_input_mag = max(max_dsp_input_mag, abs(a_max), abs(a_min), abs(b_max), abs(b_min))
            mat = [0] * 256
            for i in range(16):
                ai = vu[i]
                if ai:
                    base = i * 16
                    for j in range(16):
                        if vv[j]:
                            mat[base + j] = ai * vv[j]
            wires.append(("P", tuple(mat)))
            dsp18_muls += 1
        elif op in ("ADD_P", "SUB_P"):
            if ku != "P" or kv != "P":
                raise ValueError(f"Node {idx} ({op}) requires two P-bilinear wires")
            sgn = 1 if op == "ADD_P" else -1
            wires.append(("P", tuple(vu[k] + sgn * vv[k] for k in range(256))))
            add_sub_ops += 1
            wide_add_ops += 1
        else:
            raise ValueError(f"Unsupported op '{op}' at node {idx}")

    # Formal algebraic check: output k in 0..30 MUST equal sum_{i+j == k} 1 * a_i * b_j and 0 elsewhere!
    for deg_k, out_idx in enumerate(outputs):
        if not (isinstance(out_idx, int) and 0 <= out_idx < len(wires)):
            raise ValueError(f"Invalid output wire index {out_idx} for degree {deg_k}")
        kind, mat = wires[out_idx]
        if kind != "P":
            raise ValueError(f"Output c_{deg_k} is not a P-bilinear wire")
        for i in range(16):
            for j in range(16):
                expected = 1 if (i + j == deg_k) else 0
                actual = mat[i * 16 + j]
                if actual != expected:
                    raise ValueError(
                        f"Algebraic mismatch on c_{deg_k} for term a_{i}*b_{j}: "
                        f"expected {expected}, got {actual}"
                    )

    composite_cost = (
        CAP001_DSP_WEIGHT * dsp18_muls
        + CAP001_NARROW_ADD_WEIGHT * narrow_add_ops
        + CAP001_WIDE_ADD_WEIGHT * wide_add_ops
    )
    return {
        "primary_metric_name": "composite_dsp_lut_cost",
        "score": round(composite_cost, 4),
        "lower_is_better": True,
        "details": {
            "dsp18_muls": dsp18_muls,
            "add_sub_ops": add_sub_ops,
            "narrow_add_ops": narrow_add_ops,
            "wide_add_ops": wide_add_ops,
            "max_dsp_input_magnitude": max_dsp_input_mag,
            "formal_512bit_identity_proved": True,
            "eval_wall_ms": round(elapsed_s * 1e3, 2),
        },
    }


# ---------------------------------------------------------------------------
# CAP-002 Verifier: Dual-Queue NVMe (io_uring) + PCIe MoE Prefetch Policy
# ---------------------------------------------------------------------------
def _gen_cap002_regime_trace(
    num_layers: int,
    experts_per_layer: int,
    top_k: int,
    num_tokens: int,
    regime: str,
    seed: int,
) -> List[List[Tuple[Tuple[int, ...], List[Tuple[int, float]]]]]:
    """Generate [(true_experts, noisy_router_candidates_with_confidence)] per (token, layer)."""
    rng = random.Random(seed)
    ranks_a = []
    ranks_b = []
    for _ in range(num_layers):
        ra = list(range(1, experts_per_layer + 1))
        rb = list(range(1, experts_per_layer + 1))
        rng.shuffle(ra)
        rng.shuffle(rb)
        ranks_a.append(ra)
        ranks_b.append(rb)

    alpha = 1.18 if regime == "skewed" else (0.95 if regime == "phase_shift" else 0.0)
    data = []
    for t_idx in range(num_tokens):
        tok_steps = []
        use_b = regime == "phase_shift" and (t_idx >= num_tokens // 2)
        for layer in range(num_layers):
            ranks = ranks_b[layer] if use_b else ranks_a[layer]
            weights = [1.0 / (r ** alpha) for r in ranks]
            avail_ids = list(range(experts_per_layer))
            avail_w = list(weights)
            chosen: List[int] = []
            for _ in range(top_k):
                pick = rng.choices(avail_ids, weights=avail_w, k=1)[0]
                pos = avail_ids.index(pick)
                chosen.append(pick)
                avail_ids.pop(pos)
                avail_w.pop(pos)
            true_set = tuple(sorted(chosen))

            # Synthesize noisy MTP draft top-6 predictions with calibrated confidence scores
            preds: Dict[int, float] = {}
            for e_id in true_set:
                if rng.random() < 0.76:
                    preds[e_id] = round(rng.uniform(0.62, 0.96), 3)
                else:
                    decoy = rng.randrange(experts_per_layer)
                    preds[decoy] = max(preds.get(decoy, 0.0), round(rng.uniform(0.35, 0.74), 3))
            while len(preds) < top_k + 2:
                decoy = rng.randrange(experts_per_layer)
                if decoy not in preds:
                    preds[decoy] = round(rng.uniform(0.18, 0.58), 3)
            ranked_preds = sorted(preds.items(), key=lambda kv: (-kv[1], kv[0]))
            tok_steps.append((true_set, ranked_preds))
        data.append(tok_steps)
    return data


def _verify_and_score_cap002(module: Any, cap_meta: Dict[str, Any], seed_base: int = 20261216) -> Dict[str, Any]:
    if not hasattr(module, "MoETierPolicy"):
        raise ValueError("submission.py must define class MoETierPolicy")

    num_layers = 24
    experts_per_layer = 48
    top_k = 4
    vram_cap = 288  # 25% of 1,152 experts
    ram_cap = 576   # 50% of 1,152 experts
    expert_mib = 2.5
    ram_to_vram_us = (expert_mib * 1024 * 1024 / (24.0 * 1e9)) * 1e6     # ~109.2 us
    nvme_to_ram_us = 75.0 + (expert_mib * 1024 * 1024 / (5.8 * 1e9)) * 1e6  # ~527.0 us
    compute_us = 135.0

    t0 = time.perf_counter()
    regime_scores: Dict[str, float] = {}
    regime_details: Dict[str, Any] = {}

    for r_idx, regime in enumerate(("skewed", "phase_shift", "uniform")):
        trace = _gen_cap002_regime_trace(
            num_layers, experts_per_layer, top_k, num_tokens=96, regime=regime, seed=seed_base + r_idx * 101
        )
        policy = module.MoETierPolicy(
            num_layers=num_layers,
            experts_per_layer=experts_per_layer,
            vram_capacity=vram_cap,
            ram_capacity=ram_cap,
        )

        all_keys = [(l, e) for l in range(num_layers) for e in range(experts_per_layer)]
        vram_res: "OrderedDict[Tuple[int, int], None]" = OrderedDict((k, None) for k in all_keys[:vram_cap])
        ram_res: "OrderedDict[Tuple[int, int], None]" = OrderedDict(
            (k, None) for k in all_keys[vram_cap : vram_cap + ram_cap]
        )

        # Dual decoupled hardware DMA clocks!
        clock_us = 0.0
        nvme_queue_free_us = 0.0
        pcie_queue_free_us = 0.0
        ram_inflight: Dict[Tuple[int, int], float] = {}
        vram_inflight: Dict[Tuple[int, int], float] = {}
        total_stall_us = 0.0
        wasted_pcie_transfers = 0
        useful_prefetches = 0

        flat_steps = [
            (l_idx, exps, preds)
            for tok in trace
            for l_idx, (exps, preds) in enumerate(tok)
        ]

        def _insert_ram(k: Tuple[int, int]) -> None:
            if k in ram_res or k in vram_res:
                return
            while len(ram_res) >= ram_cap:
                victim = policy.choose_ram_victim(tuple(ram_res.keys()))
                if victim not in ram_res:
                    victim = next(iter(ram_res))
                del ram_res[victim]
                # Evicted entries cannot remain eligible for DDR5 hits. The
                # NVMe queue clock still accounts for the already-issued I/O.
                ram_inflight.pop(victim, None)
            ram_res[k] = None

        def _insert_vram(k: Tuple[int, int]) -> None:
            if k in vram_res:
                vram_res.move_to_end(k)
                return
            if k in ram_res:
                del ram_res[k]
            evicted: List[Tuple[int, int]] = []
            while len(vram_res) >= vram_cap:
                victim = policy.choose_vram_victim(tuple(vram_res.keys()))
                if victim not in vram_res:
                    victim = next(iter(vram_res))
                del vram_res[victim]
                evicted.append(victim)
            vram_res[k] = None
            for ev in evicted:
                _insert_ram(ev)

        used_future_keys: Set[Tuple[int, Tuple[int, int]]] = set()

        for s_idx, (l_idx, true_exps, _preds) in enumerate(flat_steps):
            # Retire completed inflight transfers that landed before or during demand check
            layer_ready_us = clock_us
            for e_id in true_exps:
                key = (l_idx, e_id)
                if key in vram_res:
                    vram_res.move_to_end(key)
                elif key in vram_inflight:
                    ready_t = vram_inflight.pop(key)
                    useful_prefetches += 1
                    layer_ready_us = max(layer_ready_us, ready_t)
                    _insert_vram(key)
                elif key in ram_res or key in ram_inflight:
                    ram_ready = ram_inflight.pop(key, clock_us)
                    start_pcie = max(clock_us, ram_ready, pcie_queue_free_us)
                    fin_pcie = start_pcie + ram_to_vram_us
                    pcie_queue_free_us = fin_pcie
                    layer_ready_us = max(layer_ready_us, fin_pcie)
                    _insert_vram(key)
                else:
                    start_nvme = max(clock_us, nvme_queue_free_us)
                    fin_nvme = start_nvme + nvme_to_ram_us
                    nvme_queue_free_us = fin_nvme
                    start_pcie = max(fin_nvme, pcie_queue_free_us)
                    fin_pcie = start_pcie + ram_to_vram_us
                    pcie_queue_free_us = fin_pcie
                    layer_ready_us = max(layer_ready_us, fin_pcie)
                    _insert_vram(key)

            # Expire unconsumed VRAM prefetches targeted at this step as wasted PCIe transfers
            stale_vram = [k for k in list(vram_inflight.keys()) if k[0] == l_idx]
            for sk in stale_vram:
                vram_inflight.pop(sk)
                wasted_pcie_transfers += 1

            total_stall_us += max(0.0, layer_ready_us - clock_us)
            comp_start = layer_ready_us
            comp_end = comp_start + compute_us

            policy.observe_step(layer_idx=l_idx, active_experts=true_exps)

            # Build 6-step lookahead window of noisy router predictions
            lookahead = []
            for la in range(1, 7):
                if s_idx + la < len(flat_steps):
                    fl, _, fpreds = flat_steps[s_idx + la]
                    lookahead.append((la, fl, tuple(fpreds)))

            nvme_reqs, pcie_reqs = policy.plan_prefetches(
                lookahead=tuple(lookahead),
                vram_resident=frozenset(vram_res.keys()),
                ram_resident=frozenset(ram_res.keys()),
                nvme_queue_backlog_us=max(0.0, nvme_queue_free_us - comp_start),
                pcie_queue_backlog_us=max(0.0, pcie_queue_free_us - comp_start),
            )

            # Enqueue up to 4 NVMe->DDR5 io_uring prefetches & 4 DDR5->VRAM PCIe prefetches per step
            for nk in list(nvme_reqs)[:4]:
                if nk in vram_res or nk in ram_res or nk in ram_inflight or nk in vram_inflight:
                    continue
                st = max(comp_start, nvme_queue_free_us)
                nvme_queue_free_us = st + nvme_to_ram_us
                ram_inflight[nk] = nvme_queue_free_us
                _insert_ram(nk)

            for pk in list(pcie_reqs)[:4]:
                if pk in vram_res or pk in vram_inflight:
                    continue
                if pk in ram_res or pk in ram_inflight:
                    r_ready = ram_inflight.pop(pk, comp_start)
                    st = max(comp_start, r_ready, pcie_queue_free_us)
                    pcie_queue_free_us = st + ram_to_vram_us
                    vram_inflight[pk] = pcie_queue_free_us

            clock_us = comp_end
            if len(vram_res) > vram_cap or len(ram_res) > ram_cap:
                raise RuntimeError("Cache capacity invariant violated")

        elapsed_check = time.perf_counter() - t0
        if elapsed_check > 5.0:
            raise TimeoutError(f"CAP-002 evaluation exceeded 5.0s budget ({elapsed_check:.2f}s)")

        tokens = len(trace)
        stall_ms_tok = (total_stall_us / 1e3) / tokens
        total_ms_tok = ((total_stall_us + len(flat_steps) * compute_us) / 1e3) / tokens
        wasted_gib_per_100 = ((wasted_pcie_transfers * expert_mib) / 1024.0) * (100.0 / tokens)
        # Penalize PCIe bus thrashing
        penalized_ms = total_ms_tok + 0.35 * wasted_gib_per_100
        regime_scores[regime] = penalized_ms
        regime_details[regime] = {
            "stall_ms_per_tok": round(stall_ms_tok, 4),
            "total_ms_per_tok": round(total_ms_tok, 4),
            "wasted_pcie_gib_per_100_tok": round(wasted_gib_per_100, 4),
            "useful_vram_prefetches": useful_prefetches,
            "penalized_ms": round(penalized_ms, 4),
        }

    # Weighted composite across skewed (50%), phase-shift (30%), and uniform stress (20%)
    composite = (
        0.50 * regime_scores["skewed"]
        + 0.30 * regime_scores["phase_shift"]
        + 0.20 * regime_scores["uniform"]
    )
    return {
        "primary_metric_name": "weighted_penalized_ms_per_token",
        "score": round(composite, 4),
        "lower_is_better": True,
        "details": {
            "regimes": regime_details,
            "eval_wall_ms": round((time.perf_counter() - t0) * 1e3, 2),
        },
    }


# ---------------------------------------------------------------------------
# CAP-003 Verifier: 16-Variable Multi-Output ANF -> LUT4 Exhaustive Synthesis
# ---------------------------------------------------------------------------
def _generate_cap003_anf_target(seed_base: int = 20261216) -> Tuple[int, List[List[Tuple[int, ...]]]]:
    """Deterministic 16-variable, 6-output degree-4 algebraic ANF system (78 monomials).

    `seed_base` selects the instance. The default is the public development
    system; maintainer CI re-scores pull requests on rotated holdout seeds so a
    schedule hardcoded to one published instance cannot pass as general synthesis.
    """
    rng = random.Random(seed_base)
    num_vars = 16
    outputs: List[List[Tuple[int, ...]]] = []
    shared_quads = [tuple(sorted(rng.sample(range(num_vars), 4))) for _ in range(10)]
    shared_triples = [tuple(sorted(rng.sample(range(num_vars), 3))) for _ in range(10)]
    shared_pairs = [tuple(sorted(rng.sample(range(num_vars), 2))) for _ in range(8)]

    for out_idx in range(6):
        terms: Set[Tuple[int, ...]] = set()
        for q in rng.sample(shared_quads, 5):
            terms.add(q)
        for tr in rng.sample(shared_triples, 5):
            terms.add(tr)
        for pr in rng.sample(shared_pairs, 4):
            terms.add(pr)
        terms.add((out_idx % num_vars,))
        terms.add(((out_idx * 3 + 5) % num_vars,))
        outputs.append(sorted(terms))
    return num_vars, outputs


def _build_16var_primary_truth_tables() -> List[int]:
    """Construct 65,536-bit integer truth tables for primary inputs x_0..x_15."""
    full_mask = (1 << 65536) - 1
    tables: List[int] = []
    for var_i in range(16):
        block = 1 << var_i
        period = block << 1
        # Build 16-bit seed pattern and double up to 65,536 bits
        pat = 0
        if period <= 64:
            unit = ((1 << block) - 1) << block
            cur_len = period
            pat = unit
            while cur_len < 65536:
                pat |= pat << cur_len
                cur_len <<= 1
        else:
            unit = ((1 << block) - 1) << block
            cur_len = period
            pat = unit
            while cur_len < 65536:
                pat |= pat << cur_len
                cur_len <<= 1
        tables.append(pat & full_mask)
    return tables


def _verify_and_score_cap003(
    module: Any, cap_meta: Dict[str, Any], seed_base: int = 20261216
) -> Dict[str, Any]:
    if not hasattr(module, "synthesize_lut4_netlist"):
        raise ValueError("submission.py must define synthesize_lut4_netlist(num_vars, output_anf)")

    num_vars, output_anf = _generate_cap003_anf_target(seed_base)
    t0 = time.perf_counter()
    luts, out_wires = module.synthesize_lut4_netlist(
        num_vars, [list(terms) for terms in output_anf]
    )
    elapsed_s = time.perf_counter() - t0
    return _score_cap003_netlist(num_vars, output_anf, luts, out_wires, elapsed_s)


def _score_cap003_netlist(
    num_vars: int,
    output_anf: List[List[Tuple[int, ...]]],
    luts: Any,
    out_wires: Any,
    elapsed_s: float,
) -> Dict[str, Any]:
    """Verify and score a CAP-003 LUT4 netlist given as plain data (no submission code runs here)."""
    if elapsed_s > 5.0:
        raise TimeoutError(f"synthesize_lut4_netlist() exceeded 5.0s limit ({elapsed_s:.2f}s)")

    if not isinstance(luts, list) or not isinstance(out_wires, list) or len(out_wires) != len(output_anf):
        raise ValueError("Must return (luts: list, out_wires: list matching number of ANF outputs)")
    if len(luts) > 2000:
        raise ValueError(f"Too many LUT4 gates: {len(luts)} > 2000")

    full_mask = (1 << 65536) - 1
    var_tt = _build_16var_primary_truth_tables()

    # Compute exact golden 65,536-bit truth tables from the ANF polynomial definition
    golden_tt: List[int] = []
    for terms in output_anf:
        acc = 0
        for mon in terms:
            prod = full_mask
            for v in mon:
                prod &= var_tt[v]
            acc ^= prod
        golden_tt.append(acc)

    # Wire 0..15 = x_0..x_15; Wire 16 = constant 0; Wire 17.. = LUT4 outputs
    wire_tt: List[int] = list(var_tt) + [0]
    wire_depth: List[int] = [0] * (num_vars + 1)

    for g_idx, gate in enumerate(luts):
        if not isinstance(gate, tuple) or len(gate) != 5:
            raise ValueError(f"LUT4 gate {g_idx} must be (in0, in1, in2, in3, mask16)")
        i0, i1, i2, i3, mask16 = gate
        cur_w = len(wire_tt)
        for pin in (i0, i1, i2, i3):
            if not (isinstance(pin, int) and 0 <= pin < cur_w):
                raise ValueError(f"LUT4 gate {g_idx} references invalid wire {pin} >= {cur_w}")
        if not (isinstance(mask16, int) and 0 <= mask16 <= 0xFFFF):
            raise ValueError(f"LUT4 gate {g_idx} mask16 out of [0, 0xFFFF]: {mask16}")

        t0_w, t1_w, t2_w, t3_w = wire_tt[i0], wire_tt[i1], wire_tt[i2], wire_tt[i3]
        nt0, nt1, nt2, nt3 = full_mask ^ t0_w, full_mask ^ t1_w, full_mask ^ t2_w, full_mask ^ t3_w

        out_val = 0
        for idx16 in range(16):
            if (mask16 >> idx16) & 1:
                m = (t0_w if (idx16 & 1) else nt0)
                m &= (t1_w if (idx16 & 2) else nt1)
                m &= (t2_w if (idx16 & 4) else nt2)
                m &= (t3_w if (idx16 & 8) else nt3)
                out_val |= m

        wire_tt.append(out_val)
        d = 1 + max(wire_depth[i0], wire_depth[i1], wire_depth[i2], wire_depth[i3])
        wire_depth.append(d)

    max_depth = 0
    for out_i, w_idx in enumerate(out_wires):
        if not (isinstance(w_idx, int) and 0 <= w_idx < len(wire_tt)):
            raise ValueError(f"Invalid output wire {w_idx} for output {out_i}")
        if wire_tt[w_idx] != golden_tt[out_i]:
            diff_bit = (wire_tt[w_idx] ^ golden_tt[out_i])
            first_bad = (diff_bit & -diff_bit).bit_length() - 1
            raise ValueError(
                f"Formal 2^16 equivalence FAILED on output {out_i} at input vector 0x{first_bad:04x}"
            )
        max_depth = max(max_depth, wire_depth[w_idx])

    lut_count = len(luts)
    area_delay_score = float(lut_count * (10 + max_depth))
    return {
        "primary_metric_name": "lut4_area_delay_product",
        "score": round(area_delay_score, 4),
        "lower_is_better": True,
        "details": {
            "lut4_count": lut_count,
            "critical_path_lut_depth": max_depth,
            "exhaustive_65536_vectors_verified": True,
            "eval_wall_ms": round(elapsed_s * 1e3, 2),
        },
    }


# ---------------------------------------------------------------------------
# Public Dispatcher & Leaderboard Generator
# ---------------------------------------------------------------------------
def _evaluate_in_process(
    capsule_id: str, meta: Dict[str, Any], sub_path: Path, holdout_seed_offset: int
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """UNSAFE: import the submission into this process. Only behind UNSAFE_NO_SANDBOX_ENV."""
    print(
        f"WARNING: {UNSAFE_NO_SANDBOX_ENV}=1. Running the {capsule_id} submission inside the scorer "
        "process with no worker and no kernel filter. This result is NOT verified.",
        file=sys.stderr,
    )
    module = _load_submission_module(sub_path, max_lines=meta.get("max_nonempty_lines", 250))
    seed_base = 20261216 + holdout_seed_offset
    if capsule_id == "CAP-001":
        res = _verify_and_score_cap001(module, meta)
    elif capsule_id == "CAP-002":
        res = _verify_and_score_cap002(module, meta, seed_base=seed_base)
    elif capsule_id == "CAP-003":
        res = _verify_and_score_cap003(module, meta, seed_base=seed_base)
    else:
        raise ValueError(f"Unknown capsule_id: {capsule_id}")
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
    holdout_seed_offset: int,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Statically check, then run the submission out-of-process and score its output."""
    if capsule_id not in ("CAP-001", "CAP-002", "CAP-003", "CAP-006"):
        raise ValueError(f"Unknown capsule_id: {capsule_id}")
    assert_safe_submission(sub_path, max_nonempty_lines=meta.get("max_nonempty_lines", 250))
    unsupported = _seccomp.unsupported_reason()
    if unsupported:
        raise CapsuleEvaluationError(
            errors.E_WORKER_CRASH, f"cannot establish kernel isolation: {unsupported}. {_PLATFORM_HELP}"
        )
    task: Dict[str, Any] = {
        "capsule_id": capsule_id,
        "source": sub_bytes.decode("utf-8"),
        "filename": str(sub_path),
        "module_name": f"wingnut_sub_{capsule_id.lower().replace('-', '_')}",
    }
    seed_base = 20261216 + holdout_seed_offset
    try:
        if capsule_id == "CAP-001":
            out, containment = _run_in_worker(task)
            nodes = [tuple(n) if isinstance(n, list) else n for n in out["nodes"]]
            return _score_cap001_circuit(nodes, list(out["outputs"]), float(out["elapsed_s"])), containment
        if capsule_id == "CAP-002":
            task.update(meta=meta, seed_base=seed_base)
            return _run_in_worker(task)
        if capsule_id == "CAP-006":
            graphs = cap006.prepare(holdout_seed_offset)
            task.update(graphs=graphs)
            out, containment = _run_in_worker(task)
            return cap006.score(graphs, out), containment
        num_vars, output_anf = _generate_cap003_anf_target(seed_base)
        task.update(num_vars=num_vars, output_anf=[[list(m) for m in terms] for terms in output_anf])
        out, containment = _run_in_worker(task)
        luts = [tuple(g) if isinstance(g, list) else g for g in out["luts"]]
        scored = _score_cap003_netlist(num_vars, output_anf, luts, list(out["out_wires"]), float(out["elapsed_s"]))
        return scored, containment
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
    if not meta_path.exists() or not sub_path.exists():
        raise FileNotFoundError(f"Capsule {capsule_id} missing capsule.json or submission.py")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    champ = float(meta["champion_score"])
    if champ <= 0:
        raise ValueError("Champion score must be positive")
    sub_bytes = sub_path.read_bytes()
    sub_sha256 = hashlib.sha256(sub_bytes).hexdigest()

    if os.environ.get(UNSAFE_NO_SANDBOX_ENV) == "1":
        if capsule_id == "CAP-006":
            raise CapsuleEvaluationError(errors.E_SANDBOX_VIOLATION, "CAP-006 requires an isolated worker")
        res, containment = _evaluate_in_process(capsule_id, meta, sub_path, holdout_seed_offset)
    else:
        res, containment = _evaluate_isolated(capsule_id, meta, sub_path, sub_bytes, holdout_seed_offset)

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
