import sys; from functools import lru_cache
sys.setrecursionlimit(10000); KMAX=int(sys.argv[1])
def comb(x,y,sub):
    if y is None: return x
    if x is None: return y if not sub else (y[1],y[0])
    return (x[0]+y[1],x[1]+y[0]) if sub else (x[0]+y[0],x[1]+y[1])
ok=lambda w:all(c is None or (c[0]<=2 and c[1]<=2) for c in w)
@lru_cache(None)
def f(wa,wb):
    return F(wa,wb)
@lru_cache(None)
def F(wa,wb):
    na=sum(c is not None for c in wa); nb=sum(c is not None for c in wb)
    best=(na*nb,'S')
    n=max(len(wa),len(wb))
    if na<=1 or nb<=1: return best
    A=list(wa)+[None]*(n-len(wa)); B=list(wb)+[None]*(n-len(wb))
    for h in range(1,n):
        al,ah,bl,bh=tuple(A[:h]),tuple(A[h:]),tuple(B[:h]),tuple(B[h:])
        m=max(h,n-h)
        for sub in (0,1):
            for oa in (0,1):
                for ob in (0,1):
                    if not sub and (oa or ob): continue
                    def mid(l,hh,o):
                        l=list(l)+[None]*(m-len(l)); hh=list(hh)+[None]*(m-len(hh))
                        return tuple(comb(hh[i],l[i],sub) if o else comb(l[i],hh[i],sub) for i in range(m))
                    ma,mb=mid(al,ah,oa),mid(bl,bh,ob)
                    if not ok(ma) or not ok(mb): continue
                    c=F(al,bl)[0]+F(ah,bh)[0]+F(ma,mb)[0]
                    if c<best[0]: best=(c,(h,sub,oa,ob))
    # k-way pairwise: blocks of size s
    for k in range(3,min(n,KMAX)+1):
        s_=-(-n//k)
        if s_*(k-1)>=n: continue
        blk=lambda W,i: tuple((list(W)+[None]*(s_*k-len(W)))[i*s_:(i+1)*s_])
        c=0
        for i in range(k): c+=F(blk(A,i),blk(B,i))[0]
        for i in range(k):
            for j in range(i+1,k):
                bb=None
                for sub in (0,1):
                    for oa in (0,1):
                        for ob in (0,1):
                            if not sub and (oa or ob): continue
                            def mid(l,hh,o): return tuple(comb(hh[t],l[t],sub) if o else comb(l[t],hh[t],sub) for t in range(s_))
                            ma,mb=mid(blk(A,i),blk(A,j),oa),mid(blk(B,i),blk(B,j),ob)
                            if ok(ma) and ok(mb):
                                v=F(ma,mb)[0]
                                if bb is None or v<bb: bb=v
                if bb is None: c=10**9;break
                c+=bb
        if c<best[0]: best=(c,('k',k))
    return best
for n in (3,4,5,6,8,12,16):
    w=tuple([(1,0)]*n); print(n,F(w,w),F.cache_info().currsize,flush=True)
