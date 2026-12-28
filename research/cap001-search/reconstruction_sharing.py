import sys, itertools
sys.path.insert(0, "capsules/CAP-001")
import submission as champ
import, random, collections
nodes,outs=champ.build_mul16_circuit()
W=[('A',tuple(int(i==k) for i in range(16))) for k in range(16)]+[('B',tuple(int(i==k) for i in range(16))) for k in range(16)]
prods=[]; Pv={}  # wire -> vector over products
for op,u,v in nodes:
    idx=len(W)
    if op=='MUL18':
        Pv[idx]={len(prods):1}; prods.append((W[u][1],W[v][1])); W.append(('P',None))
    elif op in('ADD_P','SUB_P'):
        s=1 if op=='ADD_P' else -1; d=collections.Counter(Pv[u])
        for k,c in Pv[v].items(): d[k]+=s*c
        Pv[idx]={k:c for k,c in d.items() if c}; W.append(('P',None))
    else:
        s=1 if op.startswith('ADD') else -1; W.append((op[-1],tuple(a+s*b for a,b in zip(W[u][1],W[v][1]))))
rows=[Pv[o] for o in outs]
print("products",len(prods),"nnz",sum(len(r) for r in rows),"naive adds",sum(len(r)-1 for r in rows), "coef set",set(c for r in rows for c in r.values()))
A=set(p[0] for p in prods); B=set(p[1] for p in prods)
nl=lambda S:sum(sum(abs(x) for x in v)>1 for v in S)
print("distinct A forms",len(A),"nonlimb",nl(A),"B nonlimb",nl(B))

# Paar greedy with signs
def paar(rows,rng=None,tiebreak=0):
    rows=[dict(r) for r in rows]; nv=max(k for r in rows for k in r)+1; adds=0
    while True:
        cnt=collections.Counter()
        for r in rows:
            ks=sorted(r)
            for i in range(len(ks)):
                for j in range(i+1,len(ks)):
                    a,b=ks[i],ks[j]; cnt[(a,b,r[a]*r[b])]+=1
        if not cnt: break
        mx=max(cnt.values())
        if mx<2: break
        cands=[k for k,v in cnt.items() if v==mx]
        a,b,s=rng.choice(cands) if rng else cands[0]
        new=nv; nv+=1; adds+=1
        for r in rows:
            if a in r and b in r and r[a]*r[b]==s:
                ca=r.pop(a); r.pop(b); r[new]=ca
    adds+=sum(len(r)-1 for r in rows)
    return adds
print("paar",paar(rows))
rng=random.Random(1); print("paar random best",min(paar(rows,rng) for _ in range(40)))
