"""Matched eviction-only ablation of CAP-002 (research, not a submission).
Requires the compare_cap002.py helpers and separately pinned Wingnut source.
Run: python research/ablate_cap002.py --wingnut /path/to/wingnut
Or: python ablate_cap002.py --flat-export /path/to/export
"""
import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path
from types import SimpleNamespace

from compare_cap002 import import_file, runner_functions

SEEDS = (20261216, 20261220, 20261224)
REGIMES = ("skewed", "phase_shift", "uniform")
UPSTREAM_PIN = "a306c25df26f0669d3d3636cf1e417e48bf057c1"
WINGNUT_PIN = "9592579f5d6e73439f65a3a52d1e566721c9de05"

def variants(Champion):
    class LCNUHybrid(Champion):
        """Champion prefetching, protected keys and recency guard unchanged.
        Only victim ranking is switched; upstream LCNU formula adapted to
        layer-batch observations and externally managed tier residency.
        """
        vram_lcnu = True
        ram_lcnu = True
        def __init__(self, num_layers, experts_per_layer, vram_capacity, ram_capacity):
            super().__init__(num_layers, experts_per_layer, vram_capacity, ram_capacity)
            self.prior = 4 / experts_per_layer
            self.visits = [0] * num_layers
            self.stats = [{} for _ in range(num_layers)]
            self.score_by_key = {}
            self.dist = tuple(range(num_layers))
            self.default = num_layers * (1 / self.prior - 1)

        def observe_step(self, layer_idx, active_experts):
            super().observe_step(layer_idx, active_experts)
            self.visits[layer_idx] += 1
            v = self.visits[layer_idx]
            layer = self.stats[layer_idx]
            for expert in active_experts:
                ema,count,first,last = layer.get(expert,(self.prior,0,0,0))
                if not count:
                    ema, first = .7 * self.prior + .3, v-1
                else:
                    ema = ema * .7 ** (v-last) + .3
                layer[expert] = ema,count+1,first,v
            for expert,(ema,count,first,last) in layer.items():
                p = .5 * ema * .7 ** (v-last) + .5 * (count + 4*self.prior)/(v-first+4)
                self.score_by_key[layer_idx,expert] = self.num_layers * (1/max(p,1e-12)-1)
            # Next demand layer, respecting only historic observations.
            self.dist = tuple((l-layer_idx-1)%self.num_layers for l in range(self.num_layers))

        def lcnu_victim(self, order, guard):
            # Preserve the champion's recency exclusion and strong protection.
            scores, dist, default, protect = self.score_by_key, self.dist, self.default, self.protect
            best = None
            best_score = float("-inf")
            for i in range(max(1,len(order)-guard)):
                key = order[i]
                s = scores.get(key, default) + dist[key[0]]
                if key in protect:
                    s -= 1e15
                if s > best_score:
                    best, best_score = key, s
            return best

        def choose_vram_victim(self, vram_lru_order):
            if self.vram_lcnu:
                return self.lcnu_victim(vram_lru_order, 8)
            return super().choose_vram_victim(vram_lru_order)

        def choose_ram_victim(self, ram_lru_order):
            if self.ram_lcnu:
                return self.lcnu_victim(ram_lru_order, 2)
            return super().choose_ram_victim(ram_lru_order)

    class VRAMOnly(LCNUHybrid):
        ram_lcnu = False

    class RAMOnly(LCNUHybrid):
        vram_lcnu = False

    class IdentityControl(LCNUHybrid):
        vram_lcnu = ram_lcnu = False

    return {"champion":Champion, "identity_control":IdentityControl,
            "lcnu_vram_only":VRAMOnly, "lcnu_ram_only":RAMOnly, "lcnu_both":LCNUHybrid}

def controls(variant_map):
    # Identical prefetch method inherited without overriding the policy.
    base=variant_map["champion"]
    for cls in variant_map.values():
        assert cls.plan_prefetches is base.plan_prefetches
    hybrid=variant_map["lcnu_both"](24,48,288,576)
    order=tuple((0,e) for e in range(12))
    hybrid.score_by_key[order[-1]]=1e8
    hybrid.score_by_key[order[0]]=1e7
    hybrid.protect=frozenset((order[0],))
    assert hybrid.lcnu_victim(order,8) not in (order[0],*order[4:])
    # Negative control: deliberately stripped protection/guard admits the trap.
    naive=max(order,key=lambda k:hybrid.score_by_key.get(k,hybrid.default))
    assert naive==order[-1] and naive!=hybrid.lcnu_victim(order,8)

def main(args):
    if args.flat_export:
        w=Path(args.flat_export)
        paths=[w/"wingnut_runner.py",w/"champion.py",w/"capsule.json"]
    else:
        w=Path(args.wingnut)
        paths=[w/"wingnut_bench/runner.py",w/"capsules/CAP-002/submission.py",w/"capsules/CAP-002/capsule.json"]
    _, verify=runner_functions(paths[0])
    c=import_file("ablation_champion",paths[1])
    meta=json.loads(paths[2].read_text())
    classes=variants(c.MoETierPolicy)
    controls(classes)
    out={"wingnut_commit":WINGNUT_PIN,"upstream_rule_source":UPSTREAM_PIN,
         "source_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
         "python":sys.version,"platform":platform.machine(),"seeds":SEEDS,
         "negative_control":"PASS: stripped guard/protection selects forbidden trap",
         "criteria":"mean score >=2% lower than champion AND no uniform mean regression; exploratory seeds only",
         "results":[]}
    for seed in SEEDS:
        baseline=None
        for name,cls in classes.items():
            r=verify(SimpleNamespace(MoETierPolicy=cls),meta,seed_base=seed)
            if name=="champion":
                baseline=r
            elif name=="identity_control":
                assert r["score"]==baseline["score"] and r["details"]["regimes"]==baseline["details"]["regimes"]
            out["results"].append({"seed":seed,"policy":name,**r})
            print(seed,name,r["score"],file=sys.stderr,flush=True)
    out["identity_control"]="PASS: exact score and all regime metrics for all seeds"
    print(json.dumps(out,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--wingnut",default=".")
    p.add_argument("--flat-export")
    main(p.parse_args())
