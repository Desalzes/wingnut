"""Test old vs candidate switch-mass semantics against inspected upstream files.
Run separately with --upstream <pinned or patched checkout> --variant original|corrected.
No external datasets or GPU; all traces synthetic. Patch changes two classes only.
"""
import argparse
import hashlib
import itertools
import json
import math
import random
import sys
from pathlib import Path
from types import SimpleNamespace

PIN = "a306c25df26f0669d3d3636cf1e417e48bf057c1"
NAMES = ("costfit", "costfit3", "shared_costfit", "shared_costfit3", "follow")

def controller(p):
    return p.cf if hasattr(p, "cf") else p

def probe(p, target, lead):
    for name in p._mass:
        p._mass[name] = [100*(.5+lead if name==target else .5),100.]
    p._re_arbitrate()

def targeted(p, name, corrected):
    cf = controller(p)
    # Isolate controller from cache policies to hold rates equal while idle.
    # FOLLOW is tested against its own nested controller here.
    cf._inners = {k:SimpleNamespace(on_access=lambda key:False) for k in cf._inners}
    probe(cf,"s3fifo",.02)
    assert cf.choice=="s3fifo" and cf.switches==1 and cf._sw_mass==1
    checkpoints = [cf._sw_mass]
    for _ in range(2):
        for i in range(cf.HALF_LIFE):
            cf.on_access((0,0))
        checkpoints.append(cf._sw_mass)
    assert cf.switches==1
    want=[1.,.5,.25] if corrected else [1.,1.,1.]
    assert all(math.isclose(a,b,rel_tol=1e-10) for a,b in zip(checkpoints,want))
    # A 0.6pp lead is enough only when the documented penalty has decayed.
    barrier=cf.MARGIN+cf.GAMMA*cf._sw_mass
    probe(cf,"lcnu",.006)
    assert (cf.choice=="lcnu")==corrected
    if corrected:
        assert math.isclose(cf._sw_mass,1.25,rel_tol=1e-10)
    else:
        assert cf._sw_mass==1
    return {"policy":name,"checkpoints":checkpoints,"barrier_at_two_half_lives":barrier,
            "challenger_lead":.006,"switched_back":cf.choice=="lcnu",
            "mass_after_probe":cf._sw_mass}

def trace(seed,layers,experts,topk,tokens,shift,a):
    rng=random.Random(seed)
    perms=[]
    for _ in range(2):
        p=list(range(experts)); rng.shuffle(p);perms.append(p)
    cum=list(itertools.accumulate(1/(i+1)**a for i in range(experts)))
    out=[]
    for t in range(tokens):
        p=perms[(t//shift)%2]
        for l in range(layers):
            picked=set()
            while len(picked)<topk:
                picked.add(rng.choices(p,cum_weights=cum)[0])
            out.extend((l,e) for e in sorted(picked))
    return out

def replay(p, keys):
    cf=controller(p)
    digest=hashlib.sha256()
    switches=[]
    for i,k in enumerate(keys):
        before_switch=cf.switches
        hit=p.on_access(k)
        if cf.switches!=before_switch:
            switches.append([i+1,cf.choice,cf._sw_mass])
        digest.update(bytes([int(hit)]))
        digest.update(cf.choice.encode())
        if hasattr(p,"check_invariants"):
            p.check_invariants()
        else:
            assert len(p.resident)<=p.capacity
    assert p.hits+p.misses==len(keys)
    return {"hits":p.hits,"misses":p.misses,"switches":switches,
            "final_mass":cf._sw_mass,"decision_digest":digest.hexdigest(),
            "fallbacks":getattr(p,"fallbacks",None)}

def main(args):
    root=Path(args.upstream).resolve()
    sys.path.insert(0,str(root))
    from benchmarks.cache_simulator.policies import build_policy
    from benchmarks.cache_simulator.belady_cache_simulator import belady_simulate
    out={"upstream_pin":PIN,"variant":args.variant,"python":sys.version,
         "source_sha256":{str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.glob("benchmarks/cache_simulator/**/*.py"))
            if p.name in ("policies.py","policies_costfit.py","policies_costfit3.py","policies_rothead.py","policies_shared_costfit.py","policies_follow.py","belady_cache_simulator.py")},
         "targeted":[],"replays":[]}
    for name in NAMES:
        p=build_policy(name,24,num_layers=4,prior=2/32)
        out["targeted"].append(targeted(p,name,args.variant=="corrected"))
    # Short and >= two-half-life workloads, fixed before looking at outcomes.
    configs=((0,4,32,2,1126,100,1.,24),(1,4,32,2,1126,300,1.2,20),
             (0,4,16,2,1126,300,1.5,16),(0,4,32,2,12000,900,1.,24),
             (1,4,32,2,12000,2400,1.2,20))
    for seed,l,e,k,t,s,a,cap in configs:
        keys=trace(seed,l,e,k,t,s,a)
        row={"config":[seed,l,e,k,t,s,a,cap],"accesses":len(keys),"opt_hits":belady_simulate(keys,cap)[0],"policies":{}}
        for name in NAMES:
            r=replay(build_policy(name,cap,num_layers=l,prior=k/e),keys)
            row["policies"][name]=r
            print(args.variant,seed,t,name,r["hits"],len(r["switches"]),file=sys.stderr,flush=True)
        for x,y in (("costfit","shared_costfit"),("costfit3","shared_costfit3")):
            assert row["policies"][x]==row["policies"][y], (x,y,row["config"])
        assert row["policies"]["follow"]["hits"] <= row["opt_hits"]
        out["replays"].append(row)
    print(json.dumps(out,indent=2))

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--upstream",required=True)
    ap.add_argument("--variant",choices=("original","corrected"),required=True)
    main(ap.parse_args())
