"""Read-only CAP-002 research comparator, not a submission or CI verifier.
Run with exact Wingnut and upstream checkouts:
  python research/compare_cap002.py --wingnut . --upstream /path/to/MoE-Infinity
For exported reviewed files, use --flat-export /path/to/export.
Only synthetic routing is used. No GPU, models, network, or trace files.
"""
import argparse
import ast
import hashlib
import json
import math
import random
import sys
import time
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Set, Tuple
import importlib.util

UPSTREAM_PIN = "a306c25df26f0669d3d3636cf1e417e48bf057c1"
SEEDS = (20261216, 20261220, 20261224)
REGIMES = ("skewed", "phase_shift", "uniform")

def import_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

def runner_functions(path):
    # Execute the two exact verifier functions, not the verifier's CLI or imports.
    tree = ast.parse(path.read_text())
    names = {"_gen_cap002_regime_trace", "_verify_and_score_cap002"}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert len(nodes) == 2
    ns = dict(globals())
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), ns)
    return ns["_gen_cap002_regime_trace"], ns["_verify_and_score_cap002"]

def brute_opt(keys, capacity):
    @lru_cache(None)
    def solve(i, resident):
        if i == len(keys):
            return 0
        key = keys[i]
        if key in resident:
            return solve(i+1, resident)
        if capacity == 0:
            return 1 + solve(i+1, resident)
        if len(resident) < capacity:
            return 1 + solve(i+1, resident | {key})
        return 1 + min(solve(i+1, (resident-{v}) | {key}) for v in resident)
    return solve(0, frozenset())

class LRU:
    def __init__(self, num_layers, experts_per_layer, vram_capacity, ram_capacity):
        pass
    def observe_step(self, layer_idx, active_experts):
        pass
    def choose_ram_victim(self, order):
        return order[0]
    choose_vram_victim = choose_ram_victim
    def plan_prefetches(self, *args, **kwargs):
        return [], []

class LCNUAdapter(LRU):
    """Independent layer-batch adaptation of upstream LCNU's published rule.
    Not exact upstream class: external two-tier residency, batch observations
    after demand, neutral unobserved prior, same score in both tiers.
    """
    prefetch = False
    def __init__(self, num_layers, experts_per_layer, vram_capacity, ram_capacity):
        self.layers = num_layers
        self.prior = 4 / experts_per_layer
        self.visits = [0] * num_layers
        self.stats = {}
        self.scores = {}
        self.cur = -1
    def observe_step(self, layer_idx, active_experts):
        self.cur = layer_idx
        self.visits[layer_idx] += 1
        v = self.visits[layer_idx]
        for e in active_experts:
            k = (layer_idx, e)
            ema, count, first, last = self.stats.get(k, (self.prior, 0, 0, 0))
            if count == 0:
                first = v - 1
                ema = .7 * self.prior + .3
            else:
                ema = ema * .7 ** (v-last) + .3
            self.stats[k] = ema, count+1, first, v
        # Cache per-key static probability component; recompute only updated layer.
        for k, (ema, count, first, last) in self.stats.items():
            if k[0] == layer_idx:
                p = .5 * ema * .7 ** (v-last) + .5 * (count+4*self.prior)/(v-first+4)
                self.scores[k] = self.layers * (1/max(p,1e-12)-1)
    def choose_ram_victim(self, order):
        current = (self.cur+1) % self.layers
        default = self.layers * (1/self.prior-1)
        return max(order, key=lambda k: (self.scores.get(k,default)+(k[0]-current)%self.layers, -k[0], -k[1]))
    choose_vram_victim = choose_ram_victim
    def plan_prefetches(self, lookahead, vram_resident, ram_resident,
                        nvme_queue_backlog_us, pcie_queue_backlog_us):
        if not self.prefetch:
            return [], []
        # Fixed predeclared budget inspired by upstream overlap control.
        # Same verifier-provided noisy lookahead as champion, no true routes.
        pcie, nvme = [], []
        for horizon, layer, candidates in lookahead:
            for expert, conf in candidates:
                key = (layer, expert)
                if key in vram_resident:
                    continue
                if key in ram_resident:
                    if not pcie and horizon <= 2 and conf >= .70 and pcie_queue_backlog_us + 109.2 <= horizon*135:
                        pcie.append(key)
                elif not nvme and horizon >= 4 and conf >= .62 and nvme_queue_backlog_us + 527 <= horizon*135:
                    nvme.append(key)
        return nvme, pcie

