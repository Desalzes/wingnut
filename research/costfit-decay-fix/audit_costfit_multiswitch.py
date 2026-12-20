"""Run the pinned upstream parity-test generator without pytest.
Uses exact gen_regime_flip from the inspected test source, no other test code.
Run once for each reviewed upstream checkout (original and patched).
"""
import argparse
import ast
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import List, Tuple
from audit_costfit_decay import replay, NAMES, PIN

def main(root):
    root=Path(root).resolve()
    sys.path.insert(0,str(root))
    from benchmarks.cache_simulator.policies import build_policy
    from benchmarks.cache_simulator.belady_cache_simulator import belady_simulate
    path=root/"tests/python/unit/test_shared_costfit_parity.py"
    tree=ast.parse(path.read_text())
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="gen_regime_flip")
    ns={"random":random,"NUM_LAYERS":8,"List":List,"Key":Tuple[int,int]}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),"exec"),ns)
    keys=ns["gen_regime_flip"](n=64000,seed=1,seg=12288,rotate_p=1.0)
    opt=belady_simulate(keys,64)[0]
    results={}
    for name in NAMES:
        results[name]=replay(build_policy(name,64,num_layers=8,prior=1/16),keys)
        print(name,results[name]["hits"],len(results[name]["switches"]),file=sys.stderr,flush=True)
    for a,b in (("costfit","shared_costfit"),("costfit3","shared_costfit3")):
        assert results[a]==results[b]
    assert results["follow"]["hits"]<=opt
    print(json.dumps({"upstream_pin":PIN,"generator_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                      "accesses":len(keys),"capacity":64,"opt_hits":opt,"policies":results},indent=2))

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--upstream",required=True)
    main(ap.parse_args().upstream)
