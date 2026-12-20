"""Read-only audit of exact pinned MoE-Infinity CostFit shadow policies.
Run with --wingnut and --upstream checkout roots; --flat-export points to
a directory containing wingnut_runner.py. No physical migration is performed.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from compare_cap002 import runner_functions
SEEDS=(20261216,20261220,20261224)
REGIMES=("skewed","phase_shift","uniform")
UPSTREAM_PIN="a306c25df26f0669d3d3636cf1e417e48bf057c1"

def active_inner(pol):
    # Recursively resolve nested rotation head to actual simulated resident set.
    if hasattr(pol,"_inners"):
        return active_inner(pol._inners[pol.choice])
    if hasattr(pol,"lcnu") and hasattr(pol,"s3fifo"):
        return active_inner(pol.lcnu if pol.choice=="lcnu" else pol.s3fifo)
    return pol

def run_policy(policy, accesses):
    policy.bind_trace(accesses)
    transfers=0
    switch_events=0
    hit_without_residence=0
    for key in accesses:
        before=active_inner(policy)
        present=key in before.resident
        hit=policy.on_access(key)
        after=active_inner(policy)
        if hit and not present:
            hit_without_residence+=1
        if before is not after:
            switch_events+=1
            transfers+=len(set(after.resident)-set(before.resident))
        assert len(after.resident)<=policy.capacity
    assert policy.hits+policy.misses==len(accesses)
    return {"hits":policy.hits,"misses":policy.misses,"switch_events":switch_events,
            "new_residents_at_switch":transfers,"credited_hit_absent_before_access":hit_without_residence}

def main(args):
    sys.path.insert(0,str(Path(args.upstream).resolve()))
    from benchmarks.cache_simulator import policies
    from benchmarks.cache_simulator import belady_cache_simulator as opt
    root=Path(args.upstream)/"benchmarks/cache_simulator"
    paths=[root/"policies.py",root/"belady_cache_simulator.py",*[root/"research"/("policies_"+s+".py") for s in ("costfit","costfit3","rothead","shared_costfit")]]
    path=Path(args.flat_export)/"wingnut_runner.py" if args.flat_export else Path(args.wingnut)/"wingnut_bench/runner.py"
    gen,_=runner_functions(path)
    results={"upstream_commit":UPSTREAM_PIN,"python":sys.version,"source_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [path,*paths]},"capacity":288,"results":[]}
    # A dedicated synthetic forced switch shows that warm shadow residency
    # cannot be acquired by one physical cache at zero transfer cost.
    p=policies.build_policy("costfit",2,num_layers=2,prior=.5)
    p._mass={"lcnu":[0.,100.],"s3fifo":[100.,100.]}
    p._sw_mass=0
    p._re_arbitrate()
    assert p.choice=="s3fifo" and p.switches==1
    mass=p._sw_mass
    p._mass={"lcnu":[0.,100.],"s3fifo":[100.,100.]}
    for _ in range(10):
        p._re_arbitrate()
    assert p._sw_mass==mass  # no decay when no switch in inspected revision
    results["control"]="PASS: forced switch; switch mass constant across no-switch arbitration calls (source behavior, not necessarily desired)"
    for seed in SEEDS:
        for ri,regime in enumerate(REGIMES):
            trace=gen(24,48,4,96,regime,seed+ri*101)
            accesses=[(l,e) for token in trace for l,(active,_) in enumerate(token) for e in active]
            cap=288
            o=opt.belady_simulate(accesses,cap)[0]
            row={"seed":seed,"regime":regime,"accesses":len(accesses),"offline_opt_hits":o,"policies":{}}
            for name in ("lcnu","s3fifo","costfit","costfit3","shared_costfit","shared_costfit3"):
                kwargs={} if name=="s3fifo" else {"num_layers":24,"prior":4/48}
                policy=policies.build_policy(name,cap,**kwargs)
                row["policies"][name]=run_policy(policy,accesses)
            for x,y in (("costfit","shared_costfit"),("costfit3","shared_costfit3")):
                assert row["policies"][x]==row["policies"][y]
            print(seed,regime,[(n,d["hits"],d["switch_events"],d["new_residents_at_switch"]) for n,d in row["policies"].items()],file=sys.stderr,flush=True)
            results["results"].append(row)
    results["shared_parity"]="PASS: aggregate hits, misses, observed switch events, incoming residency and credited-hit check in all 18 paired cells"
    print(json.dumps(results,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--wingnut",default=".")
    p.add_argument("--upstream",required=True)
    p.add_argument("--flat-export")
    main(p.parse_args())
