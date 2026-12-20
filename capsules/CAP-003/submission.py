"""Generic multi-output LUT4 synthesis without instance-specific tables.

Pack XORs of monomials into four-variable cuts, share intermediate XORs,
and contract single-fanout LUTs. A bounded deterministic multistart search
ranks complete networks by the capsule's area/depth objective.
"""
from itertools import combinations

# A local deterministic tie-break stream; no dependency on the instance seed.
class RNG:
    def __init__(self, seed):
        self.s = seed
    def rand(self):
        self.s = (1664525 * self.s + 1013904223) & 0xffffffff
        return self.s / 4294967296

def _plan(terms, packs, rng, strength, weight):
    rows = [set(row) for row in terms]
    used = [set() for row in rows]
    while True:
        freq = {}
        for row in rows:
            for x in row:
                freq[x] = freq.get(x, 0) + 1
        best = None
        score = -1e9
        for p in packs:
            ps = set(p)
            outs = [i for i,row in enumerate(rows) if ps <= row]
            if not outs:
                continue
            # Saved nonlinear LUTs and saved collector inputs.
            freed = sum(1 for x in p if len(x[0]) > 1 and freq[x] == len(outs))
            value = freed - 1 + len(outs)*(len(p)-1)*weight
            value += rng.rand()*strength
            if value > score:
                score = value
                best = (p, outs)
        if best is None or score < 0.15:
            break
        p, outs = best
        merged = tuple(sorted(m for x in p for m in x))
        for i in outs:
            rows[i].difference_update(p)
            used[i].add(merged)
    return [rows[i] | used[i] for i in range(len(rows))]

