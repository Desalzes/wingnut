"""Track 2 (EXP-002): 3-Tier NVMe -> DDR5 -> VRAM MoE Weight-Streaming Trace Simulator.

Evaluates Hypothesis H2.1 calibrated to a single-GPU 16 GB VRAM workstation
(RTX 5060 Ti 16 GB GDDR7 @ 448 GB/s, DDR5 host RAM under 18 GiB MemoryMax @ 24 GB/s
effective PCIe 4.0 x16 DMA, PCIe 4.0 x4 NVMe SSD @ 5.8 GB/s sequential + 75 us queue
latency floor):
Does Multi-Token Prediction (MTP) lookahead expert prefetching combined with
frequency-pinned tiering reduce memory-transfer stall time per generated token by
>= 30% compared to reactive two-level LRU under skewed expert routing (Zipf alpha=1.15),
and where do (a) coarse 8 MiB NVMe bandwidth saturation and (b) uniform/unpredictable
routing falsify the gain?

Evidence tier: SOFTWARE_TRACE_SIM (event-driven async DMA & 3-tier cache trace model;
does not replace real PCIe DMA / NVMe io_uring hardware measurements).
"""

from __future__ import annotations

import random
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, List, Set, Tuple


@dataclass(frozen=True)
class MoEHardwareConfig:
    num_layers: int = 32
    experts_per_layer: int = 64
    top_k: int = 4
    expert_bytes_mib: float = 2.5  # Fine-grained 4-bit MoE expert block (2.5 MiB; 2,048 experts = 5.0 GiB total)
    vram_expert_budget_mib: float = 1280.0  # 512 experts (25% of pool) resident in VRAM expert cache
    ram_expert_budget_mib: float = 2560.0  # 1,024 experts (50% of pool) resident in pinned DDR5 host RAM
    # Remaining 25% (512 cold tail experts = 1,280 MiB) reside on Tier-2 PCIe 4.0 x4 NVMe SSD
    vram_bw_gbps: float = 448.0
    pcie_ram_to_vram_bw_gbps: float = 24.0
    nvme_to_ram_bw_gbps: float = 5.8
    nvme_read_latency_us: float = 75.0
    compute_per_layer_us: float = 140.0  # Shared attention + active top-k FFN compute window per layer


def generate_moe_routing_trace(
    cfg: MoEHardwareConfig,
    num_tokens: int,
    zipf_alpha: float,
    model_dist_seed: int = 20261216,
    token_stream_seed: int = 1,
) -> List[List[Tuple[int, ...]]]:
    """Generate deterministic [token][layer] -> tuple of top_k expert IDs.

    `model_dist_seed` fixes the trained model's intrinsic per-layer expert popularity
    ranking, while `token_stream_seed` draws an independent held-out token sequence.
    """
    dist_rng = random.Random(model_dist_seed)
    layer_weights: List[List[float]] = []
    for _layer in range(cfg.num_layers):
        ranks = list(range(1, cfg.experts_per_layer + 1))
        dist_rng.shuffle(ranks)
        weights = [1.0 / (r ** zipf_alpha) for r in ranks]
        layer_weights.append(weights)

    tok_rng = random.Random(token_stream_seed)
    trace: List[List[Tuple[int, ...]]] = []
    for _ in range(num_tokens):
        tok_layers: List[Tuple[int, ...]] = []
        for layer in range(cfg.num_layers):
            w = layer_weights[layer]
            chosen: List[int] = []
            avail_ids = list(range(cfg.experts_per_layer))
            avail_w = list(w)
            for _k in range(cfg.top_k):
                pick = tok_rng.choices(avail_ids, weights=avail_w, k=1)[0]
                idx = avail_ids.index(pick)
                chosen.append(pick)
                avail_ids.pop(idx)
                avail_w.pop(idx)
            tok_layers.append(tuple(sorted(chosen)))
        trace.append(tok_layers)
    return trace


