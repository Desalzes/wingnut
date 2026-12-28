"""CAP-002: reuse RAM behind staged VRAM copies and evict by expected next use."""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

ExpertKey = Tuple[int, int]
COMPUTE_US = 135.0
PCIE_US = 109.2
NVME_US = 527.0

# The public router model's signal range starts at 0.62. Above 0.74
# the forecast cannot be a decoy. Neither cutoff depends on the trace.
MIN_SIGNAL = 0.62
MAX_DECOY = 0.74
# True and decoy score densities inside that shared band, per expert.
TRUE_DENSITY = 0.76 / 0.34
DECOY_DENSITY = 0.24 * 4 / 48 / 0.39

# Popularity: near-permanent memory, discarded when the VRAM hit rate drops.
HALF_LIFE = 10000.0
PRIOR = 0.6
PSEUDO_VISITS = 4.0
FORGET = 100.0
MARGIN = 0.04
FAST = 1 / 72.0
SLOW = 1 / 200.0
COOL = 240
WARMUP = 200

# Eviction: discount each expert's next possible use by its distance in layers.
VRAM_HORIZON = 20.0
RAM_HORIZON = 40.0
# Weight of the coming visit when the router did not forecast the expert.
VRAM_UNSEEN = 0.6
RAM_UNSEEN = 0.3

# Queue budgets in microseconds.
CERTAIN_NEAR = 527.0
CERTAIN_FAR = 200.0
NEAR_LAYERS = 3
SPECULATIVE = 200.0
SPEC_PENALTY = 700.0
MIN_TRUTH = 0.4
STALL_SHARE = 0.8
OVERRUN = 40.0
CERTAIN_OVERRUN = 10.0


