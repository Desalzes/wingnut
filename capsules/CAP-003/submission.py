# CAP-003: runtime mixed-depth multi-output ANF -> LUT4 DAG synthesis.
#
# Synthesizes any degree-<=4 multi-output Algebraic Normal Form (ANF) system at run time
# with zero precomputed instance tables, combining four hardware-level LUT4 properties:
# 1. Non-fragmenting Depth-1 multi-monomial packing (same-signature merging, disjoint
#    output-cover partitioning, fanout-preserving subset packing, and spare-pin linear
#    piggybacking into unused LUT4 inputs).
# 2. Mixed-depth functional inlining and prefix factoring: low-fanout degree-2/3 terms
#    and sub-product-factored degree-4 terms are folded directly into Depth-2/3 LUT4
#    truth tables whenever pin slack permits, eliminating standalone Depth-1 LUTs.
# 3. Strict Depth-<=3 cross-output subsum sharing with optional 3/4-pin compression stones.
# 4. GF(2) 3-of-4 differential reuse ((a ^ b ^ c ^ d) ^ d = a ^ b ^ c), allowing an
#    output with spare collector pins to reuse an existing Depth-2 LUT via 1-wire XOR
#    cancellation at zero additional LUT cost.

from __future__ import annotations
from itertools import combinations
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

Gate = Tuple[int, int, int, int, int]
Item = Tuple[int, ...]


def _xor_of_products(products: Sequence[Sequence[int]]) -> int:
    mask = 0
    for prod in products:
        want = sum(1 << p for p in prod)
        mask ^= sum(1 << r for r in range(16) if (r & want) == want)
    return mask


def _emit(gates: List[Gate], memo: Dict[Tuple[Item, ...], int], nv: int, items: Iterable[Item]) -> int:
    odd: Set[Item] = set()
    for it in items:
        odd.symmetric_difference_update((tuple(sorted(set(it))),))
    norm = tuple(sorted(odd))
    if not norm or (len(norm) == 1 and len(norm[0]) == 1):
        return norm[0][0] if norm else nv
    if norm not in memo:
        pins = sorted({w for it in norm for w in it}, reverse=True)
        slot, pad = {w: i for i, w in enumerate(pins)}, pins + [nv] * (4 - len(pins))
        gates.append((pad[0], pad[1], pad[2], pad[3], _xor_of_products([tuple(slot[w] for w in it) for it in norm])))
        memo[norm] = nv + len(gates)
    return memo[norm]


def _pack_d2(items_set: Set[Item], budget: int) -> Tuple[bool, List[Tuple[Item, ...]], Tuple[Item, ...]]:
    if budget < 0 or not items_set:
        return budget >= 0, [], ()
    all_pins = {w for it in items_set for w in it}
    if len(all_pins) <= budget:
        return True, [], tuple(sorted(items_set))
    multi = sorted([it for it in items_set if len(it) > 1], key=lambda it: (-len(it), it))
    singles = sorted([it for it in items_set if len(it) == 1])
    if budget == 0 or len(multi) > 10:
        return False, [], ()
    m_pins = [frozenset(it) for it in multi]
    for max_d in range(1, budget + 1):
        rem_cap = budget - max_d
        if len(all_pins) > 4 * max_d + rem_cap:
            continue
        caps = [4] * max_d + ([rem_cap] if rem_cap > 0 else [])
        nb = len(caps)
        bins_p, bins_i, sol = [frozenset() for _ in range(nb)], [[] for _ in range(nb)], []

        def dfs(idx: int) -> bool:
            if idx == len(multi):
                used = frozenset().union(*bins_p)
                if sum(1 for (w,) in singles if w not in used) > sum(caps[i] - len(bins_p[i]) for i in range(nb)):
                    return False
                rb, rbp = [list(b) for b in bins_i], [set(bp) for bp in bins_p]
                order_b = ([nb - 1] + list(range(max_d))) if rem_cap > 0 else list(range(max_d))
                for (w,) in singles:
                    if not any(w in rbp[i] and (rb[i].append((w,)) or True) for i in order_b):
                        i = next(j for j in range(nb) if len(rbp[j]) < caps[j])
                        rbp[i].add(w)
                        rb[i].append((w,))
                sol.append(([tuple(rb[i]) for i in range(max_d) if rb[i]], tuple(rb[max_d]) if rem_cap > 0 else ()))
                return True
            ps, it, tried_e = m_pins[idx], multi[idx], False
            for i in range(nb):
                bp, is_d2 = bins_p[i], i < max_d
                if (not is_d2 or bp or not tried_e) and len(bp | ps) <= caps[i]:
                    bins_p[i] = bp | ps
                    bins_i[i].append(it)
                    if dfs(idx + 1):
                        return True
                    bins_i[i].pop()
                    bins_p[i] = bp
                tried_e = tried_e or (is_d2 and not bp)
            return False

        if dfs(0):
            return True, sol[0][0], sol[0][1]
    return False, [], ()


