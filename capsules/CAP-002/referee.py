"""CAP-002 referee: dual-queue NVMe + PCIe MoE prefetch and eviction policy.

Trusted maintainer code, not a submission. This referee is interactive: the
simulator calls the submitted policy at every step, so the whole simulation
runs inside the sandboxed worker (`INTERACTIVE = True`) and `run` returns the
finished result. There is no separate `score`.
"""

from __future__ import annotations

import random
import time
from collections import OrderedDict
from typing import Any, Dict, List, Set, Tuple

INTERACTIVE = True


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


def prepare(meta: Dict[str, Any], seed_base: int) -> Dict[str, Any]:
    return {"meta": meta, "seed_base": seed_base}


def run(module: Any, instance: Dict[str, Any]) -> Dict[str, Any]:
    """Simulate and score the policy. Runs inside the worker."""
    return _verify_and_score_cap002(module, instance["meta"], seed_base=instance["seed_base"])
