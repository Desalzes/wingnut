"""CAP-002 Baseline Submission: Pure Reactive Two-Level LRU (Zero Async Prefetch).

Goal for contributors & AI coding agents:
Design an online `MoETierPolicy` utilizing the TWO decoupled DMA queues exposed by
the simulator:
  1. `nvme_reqs` (`NVMe -> DDR5` via `io_uring`, ~527 us per 2.5 MiB expert)
  2. `pcie_reqs` (`DDR5 -> VRAM` via async PCIe stream, ~109 us per 2.5 MiB expert)
and smarter eviction (`choose_vram_victim`, `choose_ram_victim`) using decayed
expert frequencies + confidence gating on `lookahead` predictions `(horizon, layer, ((exp_id, conf), ...))`
so you crush stall latency on skewed AND mid-stream phase-shift traces without
thrashing PCIe bandwidth or regressing on uniform routing!
"""

from __future__ import annotations

from typing import FrozenSet, List, Sequence, Tuple

ExpertKey = Tuple[int, int]


class MoETierPolicy:
    def __init__(
        self,
        num_layers: int,
        experts_per_layer: int,
        vram_capacity: int,
        ram_capacity: int,
    ) -> None:
        self.num_layers = num_layers
        self.experts_per_layer = experts_per_layer
        self.vram_capacity = vram_capacity
        self.ram_capacity = ram_capacity

    def observe_step(self, layer_idx: int, active_experts: Tuple[int, ...]) -> None:
        """Called after each layer executes with the ground-truth active expert IDs."""
        return None

    def choose_vram_victim(self, vram_lru_order: Tuple[ExpertKey, ...]) -> ExpertKey:
        """Return the VRAM key to demote to DDR5 (`vram_lru_order[0]` is least-recently used)."""
        return vram_lru_order[0]

    def choose_ram_victim(self, ram_lru_order: Tuple[ExpertKey, ...]) -> ExpertKey:
        """Return the DDR5 key to evict (`ram_lru_order[0]` is least-recently used)."""
        return ram_lru_order[0]

    def plan_prefetches(
        self,
        lookahead: Sequence[Tuple[int, int, Tuple[Tuple[int, float], ...]]],
        vram_resident: FrozenSet[ExpertKey],
        ram_resident: FrozenSet[ExpertKey],
        nvme_queue_backlog_us: float,
        pcie_queue_backlog_us: float,
    ) -> Tuple[List[ExpertKey], List[ExpertKey]]:
        """Return `(nvme_to_ram_keys, ram_to_vram_keys)` (up to 4 keys each per step)."""
        return [], []
