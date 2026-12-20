"""Single-cache transfer accounting for pinned upstream shadow-policy replay.
No timings, GPU execution, or changes to upstream policy logic.
"""
import argparse, ast, hashlib, json, random, sys
from pathlib import Path
from typing import List, Tuple
from compare_cap002 import runner_functions

PIN="a306c25df26f0669d3d3636cf1e417e48bf057c1"
NAMES=("lcnu","s3fifo","rothead","costfit","costfit3","follow")
ALPHAS=(0,0.25,0.5,1,2)
def leaf(p):
    if hasattr(p,"_inners"):return leaf(p._inners[p.choice])
    if hasattr(p,"lcnu") and hasattr(p,"s3fifo"):return leaf(p.lcnu if p.choice=="lcnu" else p.s3fifo)
    return p

def charge(before,after,key):
    return int(key not in before),len(after-before-{key})

def controls():
    # Warm shadow "hit" on absent demand: must fetch demand AND missing residents.
    assert charge({1,2},{3,4},3)==(1,1)
    # If demand was already present, only non-demand target loads are charged.
    assert charge({1,2},{1,3},1)==(0,1)
    # Target retains demand: no double billing.
    assert charge({1,2},{2,3},3)==(1,0)
    assert charge({1,2},{1,2},1)==(0,0)
    # Demand bypass is still charged.
    assert charge({1,2},{1,2},3)==(1,0)

def replay(p,trace):
    p.bind_trace(trace)
    active=leaf(p)
    before=set(active.resident)
    reported=physical=migration=0
    false_hits=false_misses=0
    events=[]
    demand_not_retained=0
    digest=hashlib.sha256()
    for i,key in enumerate(trace):
        assert len(before)<=p.capacity
        hit=p.on_access(key)
        new=leaf(p)
        after=set(new.resident)
        assert len(after)<=p.capacity
        d,m=charge(before,after,key)
        physical+=d; migration+=m;reported+=int(not hit)
        false_hits+=int(hit and d);false_misses+=int(not hit and not d)
        demand_not_retained+=int(key not in after)
        if active is not new:
            events.append(dict(access_index=i,old_leaf=type(active).__name__,new_leaf=type(new).__name__,
                demand_load=d,reported_miss=int(not hit),extra_loads=m,pre_size=len(before),post_size=len(after),
                post_old_inner_delta=len(after-set(active.resident)),terminal=i==len(trace)-1))
        else:
            assert m==0, (i,m,type(p).__name__)
            assert d==int(not hit), (i,d,hit,type(p).__name__)
        digest.update(bytes([int(hit)]))
        before=after;active=new
    assert p.hits+p.misses==len(trace) and p.misses==reported
    assert physical==reported+false_hits-false_misses
    # exclude gratuitous terminal migration, since no next demand needs target state
    terminal=sum(e["extra_loads"] for e in events if e["terminal"])
    billable=migration-terminal
    return dict(reported_hits=p.hits,reported_misses=reported,physical_demand_loads=physical,
                migration_loads=migration,terminal_migration_loads=terminal,billable_migration_loads=billable,
                cold_shadow_hits=false_hits,shadow_false_misses=false_misses,
                demand_not_retained=demand_not_retained,leaf_switches=len(events),
                outer_switches=getattr(p,"switches",0),events=events,
                load_cost_by_alpha={str(a):physical+a*billable for a in ALPHAS},
                reported_hit_digest=digest.hexdigest())

def main(args):
    controls()
    root=Path(args.upstream).resolve()
    sys.path.insert(0,str(root))
    from benchmarks.cache_simulator.policies import build_policy
    gen,_=runner_functions(Path(args.runner))
    pth=root/"tests/python/unit/test_shared_costfit_parity.py"
    node=next(n for n in ast.parse(pth.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="gen_regime_flip")
    ns={"random":random,"NUM_LAYERS":8,"List":List,"Key":Tuple[int,int]}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(pth),"exec"),ns)
    rows=[]
    def run(label,seed,cap,layers,prior,trace):
        row=dict(workload=label,seed=seed,capacity=cap,accesses=len(trace),policies={})
        for name in NAMES:
            p=build_policy(name,cap,**({} if name=="s3fifo" else {"num_layers":layers,"prior":prior}))
            row["policies"][name]=replay(p,trace)
        rows.append(row)
        print(label,seed,cap,[(n,v["reported_misses"],v["physical_demand_loads"],v["billable_migration_loads"]) for n,v in row["policies"].items()],file=sys.stderr,flush=True)
    for seed in (20261216,20261220,20261224):
        for ri,regime in enumerate(("skewed","phase_shift","uniform")):
            trace=gen(24,48,4,96,regime,seed+ri*101)
            keys=[(l,e) for token in trace for l,(active,_) in enumerate(token) for e in active]
            run("wingnut_"+regime,seed,288,24,4/48,keys)
    for seed in (1,2,3):
        run("upstream_regime_flip",seed,64,8,1/16,ns["gen_regime_flip"](n=64000,seed=seed,seg=12288,rotate_p=1.0))
    summary={}
    for label,subset in (("wingnut",[r for r in rows if r["workload"].startswith("wingnut")]),("upstream",[r for r in rows if r["workload"]=="upstream_regime_flip"])):
        totals={}
        for n in NAMES:
            pp=[r["policies"][n] for r in subset]
            totals[n]={k:sum(p[k] for p in pp) for k in ("reported_hits","reported_misses","physical_demand_loads","billable_migration_loads","cold_shadow_hits","shadow_false_misses","outer_switches","leaf_switches")}
            t=totals[n]
            t["load_cost_by_alpha"]={str(a):t["physical_demand_loads"]+a*t["billable_migration_loads"] for a in ALPHAS}
        summary[label]=dict(accesses=sum(r["accesses"] for r in subset),policies=totals)
    print(json.dumps(dict(upstream_pin=PIN,source_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((root/"benchmarks/cache_simulator").rglob("policies*.py"))},runner_sha256=hashlib.sha256(Path(args.runner).read_bytes()).hexdigest(),generator_sha256=hashlib.sha256(pth.read_bytes()).hexdigest(),controls="PASS: 5 scripted charge checks",summary=summary,rows=rows),indent=2))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--upstream",required=True);p.add_argument("--runner",required=True);main(p.parse_args())
