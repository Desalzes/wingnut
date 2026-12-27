"""CAP-002: online regime-adaptive MoE tier controller (no trace constants)."""

from __future__ import annotations

from typing import List, Tuple

ExpertKey = Tuple[int, int]
COMPUTE_US = 135.0
PCIE_US = 109.2
NVME_US = 527.0

HALF_LIFE = 800.0
MARGIN = 0.04
FORGET = 5.0
FAST = 1 / 72.0
SLOW = 1 / 720.0
COOL = 240
# The public router model's signal range starts at 0.62. Above 0.74
# the forecast cannot be a decoy. Neither cutoff depends on the trace.
MIN_SIGNAL = 0.62
MAX_DECOY = 0.74
GUARD = 8


class MoETierPolicy:
    def __init__(self, num_layers: int, experts_per_layer: int, vram_capacity: int, ram_capacity: int) -> None:
        self.num_layers = num_layers
        self.experts_per_layer = experts_per_layer
        self.vram_capacity = vram_capacity
        self.ram_capacity = ram_capacity
        self.freq = {}
        self.inc = 1.0
        self.gain = 2.0 ** (1.0 / HALF_LIFE)
        self.t = 0
        self.vt = 0.0
        self.pending = {}  # PCIe requests expire when their target layer runs
        self.ready = {}      # key -> virtual time its NVMe read lands in DDR5
        self.protect = frozenset()
        self.snap = frozenset()
        self.hf = 0.0
        self.hs = 0.0
        self.cool = 0

    def observe_step(self, layer_idx: int, active_experts: Tuple[int, ...]) -> None:
        if self.snap:
            h = sum(1 for e in active_experts if (layer_idx, e) in self.snap) / len(active_experts)
            self.hf += FAST * (h - self.hf)
            self.hs += SLOW * (h - self.hs)
            self.cool -= 1
            if self.cool <= 0 and self.t > 200 and self.hf < self.hs - MARGIN:
                self.inc *= FORGET
                self.hs = self.hf
                self.cool = COOL
        self.inc *= self.gain
        if self.inc > 1e200:
            for k in self.freq:
                self.freq[k] /= self.inc
            self.inc = 1.0
        for e in active_experts:
            k = (layer_idx, e)
            self.freq[k] = self.freq.get(k, 0.0) + self.inc
        self.t += 1
        self.vt += COMPUTE_US

    def _victim(self, order, guard):
        f = self.freq
        pro = self.protect
        best = None
        bs = None
        n = len(order) - guard
        for i in range(max(1, n)):
            k = order[i]
            s = f.get(k, 0.0) + (1e9 * self.inc if k in pro else 0.0)
            if bs is None or s < bs:
                bs = s
                best = k
        return best

    def choose_vram_victim(self, vram_lru_order):
        return self._victim(vram_lru_order, GUARD)

    def choose_ram_victim(self, ram_lru_order):
        return self._victim(ram_lru_order, 2)

    def plan_prefetches(self, lookahead, vram_resident, ram_resident, nvme_queue_backlog_us, pcie_queue_backlog_us):
        self.snap = vram_resident
        cands = []
        for h, layer, plist in lookahead:
            for e, c in plist:
                if c >= MIN_SIGNAL:
                    cands.append((h, -c, (layer, e)))
        # Give certain demand a head start of one NVMe read. Speculative
        # transfers still take priority over more distant requests.
        def priority(candidate):
            h, neg_conf, _ = candidate
            penalty = NVME_US if -neg_conf <= MAX_DECOY else 0.0
            return h * COMPUTE_US + penalty, neg_conf

        cands.sort(key=priority)
        nv: List[ExpertKey] = []
        pc: List[ExpertKey] = []
        nb = nvme_queue_backlog_us
        pb = pcie_queue_backlog_us
        prot = set()
        for h, neg_conf, k in cands:
            prot.add(k)
            if k in vram_resident:
                continue
            if k in ram_resident:
                # Do not spend the four request slots on outstanding transfers.
                if self.pending.get(k, 0) > self.t or len(pc) >= 4:
                    continue
                # A drained queue certifies completion even when our virtual
                # clock (which counts only compute time) still lags behind.
                if nvme_queue_backlog_us > 0 and self.ready.get(k, 0.0) > self.vt:
                    continue
                # Hide speculation under compute. Queue beyond that only for
                # certain demand in the very next layer.
                urgent = h == 1 and -neg_conf > MAX_DECOY
                if urgent or pb + PCIE_US <= COMPUTE_US:
                    self.pending[k] = self.t + h
                    pc.append(k)
                    pb += PCIE_US
            elif len(nv) < 4:
                # Reserve NVMe capacity for misses that the router did not
                # predict. Only speculate when a read can start during this
                # compute window. Queue certain demand up to one read ahead.
                budget = NVME_US if -neg_conf > MAX_DECOY else COMPUTE_US
                if nb >= budget:
                    continue
                nb += NVME_US
                self.ready[k] = self.vt + nb
                nv.append(k)
        self.protect = frozenset(prot)
        return nv, pc