def _groups(rows,rng,strength,weight):
    left = [set(r) for r in rows]
    assigned = [[] for r in rows]
    while True:
        cands = set()
        for a,b in combinations(left,2):
            overlap = sorted(a & b)
            for k in range(2,min(4,len(overlap))+1):
                cands.update(combinations(overlap,k))
        best = None
        val = -1e9
        for g in sorted(cands):
            gs = set(g)
            eligible = [i for i,r in enumerate(left) if gs <= r and len(r)-len(g) <= 4*(3-len(assigned[i]))]
            if len(eligible) < 2:
                continue
            # Account for groups that don't actually reduce private gates.
            saving = 0
            for i in eligible:
                slots = 4-len(assigned[i])
                n = len(left[i])
                before = max(0,(n-slots+2)//3)
                after = max(0,(n-len(g)-(slots-1)+2)//3)
                saving += before-after
            score = saving-1 + weight*(len(eligible)-1) + 0.07*len(g) + strength*rng.rand()
            if score > val:
                val,best=score,(g,eligible)
        if best is None or val < 0.35:
            break
        g,eligible = best
        for i in eligible:
            left[i].difference_update(g)
            assigned[i].append(g)
    freq={}
    for r in left:
        for x in r:
            freq[x]=freq.get(x,0)+1
    for g in {g for row in assigned for g in row}:
        for x in g:
            freq[x]=freq.get(x,0)+1
    for i,r in enumerate(left):
        rest=sorted(r)
        slots=4-len(assigned[i])
        needed=max(0,(len(rest)-slots+2)//3)
        for j in range(needed):
            # Spend spare collector pins to use smaller LUT cuts when that
            # enables single-use monomial gates to fold into their consumer.
            lower=max(2,len(rest)-((needed-j-1)*4+slots-needed))
            candidates=[]
            for k in range(lower,min(4,len(rest))+1):
                for g in combinations(rest,k):
                    expandable=[x for x in g if freq[x]==1 and len(set(v for m in x for v in m))<=5-k]
                    merit=(bool(expandable),-k,rng.rand())
                    candidates.append((merit,g))
            g=max(candidates)[1]
            assigned[i].append(g)
            rest=[x for x in rest if x not in g]
        assigned[i].extend((x,) for x in rest)
    return assigned

def _build(n,groups):
    gates=[]
    def emit(pins,mask):
        p=list(pins)+[n]*(4-len(pins))
        gates.append(tuple(p+[mask]))
        return n+len(gates)
    def block(b):
        pins=sorted({v for m in b for v in m})
        if len(b)==1 and len(b[0])==1:
            return pins[0]
        masks=[sum(1<<pins.index(v) for v in m) for m in b]
        mask=sum(1<<r for r in range(16) if sum(r&m==m for m in masks)%2)
        return emit(pins,mask)
    def xor(w):
        if len(w)==1:
            return w[0]
        return emit(w,sum(1<<r for r in range(16) if (r&((1<<len(w))-1)).bit_count()%2))
    wires={}
    mids={}
    outputs=[]
    for row in groups:
        for g in row:
            for b in g:
                if b not in wires:
                    wires[b]=block(b)
            if g not in mids:
                mids[g]=xor([wires[b] for b in g])
        outputs.append(xor([mids[g] for g in row]))
    return gates,outputs

def _compact(n,net):
    """Contract single-fanout LUTs if the combined cut still has <=4 inputs."""
    gates,outputs=net
    nodes={n+i+1:(tuple(g[:4]),g[4]) for i,g in enumerate(gates)}
    for w in sorted(nodes):
        pins,mask=nodes[w]
        while True:
            refs={}
            for q,m in nodes.values():
                for x in set(q):
                    refs[x]=refs.get(x,0)+1
            for x in outputs:
                refs[x]=refs.get(x,0)+1
            changed=False
            for x in sorted(set(pins)):
                if x not in nodes or refs[x]!=1:
                    continue
                xp,xm=nodes[x]
                cut=sorted((set(pins)-{x,n}) | (set(xp)-{n}))
                if len(cut)>4:
                    continue
                newmask=0
                for r in range(16):
                    def bit(v):
                        return 0 if v==n else (r>>cut.index(v))&1
                    y=(xm>>sum(bit(v)<<i for i,v in enumerate(xp)))&1
                    idx=sum((y if v==x else bit(v))<<i for i,v in enumerate(pins))
                    newmask|=((mask>>idx)&1)<<r
                pins=tuple(cut+[n]*(4-len(cut)))
                mask=newmask
                del nodes[x]
                nodes[w]=(pins,mask)
                changed=True
                break
            if not changed:
                break
    remap={i:i for i in range(n+1)}
    result=[]
    depth=[0]*(n+1)
    for w,(pins,mask) in sorted(nodes.items()):
        p=tuple(remap[x] for x in pins)
        remap[w]=n+len(result)+1
        result.append(p+(mask,))
        depth.append(1+max(depth[x] for x in p))
    out=[remap[x] for x in outputs]
    return len(result)*(10+max(depth[x] for x in out)),(result,out)

def synthesize_lut4_netlist(num_vars,output_anf):
    terms=[tuple((m,) for m in sorted(set(row))) for row in output_anf]
    mon=sorted(set(x for row in terms for x in row))
    support={x:set(x[0]) for x in mon}
    packs=[]
    for row in terms:
        for k in range(2,5):
            for p in combinations(row,k):
                if len(set().union(*(support[x] for x in p)))<=4:
                    packs.append(p)
    packs=sorted(set(packs))
    best=None
    cost=10**9
    # First explore diverse packings, then revisit the strongest ten with
    # different depth-two sharing and grouping priorities.
    shortlist=[]
    for t in range(100):
        rng=RNG(t+1)
        rows=_plan(terms,packs,rng,(t%7)*0.35,0.12+(t%11)*0.055)
        groups=_groups(rows,rng,(t%8)*0.26,(t%9)*0.2)
        c,net=_compact(num_vars,_build(num_vars,groups))
        shortlist.append((c,t,rows))
        if c<cost:
            cost,best=c,net
    for _,t,rows in sorted(shortlist)[:10]:
        for j in range(20):
            rng=RNG(1000+t*20+j)
            groups=_groups(rows,rng,(j%6)*0.6,(j%5)*0.22)
            c,net=_compact(num_vars,_build(num_vars,groups))
            if c<cost:
                cost,best=c,net
    return best