class ThreeTierMoESimulator:
    """Event-driven 3-tier VRAM / DDR5 / NVMe simulator with single-queue async DMA."""

    def __init__(
        self,
        cfg: MoEHardwareConfig,
        policy: str,
        calibration_counts: Dict[Tuple[int, int], int] | None = None,
        lookahead_layers: int = 3,
        draft_accuracy: float = 0.80,
        seed: int = 42,
        inject_capacity_overflow_bug: bool = False,
    ):
        self.cfg = cfg
        self.policy = policy
        self.lookahead_layers = lookahead_layers
        self.draft_accuracy = draft_accuracy
        self.rng = random.Random(seed)
        self.inject_capacity_overflow_bug = inject_capacity_overflow_bug

        self.vram_cap = int(cfg.vram_expert_budget_mib // cfg.expert_bytes_mib)
        self.ram_cap = int(cfg.ram_expert_budget_mib // cfg.expert_bytes_mib)

        self.vram_pinned: Set[Tuple[int, int]] = set()
        self.ram_pinned: Set[Tuple[int, int]] = set()
        self.vram_lru: "OrderedDict[Tuple[int, int], None]" = OrderedDict()
        self.ram_lru: "OrderedDict[Tuple[int, int], None]" = OrderedDict()

        self._init_placement(calibration_counts or {})

    def _init_placement(self, counts: Dict[Tuple[int, int], int]) -> None:
        all_experts = [
            (layer, exp)
            for layer in range(self.cfg.num_layers)
            for exp in range(self.cfg.experts_per_layer)
        ]
        if self.policy in ("freq_pinned_lru", "mtp_lookahead_prefetch") and counts:
            ranked = sorted(all_experts, key=lambda k: (-counts.get(k, 0), k))
            pin_vram_n = int(self.vram_cap * 0.80)
            pin_ram_n = int(self.ram_cap * 0.80)
            for key in ranked[:pin_vram_n]:
                self.vram_pinned.add(key)
            for key in ranked[pin_vram_n : self.vram_cap]:
                self.vram_lru[key] = None
            offset = self.vram_cap
            for key in ranked[offset : offset + pin_ram_n]:
                self.ram_pinned.add(key)
            for key in ranked[offset + pin_ram_n : offset + self.ram_cap]:
                self.ram_lru[key] = None
        else:
            for key in all_experts[: self.vram_cap]:
                self.vram_lru[key] = None
            for key in all_experts[self.vram_cap : self.vram_cap + self.ram_cap]:
                self.ram_lru[key] = None

    def _in_vram(self, key: Tuple[int, int]) -> bool:
        return key in self.vram_pinned or key in self.vram_lru

    def _in_ram(self, key: Tuple[int, int]) -> bool:
        return key in self.ram_pinned or key in self.ram_lru

    def _promote_to_ram(self, key: Tuple[int, int]) -> None:
        if self._in_ram(key) or self._in_vram(key):
            if key in self.ram_lru:
                self.ram_lru.move_to_end(key)
            return
        dyn_cap = self.ram_cap - len(self.ram_pinned)
        if not self.inject_capacity_overflow_bug:
            while len(self.ram_lru) >= dyn_cap and self.ram_lru:
                self.ram_lru.popitem(last=False)
        self.ram_lru[key] = None

    def _promote_to_vram(self, key: Tuple[int, int]) -> None:
        if self._in_vram(key):
            if key in self.vram_lru:
                self.vram_lru.move_to_end(key)
            return
        if key in self.ram_lru:
            del self.ram_lru[key]
        dyn_cap = self.vram_cap - len(self.vram_pinned)
        evicted: List[Tuple[int, int]] = []
        if not self.inject_capacity_overflow_bug:
            while len(self.vram_lru) >= dyn_cap and self.vram_lru:
                old_k, _ = self.vram_lru.popitem(last=False)
                evicted.append(old_k)
        self.vram_lru[key] = None
        for old_k in evicted:
            self._promote_to_ram(old_k)

    def run_trace(self, trace: List[List[Tuple[int, ...]]]) -> Dict[str, Any]:
        expert_bytes = self.cfg.expert_bytes_mib * 1024.0 * 1024.0
        ram_xfer_us = (expert_bytes / (self.cfg.pcie_ram_to_vram_bw_gbps * 1e9)) * 1e6
        nvme_xfer_us = self.cfg.nvme_read_latency_us + (expert_bytes / (self.cfg.nvme_to_ram_bw_gbps * 1e9)) * 1e6

        vram_hits = 0
        ram_hits = 0
        nvme_misses = 0
        prefetched_hidden_us = 0.0
        wasted_prefetch_bytes = 0.0
        pcie_bytes_moved = 0.0
        nvme_bytes_moved = 0.0
        total_stall_us = 0.0
        total_compute_us = 0.0
        max_vram_resident = 0
        max_ram_resident = 0

        steps: List[Tuple[int, Tuple[int, ...]]] = []
        for tok_layers in trace:
            for layer_idx, exps in enumerate(tok_layers):
                steps.append((layer_idx, exps))

        clock_us = 0.0
        dma_free_at_us = 0.0
        inflight_ready_us: Dict[Tuple[int, int], float] = {}

        for idx, (layer_idx, exps) in enumerate(steps):
            layer_ready_us = clock_us
            for exp_id in exps:
                key = (layer_idx, exp_id)
                if self._in_vram(key):
                    vram_hits += 1
                    if key in self.vram_lru:
                        self.vram_lru.move_to_end(key)
                elif key in inflight_ready_us:
                    ready_t = inflight_ready_us.pop(key)
                    ram_hits += 1
                    if ready_t > layer_ready_us:
                        layer_ready_us = ready_t
                    self._promote_to_vram(key)
                elif self._in_ram(key):
                    ram_hits += 1
                    pcie_bytes_moved += expert_bytes
                    start_t = max(clock_us, dma_free_at_us)
                    finish_t = start_t + ram_xfer_us
                    dma_free_at_us = finish_t
                    if finish_t > layer_ready_us:
                        layer_ready_us = finish_t
                    self._promote_to_vram(key)
                else:
                    nvme_misses += 1
                    nvme_bytes_moved += expert_bytes
                    pcie_bytes_moved += expert_bytes
                    start_t = max(clock_us, dma_free_at_us)
                    finish_t = start_t + nvme_xfer_us + ram_xfer_us
                    dma_free_at_us = finish_t
                    if finish_t > layer_ready_us:
                        layer_ready_us = finish_t
                    self._promote_to_vram(key)

            stall_us = max(0.0, layer_ready_us - clock_us)
            total_stall_us += stall_us
            compute_start_us = layer_ready_us
            compute_end_us = compute_start_us + self.cfg.compute_per_layer_us
            total_compute_us += self.cfg.compute_per_layer_us

            # Issue bounded async DMA prefetches during the layer compute window
            if self.policy == "mtp_lookahead_prefetch":
                max_queue_horizon_us = compute_end_us + (self.cfg.compute_per_layer_us * (self.lookahead_layers - 1))
                for la in range(1, self.lookahead_layers + 1):
                    if idx + la >= len(steps):
                        break
                    fut_layer, fut_exps = steps[idx + la]
                    for fut_e in fut_exps:
                        if dma_free_at_us >= max_queue_horizon_us:
                            break
                        if self.rng.random() <= self.draft_accuracy:
                            cand_e = fut_e
                            accurate = True
                        else:
                            cand_e = self.rng.randrange(self.cfg.experts_per_layer)
                            accurate = cand_e in fut_exps
                        cand_key = (fut_layer, cand_e)
                        if self._in_vram(cand_key) or cand_key in inflight_ready_us:
                            continue
                        # Prioritize fast RAM->VRAM prefetches so cold NVMe reads don't head-of-line block PCIe
                        if not self._in_ram(cand_key) and la < self.lookahead_layers:
                            continue
                        cost_us = ram_xfer_us if self._in_ram(cand_key) else (nvme_xfer_us + ram_xfer_us)
                        start_t = max(compute_start_us, dma_free_at_us)
                        if start_t + cost_us > max_queue_horizon_us:
                            continue
                        dma_free_at_us = start_t + cost_us
                        pcie_bytes_moved += expert_bytes
                        if not self._in_ram(cand_key):
                            nvme_bytes_moved += expert_bytes
                        if accurate:
                            inflight_ready_us[cand_key] = dma_free_at_us
                            prefetched_hidden_us += min(cost_us, max(0.0, compute_end_us - start_t))
                        else:
                            wasted_prefetch_bytes += expert_bytes

            clock_us = compute_end_us
            max_vram_resident = max(max_vram_resident, len(self.vram_pinned) + len(self.vram_lru))
            max_ram_resident = max(max_ram_resident, len(self.ram_pinned) + len(self.ram_lru))

        num_tokens = len(trace)
        total_time_s = (total_compute_us + total_stall_us) / 1e6
        total_accesses = vram_hits + ram_hits + nvme_misses
        return {
            "policy": self.policy,
            "tokens_evaluated": num_tokens,
            "total_expert_accesses": total_accesses,
            "vram_hit_rate": round(vram_hits / total_accesses, 4),
            "ram_hit_rate": round(ram_hits / total_accesses, 4),
            "nvme_miss_rate": round(nvme_misses / total_accesses, 4),
            "avg_stall_ms_per_token": round((total_stall_us / 1e3) / num_tokens, 4),
            "avg_total_ms_per_token": round(((total_compute_us + total_stall_us) / 1e3) / num_tokens, 4),
            "effective_tokens_per_sec": round(num_tokens / total_time_s, 4),
            "pcie_gib_moved": round(pcie_bytes_moved / (1024.0 ** 3), 4),
            "nvme_gib_moved": round(nvme_bytes_moved / (1024.0 ** 3), 4),
            "wasted_prefetch_mib": round(wasted_prefetch_bytes / (1024.0 ** 2), 2),
            "prefetched_hidden_ms": round(prefetched_hidden_us / 1e3, 2),
            "max_vram_experts": max_vram_resident,
            "vram_capacity_experts": self.vram_cap,
            "max_ram_experts": max_ram_resident,
            "ram_capacity_experts": self.ram_cap,
            "capacity_invariant_ok": (
                max_vram_resident <= self.vram_cap and max_ram_resident <= self.ram_cap
            ),
        }


def _calibrate_frequencies(trace: List[List[Tuple[int, ...]]]) -> Dict[Tuple[int, int], int]:
    counts: Dict[Tuple[int, int], int] = {}
    for tok in trace:
        for layer_idx, exps in enumerate(tok):
            for e in exps:
                k = (layer_idx, e)
                counts[k] = counts.get(k, 0) + 1
    return counts


def run_track2_experiment(
    num_calib_tokens: int = 160,
    num_eval_tokens: int = 160,
    seed: int = 20261216,
) -> Dict[str, Any]:
    cfg = MoEHardwareConfig()
    skewed_calib = generate_moe_routing_trace(
        cfg, num_calib_tokens, zipf_alpha=1.15, model_dist_seed=seed, token_stream_seed=seed + 1
    )
    skewed_eval = generate_moe_routing_trace(
        cfg, num_eval_tokens, zipf_alpha=1.15, model_dist_seed=seed, token_stream_seed=seed + 1000
    )
    calib_counts = _calibrate_frequencies(skewed_calib)

    lru_skewed = ThreeTierMoESimulator(cfg, policy="reactive_lru").run_trace(skewed_eval)
    pinned_skewed = ThreeTierMoESimulator(
        cfg, policy="freq_pinned_lru", calibration_counts=calib_counts
    ).run_trace(skewed_eval)
    mtp80_skewed = ThreeTierMoESimulator(
        cfg,
        policy="mtp_lookahead_prefetch",
        calibration_counts=calib_counts,
        lookahead_layers=3,
        draft_accuracy=0.80,
        seed=seed + 10,
    ).run_trace(skewed_eval)
    mtp55_skewed = ThreeTierMoESimulator(
        cfg,
        policy="mtp_lookahead_prefetch",
        calibration_counts=calib_counts,
        lookahead_layers=3,
        draft_accuracy=0.55,
        seed=seed + 11,
    ).run_trace(skewed_eval)

    # Coarse-expert negative stress regime: 10.0 MiB monolithic experts saturate PCIe/NVMe overlap
    coarse_cfg = MoEHardwareConfig(
        experts_per_layer=16,
        top_k=2,
        expert_bytes_mib=10.0,
        vram_expert_budget_mib=1280.0,
        ram_expert_budget_mib=2560.0,
    )
    coarse_calib = generate_moe_routing_trace(
        coarse_cfg, num_calib_tokens, zipf_alpha=1.15, model_dist_seed=seed + 5, token_stream_seed=seed + 6
    )
    coarse_eval = generate_moe_routing_trace(
        coarse_cfg, num_eval_tokens, zipf_alpha=1.15, model_dist_seed=seed + 5, token_stream_seed=seed + 1006
    )
    coarse_counts = _calibrate_frequencies(coarse_calib)
    coarse_lru = ThreeTierMoESimulator(coarse_cfg, policy="reactive_lru").run_trace(coarse_eval)
    coarse_mtp80 = ThreeTierMoESimulator(
        coarse_cfg,
        policy="mtp_lookahead_prefetch",
        calibration_counts=coarse_counts,
        lookahead_layers=3,
        draft_accuracy=0.80,
        seed=seed + 15,
    ).run_trace(coarse_eval)

    # Adversarial / uniform routing regime (Zipf alpha = 0.0)
    uniform_calib = generate_moe_routing_trace(
        cfg, num_calib_tokens, zipf_alpha=0.0, model_dist_seed=seed + 20, token_stream_seed=seed + 21
    )
    uniform_eval = generate_moe_routing_trace(
        cfg, num_eval_tokens, zipf_alpha=0.0, model_dist_seed=seed + 20, token_stream_seed=seed + 2000
    )
    uniform_counts = _calibrate_frequencies(uniform_calib)

    lru_uniform = ThreeTierMoESimulator(cfg, policy="reactive_lru").run_trace(uniform_eval)
    pinned_uniform = ThreeTierMoESimulator(
        cfg, policy="freq_pinned_lru", calibration_counts=uniform_counts
    ).run_trace(uniform_eval)
    mtp80_uniform = ThreeTierMoESimulator(
        cfg,
        policy="mtp_lookahead_prefetch",
        calibration_counts=uniform_counts,
        lookahead_layers=3,
        draft_accuracy=0.80,
        seed=seed + 22,
    ).run_trace(uniform_eval)

    stall_reduction_skewed = 1.0 - (
        mtp80_skewed["avg_stall_ms_per_token"] / lru_skewed["avg_stall_ms_per_token"]
    )
    pinned_only_reduction_skewed = 1.0 - (
        pinned_skewed["avg_stall_ms_per_token"] / lru_skewed["avg_stall_ms_per_token"]
    )
    coarse_stall_reduction = 1.0 - (
        coarse_mtp80["avg_stall_ms_per_token"] / coarse_lru["avg_stall_ms_per_token"]
    )
    pinned_only_reduction_uniform = 1.0 - (
        pinned_uniform["avg_stall_ms_per_token"] / lru_uniform["avg_stall_ms_per_token"]
    )

    return {
        "hardware_profile": cfg.__dict__,
        "skewed_zipf_1p05": {
            "reactive_lru": lru_skewed,
            "freq_pinned_lru": pinned_skewed,
            "mtp_lookahead_acc80": mtp80_skewed,
            "mtp_lookahead_acc55": mtp55_skewed,
        },
        "coarse_10mib_expert_regime": {
            "reactive_lru": coarse_lru,
            "mtp_lookahead_acc80": coarse_mtp80,
        },
        "uniform_zipf_0p00_stress": {
            "reactive_lru": lru_uniform,
            "freq_pinned_lru": pinned_uniform,
            "mtp_lookahead_acc80": mtp80_uniform,
        },
        "comparisons": {
            "skewed_stall_reduction_mtp80_vs_lru": round(stall_reduction_skewed, 4),
            "skewed_stall_reduction_pinned_vs_lru": round(pinned_only_reduction_skewed, 4),
            "skewed_tok_s_speedup_mtp80_vs_lru": round(
                mtp80_skewed["effective_tokens_per_sec"] / lru_skewed["effective_tokens_per_sec"], 4
            ),
            "coarse_10mib_stall_reduction_mtp80_vs_lru": round(coarse_stall_reduction, 4),
            "uniform_stall_reduction_pinned_vs_lru": round(pinned_only_reduction_uniform, 4),
        },
    }


if __name__ == "__main__":
    import json

    print(json.dumps(run_track2_experiment(), indent=2))
