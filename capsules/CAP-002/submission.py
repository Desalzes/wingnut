"""CAP-002: online regime-adaptive MoE tier controller (no trace constants)."""

from __future__ import annotations

from typing import FrozenSet, List, Sequence, Tuple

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
THR_PCIE = 0.7
THR_NVME = 0.55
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
        self.preds = {}      # target step -> tuple((e, conf))
        self.hits = [1.0] * 20
        self.tot = [2.0] * 20
        for b in range(20):
            p = (b + 0.5) / 20.0
            self.hits[b] = 2.0 * p
        self.ready = {}      # key -> virtual time its NVMe read lands in DDR5
        self.protect = frozenset()
        self.snap = frozenset()
        self.hf = 0.0
        self.hs = 0.0
        self.cool = 0

    def _p(self, conf: float) -> float:
        b = min(19, int(conf * 20))
        return self.hits[b] / self.tot[b]

    def observe_step(self, layer_idx: int, active_experts: Tuple[int, ...]) -> None:
        pr = self.preds.pop(self.t, None)
        if pr is not None:
            act = set(active_experts)
            for e, c in pr:
                b = min(19, int(c * 20))
                self.tot[b] += 1.0
                if e in act:
                    self.hits[b] += 1.0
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
            self.preds.setdefault(self.t + h - 1, tuple(plist))
            for e, c in plist:
                p = self._p(c)
                cands.append((h, -p, (layer, e), p))
        cands.sort()
        nv: List[ExpertKey] = []
        pc: List[ExpertKey] = []
        nb = nvme_queue_backlog_us
        pb = pcie_queue_backlog_us
        prot = set()
        for h, _, k, p in cands:
            if p < min(THR_PCIE, THR_NVME):
                continue
            prot.add(k)
            if k in vram_resident:
                continue
            if k in ram_resident:
                rdy = self.ready.get(k, 0.0)
                if p >= THR_PCIE and len(pc) < 4 and rdy <= self.vt:
                    pc.append(k)
                    pb += PCIE_US
            elif p >= THR_NVME and len(nv) < 4:
                nb += NVME_US
                self.ready[k] = self.vt + nb
                nv.append(k)
        self.protect = frozenset(prot)
        return nv, pc
