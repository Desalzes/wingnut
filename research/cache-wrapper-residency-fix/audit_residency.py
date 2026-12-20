"""Read-only cache-wrapper residency reporting regression.
Run --upstream <reviewed checkout> --variant original|corrected.
Tests the demand-only interface; does not expose wrappers as prefetch mutators.
"""
import argparse
import ast
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import List, Tuple
NAMES=("rothead","hotfit","shadowfit","decayfit","costfit","costfit3","shared_costfit","shared_costfit3")
KEY_NAMES=NAMES[2:]
PIN="a306c25df26f0669d3d3636cf1e417e48bf057c1"

def leaf(p):
    if hasattr(p,"_inners"):
        return leaf(p._inners[p.choice])
    if hasattr(p,"lcnu") and hasattr(p,"s3fifo"):
        return leaf(p.lcnu if p.choice=="lcnu" else p.s3fifo)
    return p

def main(args):
    root=Path(args.upstream).resolve()
    sys.path.insert(0,str(root))
    from benchmarks.cache_simulator.policies import build_policy
    pth=root/"tests/python/unit/test_shared_costfit_parity.py"
    node=next(n for n in ast.parse(pth.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="gen_regime_flip")
    ns={"random":random,"NUM_LAYERS":8,"List":List,"Key":Tuple[int,int]}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(pth),"exec"),ns)
    keys=ns["gen_regime_flip"](n=64000,seed=1,seg=12288,rotate_p=1.0)
    corrected=args.variant=="corrected"
    out={"upstream_pin":PIN,"variant":args.variant,"accesses":len(keys),"capacity":64,
         "source_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((root/"benchmarks/cache_simulator").rglob("policies*.py"))},
         "generator_sha256":hashlib.sha256(pth.read_bytes()).hexdigest(),"results":{}}
    for name in NAMES:
        p=build_policy(name,64,num_layers=8,prior=1/16)
        # First access must create residency; keys contract, if declared,
        # must return that set rather than accessing a nonexistent attribute.
        p.on_access(keys[0])
        public_after_one=list(p.resident)
        actual_after_one=list(leaf(p).resident)
        keys_error=None
        key_value=None
        if name in KEY_NAMES:
            try:key_value=sorted(p.keys)
            except AttributeError as e:keys_error=str(e)
        if corrected:
            assert public_after_one==actual_after_one and actual_after_one
            if name in KEY_NAMES:assert keys_error is None and key_value==sorted(actual_after_one)
        else:
            if name in NAMES[:2]:assert not public_after_one and actual_after_one
            if name in KEY_NAMES:assert keys_error is not None
        p=build_policy(name,64,num_layers=8,prior=1/16)
        digest=hashlib.sha256()
        mismatches=0
        max_hidden=0
        choice_counts={}
        for key in keys:
            h=p.on_access(key)
            digest.update(bytes([int(h)]))
            digest.update(p.choice.encode())
            actual=leaf(p).resident
            observed=p.resident
            assert len(actual)<=p.capacity
            choice_counts[p.choice]=choice_counts.get(p.choice,0)+1
            if list(observed)!=list(actual):
                mismatches+=1
                max_hidden=max(max_hidden,len(set(actual)-set(observed)))
            if corrected and name in KEY_NAMES:
                assert p.keys==set(actual)
        assert p.hits+p.misses==len(keys)
        if corrected:assert mismatches==0
        elif name in ("rothead","hotfit","costfit3","shared_costfit3"):assert mismatches>0
        out["results"][name]={"first_public":public_after_one,"first_active":actual_after_one,
           "keys_error":keys_error,"keys_value":key_value,"mismatches":mismatches,"max_hidden":max_hidden,
           "hits":p.hits,"misses":p.misses,"switches":p.switches,"choice_counts":choice_counts,"decision_digest":digest.hexdigest()}
        print(args.variant,name,"mismatches",mismatches,"hits",p.hits,"switches",p.switches,file=sys.stderr,flush=True)
    print(json.dumps(out,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--upstream",required=True)
    p.add_argument("--variant",choices=("original","corrected"),required=True)
    main(p.parse_args())