class LCNUWindow(LCNUAdapter):
    prefetch = True

def run(args):
    if args.flat_export:
        root = Path(args.flat_export)
        paths = [root / x for x in ("wingnut_runner.py","champion.py","capsule.json","policies.py","belady_cache_simulator.py")]
    else:
        w, u = Path(args.wingnut), Path(args.upstream)
        paths = [w/"wingnut_bench/runner.py",w/"capsules/CAP-002/submission.py",w/"capsules/CAP-002/capsule.json",
                 u/"benchmarks/cache_simulator/policies.py",u/"benchmarks/cache_simulator/belady_cache_simulator.py"]
    gen, verify = runner_functions(paths[0])
    champion = import_file("champion", paths[1])
    meta = json.loads(paths[2].read_text())
    policies = import_file("upstream_policies", paths[3])
    belady = import_file("upstream_belady", paths[4])
    rng = random.Random(20261220)
    n = 0
    for _ in range(100):
        trace = tuple((rng.randrange(2),rng.randrange(3)) for _ in range(rng.randrange(1,11)))
        for cap in (0,1,2,3):
            h,m,_ = belady.belady_simulate(trace,cap)
            assert m == brute_opt(trace,cap) and h+m == len(trace)
            n += 1
    # Negative control: deliberately suboptimal LRU is worse than OPT.
    tiny = [(0,0),(0,1),(0,2),(0,0),(0,1),(0,2)]
    assert policies.simulate(policies.LRUPolicy(2),tiny)[1] > belady.belady_simulate(tiny,2)[1]
    # Explicit future change must not affect LCNU's decisions on a shared prefix.
    prefix = [(l,e) for _ in range(3) for l in range(3) for e in (0,1)]
    def prefix_states(tail):
        p=policies.LayerCycleNextUsePolicy(4, num_layers=3, prior=.5)
        p.bind_trace(prefix+tail)
        states=[]
        for key in prefix:
            states.append((p.on_access(key),tuple(p.resident)))
        return states
    assert prefix_states([(0,2),(1,3)]) == prefix_states([(0,3),(1,2)])
    out={"upstream_commit":UPSTREAM_PIN,"source_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
         "python":sys.version,"verified_brute_opt_cases":n,"negative_control":"PASS: LRU worse than OPT on cyclic trace",
         "prefix_causality":"PASS: upstream LCNU (default no decode-width)","single_tier":[],"dual_tier":[]}
    for seed in SEEDS:
        for ri,regime in enumerate(REGIMES):
            trace=gen(24,48,4,96,regime,seed+ri*101)
            accesses=[(l,e) for token in trace for l,(active,_) in enumerate(token) for e in active]
            for cap in (96,288,576):
                opt=belady.belady_simulate(accesses,cap)
                row={"seed":seed,"regime":regime,"capacity":cap,"hits":{"OPT":opt[0]},"accesses":len(accesses)}
                for name, policy in (("LRU",policies.LRUPolicy(cap)),("LFU",policies.LFUPolicy(cap)),
                    ("LCNU",policies.LayerCycleNextUsePolicy(cap,num_layers=24,prior=4/48))):
                    h,m,_=policies.simulate(policy,accesses)
                    assert h+m==len(accesses) and h<=opt[0]
                    row["hits"][name]=h
                out["single_tier"].append(row)
        for name,cls in (("champion",champion.MoETierPolicy),("LRU_demand",LRU),("LCNU_adapt_demand",LCNUAdapter),("LCNU_adapt_window",LCNUWindow)):
            result=verify(SimpleNamespace(MoETierPolicy=cls),meta,seed_base=seed)
            out["dual_tier"].append({"seed":seed,"policy":name,**result})
            print(seed,name,result["score"],file=sys.stderr)
    print(json.dumps(out,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--wingnut",default=".")
    p.add_argument("--upstream")
    p.add_argument("--flat-export")
    run(p.parse_args())