def _min_d2(items_set: Set[Item], budget: int) -> int:
    if budget < 0 or not items_set:
        return 99 if budget < 0 else 0
    if all(len(it) == 1 for it in items_set):
        return 0 if len(items_set) <= budget else (99 if len(items_set) > 4 * budget else (len(items_set) - budget + 2) // 3)
    ok, grps, _ = _pack_d2(items_set, budget)
    return len(grps) if ok else 99


def _fallback(nv: int, output_anf: Sequence[Sequence[Item]]) -> Tuple[List[Gate], List[int]]:
    gates, memo, wires, outs = [], {}, {}, []
    for mon in {tuple(m) for terms in output_anf for m in terms if len(m) > 1}:
        cur = list(mon)
        while len(cur) > 4:
            cur = [_emit(gates, memo, nv, [tuple(cur[:4])])] + cur[4:]
        wires[mon] = _emit(gates, memo, nv, [tuple(cur)])
    for terms in output_anf:
        lay = [nv] if not terms else [wires[tuple(m)] if len(m) > 1 else m[0] for m in terms]
        while len(lay) > 1:
            lay = [_emit(gates, memo, nv, [(w,) for w in lay[i : i + 4]]) for i in range(0, len(lay), 4)]
        outs.append(lay[0])
    return gates, outs


def _run_mode(nv: int, output_anf: Sequence[Sequence[Item]], mab: int, ex1: bool, smp: int) -> Optional[Tuple[List[Gate], List[int]]]:
    n_out, d1_gates = len(output_anf), []
    out_rem = [set(tuple(m) for m in terms) for terms in output_anf]
    mm_map = lambda: {m: sum(1 << o for o in range(n_out) if m in out_rem[o]) for m in set().union(*out_rem)}
    drop = lambda mons, msk: [out_rem[o].difference_update(mons) for o in range(n_out) if (msk >> o) & 1]
    while True:
        mm = mm_map()
        non1, best_act, best_val = sorted([m for m in mm if len(m) > 1], key=lambda m: (-len(m), m)), None, (0, 0)
        for i, m1 in enumerate(non1):
            msk1, s1 = mm[m1], set(m1)
            for m2 in non1[i + 1 :]:
                if mm[m2] == msk1 and len(s1 | set(m2)) <= 4:
                    pack, u = [m1, m2], s1 | set(m2)
                    for m3 in non1[i + 1 :]:
                        if m3 not in pack and mm[m3] == msk1 and len(u | set(m3)) <= 4:
                            pack, u = pack + [m3], u | set(m3)
                    if ((len(pack) - 1) * 1000 + msk1.bit_count() * (len(pack) - 1), -len(u)) > best_val:
                        best_val, best_act = ((len(pack) - 1) * 1000 + msk1.bit_count() * (len(pack) - 1), -len(u)), [(set(pack), msk1)]
            cands = [m for m in non1 if m != m1 and (mm[m] & ~msk1) == 0 and len(s1 | set(m)) <= 4]
            for a, c1 in enumerate(cands):
                for c2 in cands[a + 1 :]:
                    if (mm[c1] ^ mm[c2]) == msk1 and (1000 + msk1.bit_count(), 0) > best_val:
                        best_val, best_act = (1000 + msk1.bit_count(), 0), [({m1, c1}, mm[c1]), ({m1, c2}, mm[c2])]
            for ms in non1:
                if ms != m1 and (msk1 & ~mm[ms]) == 0 and msk1 != mm[ms] and len(s1 | set(ms)) <= 4:
                    val = (msk1.bit_count() * 10 + 4 - len(ms), 0) if msk1.bit_count() >= mab else ((50, 0) if msk1.bit_count() == 1 and len(ms) == 2 and mm[ms].bit_count() == 2 else (0, 0))
                    if val > best_val:
                        best_val, best_act = val, [({m1, ms}, msk1)]
        if best_act is None:
            break
        for gset, gmsk in best_act:
            d1_gates.append([gset, gmsk])
            drop(gset, gmsk)
    mm = mm_map()
    for m in sorted([m for m in mm if len(m) > 1], key=lambda m: (-len(m), m)):
        d1_gates.append([{m}, mm[m]])
        drop((m,), mm[m])
    for allow_new in (False, True):
        while True:
            mm, hit = mm_map(), False
            for m1 in sorted([m for m in mm if len(m) == 1], key=lambda m: (-mm[m].bit_count(), m)):
                elig = [g for g in d1_gates if (not ex1 or g[1] == mm[m1]) and (g[1] & ~mm[m1]) == 0 and ((len({u for mon in g[0] for u in mon} | {m1[0]}) <= 4) if allow_new else (m1[0] in {u for mon in g[0] for u in mon}))]
                if elig:
                    bg = max(elig, key=lambda g: g[1].bit_count())
                    bg[0].add(m1)
                    drop((m1,), bg[1])
                    hit = True
                    break
            if not hit:
                break

    def score_d3(active: Sequence[bool]):
        per_out, pure_d1, d1_w, next_w = [set(out_rem[o]) for o in range(n_out)], {}, {}, nv + 1
        for idx, (gm, gmsk) in enumerate(d1_gates):
            if active[idx]:
                d1_w[idx], next_w = next_w, next_w + 1
                if len(gm) == 1:
                    pure_d1[next(iter(gm))] = d1_w[idx]
                for o in [o for o in range(n_out) if (gmsk >> o) & 1]:
                    per_out[o].add((d1_w[idx],))
        for idx, (gm, gmsk) in enumerate(d1_gates):
            if not active[idx]:
                for m in gm:
                    subs = [tuple(sorted((pure_d1[sub],) + tuple(v for v in m if v not in sub))) for r in (3, 2) if len(m) > r for sub in combinations(m, r) if sub in pure_d1]
                    for o in [o for o in range(n_out) if (gmsk >> o) & 1]:
                        per_out[o].symmetric_difference_update((subs[0] if subs else tuple(m),))
        coll_u, cur_cnt = [[] for _ in range(n_out)], [_min_d2(per_out[o], 4) for o in range(n_out)]
        if any(c >= 99 for c in cur_cnt):
            return None
        sh_d2, stones = [], 0
        while True:
            i_outs = {it: sum(1 << o for o in range(n_out) if len(coll_u[o]) < 4 and it in per_out[o]) for it in set().union(*per_out)}
            sh_it = sorted([it for it, msk in i_outs.items() if msk & (msk - 1)], key=lambda it: (-len(it), it))
            masks = {i_outs[sh_it[i]] & i_outs[sh_it[j]] for i in range(len(sh_it)) for j in range(i, len(sh_it)) if (i_outs[sh_it[i]] & i_outs[sh_it[j]]) & ((i_outs[sh_it[i]] & i_outs[sh_it[j]]) - 1)}
            cands = {tuple(sorted(c)) for msk in masks for r in (4, 3, 2) for c in combinations([it for it in sh_it if (i_outs[it] & msk) == msk][:9], r) if len({w for it in c for w in it}) <= 4}
            best_c, best_sc = None, (-1, 0, 0, 0)
            for S in cands:
                S_set, saved, acts, slack = set(S), 0, [], 0
                for o in range(n_out):
                    nb, diff = 3 - len(coll_u[o]), S_set - per_out[o]
                    if nb >= 0 and (not diff or (len(S) >= 3 and len(diff) == 1 and len(next(iter(diff))) == 1)):
                        nr = (per_out[o] - S_set) | diff
                        nd = _min_d2(nr, nb)
                        if (nd <= cur_cnt[o] if not diff else nd < cur_cnt[o]):
                            saved, slack = saved + cur_cnt[o] - nd, slack + 4 * nb - sum(len(it) for it in nr)
                            acts.append((o, diff, nd))
                ns, ps = saved - 1, sum(len(it) for it in S)
                if len(acts) >= 2 and (ns >= 1 or (ns == 0 and ps >= smp and stones < 2)) and (ns, len(acts), len(acts) * (ps - 1), slack) > best_sc:
                    best_sc, best_c = (ns, len(acts), len(acts) * (ps - 1), slack), (S, acts, ns)
            if best_c is None:
                break
            S, acts, ns = best_c
            stones, w_sh, next_w = stones + int(ns == 0), next_w, next_w + 1
            sh_d2.append((S, w_sh))
            for o, diff, nd in acts:
                per_out[o], cur_cnt[o] = (per_out[o] - set(S)) | diff, nd
                coll_u[o].append(w_sh)
        cur_plan, pool_d2, pmap = [_pack_d2(per_out[o], 4 - len(coll_u[o]))[1:] for o in range(n_out)], list(sh_d2), {}
        for gt in (tuple(sorted(g)) for o in range(n_out) for g in cur_plan[o][0]):
            if gt not in pmap:
                pmap[gt], next_w = next_w, next_w + 1
                pool_d2.append((gt, pmap[gt]))
        for o in range(n_out):
            while len(coll_u[o]) < 4 and cur_plan[o][0]:
                old_d, own, hit = len(cur_plan[o][0]), {tuple(sorted(g)) for g in cur_plan[o][0]}, False
                for S, wu in pool_d2:
                    diff = set(S) - per_out[o]
                    if wu not in coll_u[o] and S not in own and (not diff or (len(diff) == 1 and len(next(iter(diff))) == 1)):
                        ok, grps, di = _pack_d2((per_out[o] - set(S)) | diff, 3 - len(coll_u[o]))
                        if ok and len(grps) < old_d:
                            per_out[o], cur_plan[o], hit = (per_out[o] - set(S)) | diff, (grps, di), True
                            coll_u[o].append(wu)
                            break
                if not hit:
                    break
        w2s = {w: S for S, w in pool_d2}
        live_d2 = {tuple(sorted(g)) for o in range(n_out) for g in cur_plan[o][0]} | {w2s[w] for o in range(n_out) for w in coll_u[o]}
        d3 = sum(1 for o in range(n_out) if len(coll_u[o]) + len(cur_plan[o][0]) + len(cur_plan[o][1]) > 1 or (len(cur_plan[o][1]) == 1 and len(cur_plan[o][1][0]) > 1))
        return sum(active) + len(live_d2) + d3, d1_w, pool_d2, coll_u, cur_plan

    act = [True] * len(d1_gates)
    best = score_d3(act)
    if best is None:
        return None
    order, imp = sorted(range(len(d1_gates)), key=lambda i: (d1_gates[i][1].bit_count(), max(len(m) for m in d1_gates[i][0]), len(d1_gates[i][0]))), True
    while imp:
        imp = False
        for i in [i for i in order if act[i] and d1_gates[i][1].bit_count() < 5]:
            act[i] = False
            res = score_d3(act)
            if res is not None and res[0] < best[0]:
                best, imp = res, True
            else:
                act[i] = True
    rem_c = [i for i in order if act[i] and d1_gates[i][1].bit_count() <= 2][:6]
    for a_i, idx1 in enumerate(rem_c):
        for idx2 in (rem_c[a_i + 1 :] if act[idx1] else ()):
            if act[idx2]:
                act[idx1] = act[idx2] = False
                res = score_d3(act)
                if res is not None and res[0] < best[0]:
                    best = res
                    break
                act[idx1] = act[idx2] = True
    gates, memo, s2r = [], {}, {v: v for v in range(nv + 1)}
    for idx in [i for i in range(len(d1_gates)) if act[i]]:
        s2r[best[1][idx]] = _emit(gates, memo, nv, [tuple(m) for m in d1_gates[idx][0]])
    for S, sw in [p for p in best[2] if any(p[1] in best[3][o] for o in range(n_out))]:
        s2r[sw] = _emit(gates, memo, nv, [tuple(s2r[w] for w in it) for it in S])
    return gates, [_emit(gates, memo, nv, [(s2r[w],) for w in best[3][o]] + [tuple(s2r[w] for w in it) for it in best[4][o][1]] + [(_emit(gates, memo, nv, [tuple(s2r[w] for w in it) for it in g]),) for g in best[4][o][0]]) for o in range(n_out)]


def synthesize_lut4_netlist(num_vars: int, output_anf: List[List[Tuple[int, ...]]]) -> Tuple[List[Gate], List[int]]:
    if any(len(m) > 4 for terms in output_anf for m in terms) or not output_anf:
        return _fallback(num_vars, output_anf)
    valid = [r for r in (_run_mode(num_vars, output_anf, mab, ex1, smp) for mab, ex1, smp in ((2, False, 3), (1, True, 3))) if r is not None]
    return min(valid, key=lambda r: len(r[0])) if valid else _fallback(num_vars, output_anf)
