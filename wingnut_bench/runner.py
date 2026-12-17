"""Deterministic zero-trust evaluator for Wingnut Challenge Capsules (CAP-001..003, CAP-006).

Verifies:
1. Static AST sandbox safety (`wingnut_bench.sandbox_guard`) before import.
2. Exact mathematical equivalence:
   - CAP-001: Symbolic bilinear polynomial identity over ALL 2^512 256-bit input pairs
     AND physical signed 18-bit [-131072, +131071] Lattice ECP5 MULT18X18D range bounds.
   - CAP-002: Dual-queue NVMe (io_uring) + PCIe (DDR5->VRAM) MoE simulation across
     skewed, mid-stream topic shift, and uniform routing regimes with hard capacity checks.
   - CAP-003: Exhaustive 65,536-row (all 2^16 inputs) bit-parallel truth-table formal
     equivalence checking of synthesized 4-input FPGA LUT4 netlists.
   - CAP-006: Exhaustive bit-parallel equivalence checking on MIT-licensed EPFL
     combinational control benchmarks (ctrl, int2float, cavlc) mapped to LUT4 DAGs.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from .epfl_aiger import (
    build_primary_truth_tables,
    eval_aig_truth_tables,
    load_binary_aig,
    permute_aig_npn,
)
from .sandbox_guard import assert_safe_submission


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
# ---------------------------------------------------------------------------
def _verify_and_score_cap001(module: Any, cap_meta: Dict[str, Any]) -> Dict[str, Any]:
    if not hasattr(module, "build_mul16_circuit"):
        raise ValueError("submission.py must define build_mul16_circuit()")

    t0 = time.perf_counter()
    nodes, outputs = module.build_mul16_circuit()
    elapsed_s = time.perf_counter() - t0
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
        elif op in ("ADD_B", "SUB_B"):
            if ku != "B" or kv != "B":
                raise ValueError(f"Node {idx} ({op}) requires two B-linear wires")
            sgn = 1 if op == "ADD_B" else -1
            wires.append(("B", tuple(vu[k] + sgn * vv[k] for k in range(16))))
            add_sub_ops += 1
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

    composite_cost = float(120 * dsp18_muls + add_sub_ops)
    return {
        "primary_metric_name": "composite_dsp_lut_cost",
        "score": round(composite_cost, 4),
        "lower_is_better": True,
        "details": {
            "dsp18_muls": dsp18_muls,
            "add_sub_ops": add_sub_ops,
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
    return build_primary_truth_tables(16)


def _verify_lut4_netlist(
    num_vars: int,
    golden_tt: List[int],
    luts: Any,
    out_wires: Any,
    *,
    max_luts: int = 2000,
    var_tt: List[int] | None = None,
) -> Tuple[int, int]:
    """Verify a LUT4 DAG exhaustively over all 2^num_vars inputs and return (lut4_count, max_depth)."""
    if not isinstance(luts, list) or not isinstance(out_wires, list) or len(out_wires) != len(golden_tt):
        raise ValueError("Must return (luts: list, out_wires: list matching number of outputs)")
    if len(luts) > max_luts:
        raise ValueError(f"Too many LUT4 gates: {len(luts)} > {max_luts}")

    nrows = 1 << num_vars
    full_mask = (1 << nrows) - 1
    base_tt = list(var_tt) if var_tt is not None else build_primary_truth_tables(num_vars)

    # Wire 0..num_vars-1 = x_0..x_{num_vars-1}; Wire num_vars = constant 0; Wire num_vars+1.. = LUT4 outputs
    wire_tt: List[int] = list(base_tt) + [0]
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
                m = t0_w if (idx16 & 1) else nt0
                m &= t1_w if (idx16 & 2) else nt1
                m &= t2_w if (idx16 & 4) else nt2
                m &= t3_w if (idx16 & 8) else nt3
                out_val |= m

        wire_tt.append(out_val)
        d = 1 + max(wire_depth[i0], wire_depth[i1], wire_depth[i2], wire_depth[i3])
        wire_depth.append(d)

    max_depth = 0
    for out_i, w_idx in enumerate(out_wires):
        if not (isinstance(w_idx, int) and 0 <= w_idx < len(wire_tt)):
            raise ValueError(f"Invalid output wire {w_idx} for output {out_i}")
        if wire_tt[w_idx] != golden_tt[out_i]:
            diff_bit = wire_tt[w_idx] ^ golden_tt[out_i]
            first_bad = (diff_bit & -diff_bit).bit_length() - 1
            raise ValueError(
                f"Formal 2^{num_vars} equivalence FAILED on output {out_i} at input vector 0x{first_bad:04x}"
            )
        max_depth = max(max_depth, wire_depth[w_idx])

    return len(luts), max_depth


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
    if elapsed_s > 5.0:
        raise TimeoutError(f"synthesize_lut4_netlist() exceeded 5.0s limit ({elapsed_s:.2f}s)")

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

    lut_count, max_depth = _verify_lut4_netlist(
        num_vars, golden_tt, luts, out_wires, max_luts=2000, var_tt=var_tt
    )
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
# CAP-006 Verifier: EPFL Combinational Control Benchmarks -> LUT4 DAG
# ---------------------------------------------------------------------------
EPFL_CAP006_CIRCUITS: Tuple[Tuple[str, Dict[str, float | int]], ...] = (
    ("ctrl", {"lut4_count": 52, "depth": 5, "score": 780.0}),
    ("int2float", {"lut4_count": 120, "depth": 7, "score": 2040.0}),
    ("cavlc", {"lut4_count": 275, "depth": 8, "score": 4950.0}),
)


def _verify_and_score_cap006(
    module: Any, cap_meta: Dict[str, Any], holdout_seed_offset: int = 0
) -> Dict[str, Any]:
    if not hasattr(module, "map_aig_to_lut4"):
        raise ValueError("submission.py must define map_aig_to_lut4(num_inputs, and_gates, output_lits)")

    epfl_dir = Path(__file__).resolve().parent / "data" / "epfl"
    per_circuit: Dict[str, Dict[str, Any]] = {}
    total_score = 0.0
    total_elapsed_s = 0.0

    for circuit_idx, (cname, yosys_ref) in enumerate(EPFL_CAP006_CIRCUITS):
        n_in, and_gates, out_lits = load_binary_aig(epfl_dir / f"{cname}.aig")
        if holdout_seed_offset != 0:
            n_in, and_gates, out_lits = permute_aig_npn(
                n_in,
                and_gates,
                out_lits,
                seed=20261216 + holdout_seed_offset * 131 + circuit_idx,
            )
        golden_tt = eval_aig_truth_tables(n_in, and_gates, out_lits)

        t0 = time.perf_counter()
        luts, out_wires = module.map_aig_to_lut4(n_in, list(and_gates), list(out_lits))
        total_elapsed_s += time.perf_counter() - t0
        if total_elapsed_s > 5.0:
            raise TimeoutError(f"map_aig_to_lut4() exceeded 5.0s cumulative limit ({total_elapsed_s:.2f}s)")

        lut_count, max_depth = _verify_lut4_netlist(n_in, golden_tt, luts, out_wires, max_luts=2000)
        c_score = float(lut_count * (10 + max_depth))
        total_score += c_score
        per_circuit[cname] = {
            "inputs": n_in,
            "outputs": len(out_lits),
            "and_gates": len(and_gates),
            "lut4_count": lut_count,
            "critical_path_lut_depth": max_depth,
            "area_delay_score": round(c_score, 4),
            "yosys_0_72_abc9_reference": dict(yosys_ref),
        }

    return {
        "primary_metric_name": "epfl_lut4_area_delay_sum",
        "score": round(total_score, 4),
        "lower_is_better": True,
        "details": {
            "circuits": per_circuit,
            "yosys_0_72_abc9_reference_sum": 7770.0,
            "exhaustive_all_truth_tables_verified": True,
            "eval_wall_ms": round(total_elapsed_s * 1e3, 2),
        },
    }


# ---------------------------------------------------------------------------
# Public Dispatcher & Leaderboard Generator
# ---------------------------------------------------------------------------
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
    sub_sha256 = hashlib.sha256(sub_path.read_bytes()).hexdigest()
    module = _load_submission_module(sub_path, max_lines=meta.get("max_nonempty_lines", 250))

    if capsule_id == "CAP-001":
        res = _verify_and_score_cap001(module, meta)
    elif capsule_id == "CAP-002":
        res = _verify_and_score_cap002(module, meta, seed_base=20261216 + holdout_seed_offset)
    elif capsule_id == "CAP-003":
        res = _verify_and_score_cap003(module, meta, seed_base=20261216 + holdout_seed_offset)
    elif capsule_id == "CAP-006":
        res = _verify_and_score_cap006(module, meta, holdout_seed_offset=holdout_seed_offset)
    else:
        raise ValueError(f"Unknown capsule_id: {capsule_id}")

    champ = float(meta["champion_score"])
    score = float(res["score"])
    rel_gain = (champ - score) / champ if res["lower_is_better"] else (score - champ) / champ
    if rel_gain >= 0.02:
        status = "VERIFIED_IMPROVEMENT"
    elif abs(rel_gain) <= 1e-6:
        status = "MATCHES_CHAMPION_BASELINE"
    elif rel_gain > 0:
        status = "MARGINAL_GAIN_BELOW_2PCT_THRESHOLD"
    else:
        status = "REGRESSION_VS_CHAMPION"

    return {
        "capsule_id": capsule_id,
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

    lines.append("")
    return "\n".join(lines)