class MoETierPolicy:
    def __init__(self, num_layers: int, experts_per_layer: int, vram_capacity: int, ram_capacity: int) -> None:
        self.num_layers = num_layers
        self.experts_per_layer = experts_per_layer
        self.t = 0
        self.freq: Dict[ExpertKey, float] = {}
        self.visits = 0.0
        self.inc = 1.0
        self.gain = 2.0 ** (1.0 / HALF_LIFE)
        self.hit_fast = self.hit_slow = 0.0
        self.cool = 0
        self.last_vram = frozenset()
        self.issued: List[ExpertKey] = []        # recent NVMe reads, oldest first
        self.pending: Dict[ExpertKey, int] = {}  # PCIe request -> step that uses it
        self.requested: Dict[ExpertKey, int] = {}  # certain copies from the last plan
        self.staged: Dict[ExpertKey, int] = {}   # certain copies already queued
        self.forecast: Dict[ExpertKey, Tuple[float, float]] = {}
        self.vram_weight = [1.0] * num_layers
        self.ram_weight = [1.0] * num_layers

    def observe_step(self, layer_idx: int, active_experts: Tuple[int, ...]) -> None:
        for k in [k for k, end in self.staged.items() if end <= self.t + 1]:
            del self.staged[k]
        if self.last_vram:
            hit = sum((layer_idx, e) in self.last_vram for e in active_experts) / len(active_experts)
            self.hit_fast += FAST * (hit - self.hit_fast)
            self.hit_slow += SLOW * (hit - self.hit_slow)
            self.cool -= 1
            if self.cool <= 0 and self.t > WARMUP and self.hit_fast < self.hit_slow - MARGIN:
                self.inc *= FORGET
                self.hit_slow = self.hit_fast
                self.cool = COOL
        self.inc *= self.gain
        self.visits += self.inc / self.num_layers
        if self.inc > 1e200:
            for k in self.freq:
                self.freq[k] /= self.inc
            self.visits /= self.inc
            self.inc = 1.0
        for e in active_experts:
            self.freq[(layer_idx, e)] = self.freq.get((layer_idx, e), 0.0) + self.inc
        self.t += 1

    def _layer_weights(self, horizon: float, unseen: float, window: int) -> List[float]:
        """Discounted number of future visits to each layer."""
        n = self.num_layers
        decay = math.exp(-1.0 / horizon)
        later = decay ** n / (1.0 - decay ** n)
        weights = []
        for layer in range(n):
            distance = (layer - self.t) % n + 1
            weights.append(decay ** distance * ((unseen if distance <= window else 1.0) + later))
        return weights

    def _least_valuable(self, order, weight, tier):
        freq, forecast, prior = self.freq, self.forecast, PRIOR * self.inc
        best, best_value = None, math.inf
        for k in order:
            value = (freq.get(k, 0.0) + prior) * weight[k[0]]
            if k in forecast:
                value += forecast[k][tier]
            if value < best_value:
                best, best_value = k, value
        return best

    def choose_vram_victim(self, vram_lru_order):
        return self._least_valuable(vram_lru_order, self.vram_weight, 0)

    def choose_ram_victim(self, ram_lru_order):
        # A copy queued for VRAM serves its demand alone, so the RAM slot
        # behind it is free to reuse.
        if self.staged:
            for k in ram_lru_order:
                if self.staged.get(k, 0) > self.t:
                    return k
        return self._least_valuable(ram_lru_order, self.ram_weight, 1)

    def _truth(self, key: ExpertKey, confidence: float) -> float:
        """Posterior probability that a forecast is real, given popularity."""
        if confidence > MAX_DECOY:
            return 1.0
        pseudo = PSEUDO_VISITS * self.inc
        rate = (self.freq.get(key, 0.0) + pseudo * 4 / 48) / (self.visits + pseudo)
        return rate * TRUE_DENSITY / (rate * TRUE_DENSITY + DECOY_DENSITY)

    def plan_prefetches(self, lookahead, vram_resident, ram_resident, nvme_queue_backlog_us, pcie_queue_backlog_us):
        t = self.t
        self.last_vram = vram_resident
        # The simulator evicts for this plan's reads before it queues this
        # plan's PCIe copies. Reuse their RAM slots only from the next plan.
        self.staged.update(self.requested)
        self.requested = {}
        window = len(lookahead)
        self.vram_weight = self._layer_weights(VRAM_HORIZON, VRAM_UNSEEN, window)
        self.ram_weight = self._layer_weights(RAM_HORIZON, RAM_UNSEEN, window)

        self.forecast = {}
        wanted = []
        for h, layer, predictions in lookahead:
            for e, confidence in predictions:
                if confidence < MIN_SIGNAL:
                    continue
                k = (layer, e)
                truth = self._truth(k, confidence)
                value = truth * self.visits
                self.forecast[k] = (value * math.exp(-h / VRAM_HORIZON), value * math.exp(-h / RAM_HORIZON))
                wanted.append((h * COMPUTE_US + (SPEC_PENALTY if truth < 1.0 else 0.0), -truth, h, k))
        wanted.sort(key=lambda w: w[:2])

        # Demand reads finish before a layer runs, so any backlog belongs to
        # the newest prefetches. That dates when each of them lands.
        nvme = nvme_queue_backlog_us
        landing = {}
        left = nvme
        for k in reversed(self.issued):
            if left <= 1e-6:
                break
            landing[k] = left
            left -= NVME_US
        self.issued = self.issued[-8:]

        # PCIe copies can hide under compute or under a stall that the next
        # layer's missing experts will cause anyway.
        stall = 0.0
        read = nvme
        for _, _, h, k in wanted:
            if h != 1 or k in vram_resident or self.staged.get(k, 0) > t:
                continue
            if k in landing:
                stall = max(stall, landing[k])
            elif k not in ram_resident:
                read += NVME_US
                stall = max(stall, read)
        room = max(COMPUTE_US, STALL_SHARE * stall) + OVERRUN

        pcie = pcie_queue_backlog_us
        reads: List[ExpertKey] = []
        copies: List[ExpertKey] = []
        for _, neg_truth, h, k in wanted:
            certain = neg_truth == -1.0
            if k in vram_resident or self.staged.get(k, 0) > t:
                continue
            if k in ram_resident:
                if self.pending.get(k, 0) > t or len(copies) >= 4 or k in landing or -neg_truth < MIN_TRUTH:
                    continue
                limit = room - OVERRUN + CERTAIN_OVERRUN if certain else room
                if (certain and h == 1) or pcie + PCIE_US <= limit:
                    self.pending[k] = t + h
                    if certain:
                        self.requested[k] = t + h
                    copies.append(k)
                    pcie += PCIE_US
            elif len(reads) < 4:
                budget = SPECULATIVE
                if certain:
                    budget = CERTAIN_NEAR if h <= NEAR_LAYERS else CERTAIN_FAR
                if nvme < budget:
                    nvme += NVME_US
                    self.issued.append(k)
                    reads.append(k)
        return reads, copies
