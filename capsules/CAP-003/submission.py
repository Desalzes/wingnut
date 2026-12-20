# CAP-003: runtime algebraic cofactor & mixed-depth multi-output LUT4 synthesis.
#
# Synthesizes general multi-output Algebraic Normal Form (ANF) Boolean systems into
# bounded-depth 4-input LUT4 DAGs at run time with zero instance-specific tables:
# 1. Algebraic 5-variable cofactor factoring (x_v * (c_1 ^ c_2)) and shared degree-3
#    kernel extraction (w_K * x_r), lowering 5-variable monomial pairs and shared
#    degree-4 quads into a single Depth-1 LUT4 plus a 2-pin Depth-2 product.
# 2. Multi-output Depth-1 cut packing with spare-pin linear variable piggybacking.
# 3. Depth-2 cross-output XOR sharing with GF(2) 3-of-4 differential cancellation
#    ((a ^ b ^ c ^ d) ^ d = a ^ b ^ c) and exact O(1) mixed-weight pin budgeting.
# 4. Bit-parallel truth-table LUT contraction across fanout-1 and fanout-2 cones.

from __future__ import annotations
from functools import reduce
from itertools import combinations
from typing import Dict, Iterable, List, Sequence, Set, Tuple

Gate, Mon, _CM = Tuple[int, int, int, int, int], Tuple[int, ...], (0xAAAA, 0xCCCC, 0xF0F0, 0xFF00)


class _RNG:
    def __init__(self, seed: int) -> None:
        self.s = seed

    def rand(self) -> float:
        self.s = (1664525 * self.s + 1013904223) & 0xFFFFFFFF
        return self.s / 4294967296.0


def _norm_row(terms: Iterable[Sequence[int]]) -> List[Mon]:
    return sorted(reduce(lambda s, m: s ^ {tuple(sorted(set(m)))}, terms, set()))


def _eval16(t0: int, t1: int, t2: int, t3: int, m: int) -> int:
    n0, n1, n2, n3 = 0xFFFF ^ t0, 0xFFFF ^ t1, 0xFFFF ^ t2, 0xFFFF ^ t3
    b, c = (n0 & n1, t0 & n1, n0 & t1, t0 & t1), (n2 & n3, t2 & n3, n2 & t3, t2 & t3)
    return reduce(lambda a, r: a | (b[r & 3] & c[r >> 2]), [r for r in range(16) if (m >> r) & 1], 0)


def _emit_poly(gates: List[Gate], memo: Dict[Tuple[Mon, ...], int], nv: int, prods: Iterable[Sequence[int]]) -> int:
    norm = tuple(_norm_row(prods))
    if not norm or (len(norm) == 1 and len(norm[0]) == 1):
        return norm[0][0] if norm else nv
    if norm not in memo:
        pins = sorted({w for pr in norm for w in pr})
        idx, pad = {w: i for i, w in enumerate(pins)}, pins + [nv] * (4 - len(pins))
        mask = reduce(lambda a, w: a ^ sum(1 << r for r in range(16) if (r & w) == w), (sum(1 << idx[u] for u in pr) for pr in norm), 0)
        gates.append((pad[0], pad[1], pad[2], pad[3], mask))
        memo[norm] = nv + len(gates)
    return memo[norm]


def _fallback(nv: int, clean_rows: Sequence[Sequence[Mon]]) -> Tuple[List[Gate], List[int]]:
    gates, memo, wires, outs = [], {}, {}, []
    for mon in sorted({m for r in clean_rows for m in r if len(m) > 1}):
        cur = list(mon)
        while len(cur) > 4:
            cur = [_emit_poly(gates, memo, nv, [cur[:4]])] + cur[4:]
        wires[mon] = _emit_poly(gates, memo, nv, [cur])
    for r in clean_rows:
        lay = [wires[m] if len(m) > 1 else m[0] for m in r if m]
        while len(lay) > 1:
            lay = [_emit_poly(gates, memo, nv, [(w,) for w in lay[i : i + 4]]) for i in range(0, len(lay), 4)]
        if () in r:
            gates.append((lay[0] if lay else nv, nv, nv, nv, 0x5555 if lay else 0xFFFF))
        outs.append((nv + len(gates)) if () in r else (lay[0] if lay else nv))
    return gates, outs


def _min_d2(n1: int, n2: int, slots: int) -> int:
    if slots < 0 or (n1 == 0 and n2 == 0):
        return 99 if slots < 0 else 0
    return next((d for d in range(max(0, (n1 + 2 * n2 - slots + 2) // 3), slots + 1) if n2 <= 2 * d + (slots - d) // 2), 99)


def _compact(nv: int, net: Tuple[List[Gate], List[int]]) -> Tuple[int, Tuple[List[Gate], List[int]]]:
    gates, outputs = net
    nodes, out_set = {nv + i + 1: (g[:4], g[4]) for i, g in enumerate(gates)}, set(outputs)
    while True:
        consumers: Dict[int, List[int]] = {w: [] for w in nodes}
        for w, (pins, _) in nodes.items():
            for x in [u for u in set(pins) if u in consumers]:
                consumers[x].append(w)
        changed = False
        for fo in (0, 1, 2):
            for x in [u for u in sorted(nodes) if u not in out_set and len(consumers[u]) == fo]:
                if fo == 0:
                    del nodes[x]
                    changed = True
                    break
                xp, xm = nodes[x]
                xr, ok, upd = set(xp) - {nv}, True, []
                for w in consumers[x]:
                    wp, wm = nodes[w]
                    cut = sorted((set(wp) - {x, nv}) | xr)
                    if len(cut) > 4:
                        ok = False
                        break
                    pos, pad = {v: _CM[i] for i, v in enumerate(cut)}, cut + [nv] * (4 - len(cut))
                    yt = _eval16(pos.get(xp[0], 0), pos.get(xp[1], 0), pos.get(xp[2], 0), pos.get(xp[3], 0), xm)
                    wt = [yt if v == x else pos.get(v, 0) for v in wp]
                    upd.append((w, ((pad[0], pad[1], pad[2], pad[3]), _eval16(wt[0], wt[1], wt[2], wt[3], wm))))
                if ok:
                    nodes.update(upd)
                    del nodes[x]
                    changed = True
                    break
            if changed:
                break
        if not changed:
            break
    remap, res, depth = {i: i for i in range(nv + 1)}, [], [0] * (nv + 1)
    for w, (p, mask) in sorted(nodes.items()):
        q = (remap[p[0]], remap[p[1]], remap[p[2]], remap[p[3]])
        remap[w] = nv + len(res) + 1
        res.append((q[0], q[1], q[2], q[3], mask))
        depth.append(1 + max(depth[q[0]], depth[q[1]], depth[q[2]], depth[q[3]]))
    return len(res) * (10 + max((depth[remap[x]] for x in outputs), default=0)), (res, [remap[x] for x in outputs])


def synthesize_lut4_netlist(num_vars: int, output_anf: List[List[Tuple[int, ...]]]) -> Tuple[List[Gate], List[int]]:
    if not output_anf:
        return [], []
    clean_rows = [_norm_row(row) for row in output_anf]
    if any(len(m) == 0 or len(m) > 4 for r in clean_rows for m in r):
        return _fallback(num_vars, clean_rows)
    n_out, terms = len(clean_rows), [tuple((m,) for m in r) for r in clean_rows]
    mon = sorted({x for r in terms for x in r})
    if len(mon) <= 4:
        return _fallback(num_vars, clean_rows)
    support = {x: set(x[0]) for x in mon}
    packs = [(p, frozenset(p), len(p) - 1) for p in sorted({p for r in terms for k in range(2, 5) for p in combinations(r, k) if len(set().union(*(support[x] for x in p))) <= 4})]
    non1, m_outs = [x for x in mon if len(x[0]) > 1], {x: {i for i, r in enumerate(terms) if x in r} for x in mon}
    cof_packs = [(v, x1, x2, tuple(sorted((tuple(u for u in x1[0] if u != v), tuple(u for u in x2[0] if u != v))))) for v in range(num_vars) for a, x1 in enumerate([x for x in non1 if v in x[0]]) for x2 in [x for x in non1 if v in x[0]][a + 1 :] if len(support[x1] | support[x2]) == 5 and (m_outs[x1] & m_outs[x2])]
    quads, triples, kern_map = [x for x in non1 if len(x[0]) == 4], {x[0] for x in non1 if len(x[0]) == 3}, {}
    for a, q1 in enumerate(quads):
        for sub in [s for s in combinations(q1[0], 3) if s in triples]:
            kern_map.setdefault(sub, set()).add(q1)
        for q2 in [q for q in quads[a + 1 :] if len(support[q1] & support[q]) == 3]:
            kern_map.setdefault(tuple(sorted(support[q1] & support[q2])), set()).update((q1, q2))
    kern_list = sorted((K, sorted(qs)) for K, qs in kern_map.items())

    def plan_d1(rng: _RNG, strength: float, weight: float, mode: int):
        rows, used = [set(r) for r in terms], [set() for _ in terms]
        for K, qs in (kern_list if mode in (1, 3) else ()):
            act_q = [q for q in qs if any(q in r for r in rows)] if rng.rand() < 0.55 else []
            for q in (act_q if (K in triples and act_q) or len(act_q) >= 2 else ()):
                for i in [i for i in range(n_out) if q in rows[i]]:
                    rows[i].remove(q)
                    used[i].add(("M", (K,), next(u for u in q[0] if u not in K)))
        while True:
            freq: Dict[Tuple[Mon, ...], int] = {}
            for x in (x for r in rows for x in r):
                freq[x] = freq.get(x, 0) + 1
            best, score = None, -1e9
            for p, ps, pm1 in packs:
                outs = [i for i, r in enumerate(rows) if ps <= r]
                if outs:
                    val = sum(1 for x in p if len(x[0]) > 1 and freq[x] == len(outs)) - 1 + len(outs) * pm1 * weight + rng.rand() * strength
                    if val > score:
                        score, best = val, ("P", p, outs)
            for v, x1, x2, cblk in (cof_packs if mode in (2, 3) else ()):
                outs = [i for i, r in enumerate(rows) if x1 in r and x2 in r]
                if outs:
                    lo, f1, f2 = len(outs), freq.get(x1, 0), freq.get(x2, 0)
                    val = (f1 == lo) + (f2 == lo) - 1 + (0.45 if (f1 - lo == 1 and len(x1[0]) == 2) or (f2 - lo == 1 and len(x2[0]) == 2) else 0.0) + lo * 0.08 * weight + rng.rand() * strength
                    if val > score:
                        score, best = val, ("C", (v, x1, x2, cblk), outs)
            if best is None or score < 0.15:
                break
            for i in best[2]:
                rows[i].difference_update(best[1] if best[0] == "P" else best[1][1:3])
                used[i].add(("B", tuple(sorted(m for x in best[1] for m in x))) if best[0] == "P" else ("M", best[1][3], best[1][0]))
        out_rows, do_lp = [used[i] | {("B", x) for x in rows[i]} for i in range(n_out)], rng.rand() < 0.5
        while do_lp:
            b_msk: Dict[Tuple, int] = {}
            for i, r in enumerate(out_rows):
                for it in r:
                    b_msk[it] = b_msk.get(it, 0) | (1 << i)
            hit = False
            for lit in sorted([it for it in b_msk if it[0] == "B" and len(it[1]) == 1 and len(it[1][0]) == 1], key=lambda z: -b_msk[z].bit_count()):
                v, lmsk = lit[1][0][0], b_msk[lit]
                cands = [((v in {u for m in git[1] for u in m}, gmsk.bit_count(), rng.rand()), git, gmsk) for git, gmsk in b_msk.items() if git[0] == "B" and git != lit and not (len(git[1]) == 1 and len(git[1][0]) == 1) and (gmsk & ~lmsk) == 0 and len({u for m in git[1] for u in m} | {v}) <= 4]
                if cands:
                    _, git, gmsk = max(cands)
                    for i in [i for i in range(n_out) if (gmsk >> i) & 1]:
                        out_rows[i].difference_update((git, lit))
                        out_rows[i].add(("B", tuple(sorted(set(git[1]) ^ {(v,)}))))
                    hit = True
                    break
            if not hit:
                break
        return out_rows

    def groups_d2(rows, rng: _RNG, strength: float, weight: float, use_diff: bool):
        left, assigned = [set(r) for r in rows], [[] for _ in rows]
        while True:
            cands = set()
            for a, b in combinations(range(n_out), 2):
                ov = sorted(left[a] & left[b])
                cands.update(g for k in range(2, min(4, len(ov)) + 1) for g in combinations(ov, k) if sum(1 if x[0] == "B" else 2 for x in g) <= 4)
                if use_diff and len(ov) >= 3:
                    ex_ab = ([x for x in sorted(left[a] - left[b]) if x[0] == "B"][:4], [x for x in sorted(left[b] - left[a]) if x[0] == "B"][:4])
                    cands.update(tuple(sorted(base + (ex,))) for base in combinations([x for x in ov if x[0] == "B"], 3) for exs in ex_ab for ex in exs)
            if not cands:
                break
            cur_n2 = [sum(1 for x in left[i] if x[0] == "M") for i in range(n_out)]
            cur_n1, cur_sl = [len(left[i]) - cur_n2[i] for i in range(n_out)], [4 - len(assigned[i]) for i in range(n_out)]
            cur_bef, act_i, best, val = [_min_d2(cur_n1[i], cur_n2[i], cur_sl[i]) for i in range(n_out)], [i for i in range(n_out) if cur_sl[i] > 0], None, -1e9
            for g in sorted(cands):
                gs, g2 = set(g), sum(1 for x in g if x[0] == "M")
                g1, gp, elig, saving = len(g) - g2, len(g) + g2, [], 0
                for i in act_i:
                    df = gs - left[i]
                    aft = _min_d2(cur_n1[i] - g1, cur_n2[i] - g2, cur_sl[i] - 1) if not df else (_min_d2(cur_n1[i] - 2, cur_n2[i], cur_sl[i] - 1) if use_diff and gp == 4 and len(g) == 4 and len(df) == 1 and next(iter(df))[0] == "B" else 99)
                    if aft < 99 and (aft <= cur_bef[i] if not df else aft < cur_bef[i]):
                        saving += cur_bef[i] - aft
                        elig.append((i, df))
                if len(elig) >= 2:
                    sc = saving - 1 + weight * (len(elig) - 1) + 0.07 * gp + strength * rng.rand()
                    if sc > val:
                        val, best = sc, (g, elig)
            if best is None or val < 0.35:
                break
            for i, diff in best[1]:
                left[i] = (left[i] - set(best[0])) | diff
                assigned[i].append(best[0])
        freq: Dict[Tuple, int] = {}
        for x in [x for r in left for x in r] + [x for g in {g for row in assigned for g in row} for x in g]:
            freq[x] = freq.get(x, 0) + 1
        directs: List[Tuple] = [() for _ in range(n_out)]
        for i, r in enumerate(left):
            rest, slots = sorted(r, key=lambda x: (0 if x[0] == "M" else 1, x)), 4 - len(assigned[i])
            needed = _min_d2(sum(1 for x in rest if x[0] == "B"), sum(1 for x in rest if x[0] == "M"), slots)
            if needed >= 99:
                return None
            for j in range(needed):
                tn2, cands_p = sum(1 for x in rest if x[0] == "M"), []
                for g in (g for k in range(1, min(4, len(rest)) + 1) for g in combinations(rest, k)):
                    g2 = sum(1 for x in g if x[0] == "M")
                    gp = len(g) + g2
                    if 2 <= gp <= 4 and _min_d2(len(rest) - tn2 - (len(g) - g2), tn2 - g2, slots - 1) <= needed - j - 1:
                        cands_p.append(((any(x[0] == "B" and freq.get(x, 0) == 1 and len({v for m in x[1] for v in m}) <= 5 - gp for x in g), -gp, rng.rand()), g))
                if not cands_p:
                    return None
                g = max(cands_p)[1]
                assigned[i].append(g)
                slots, rest = slots - 1, [x for x in rest if x not in set(g)]
            directs[i] = tuple(rest)
        return assigned, directs

    def build(pd2) -> Tuple[List[Gate], List[int]]:
        gates, memo, bw, mids = [], {}, {}, {}
        ip = lambda x: (bw.setdefault(x[1], _emit_poly(gates, memo, num_vars, x[1])),) if x[0] == "B" else (bw.setdefault(x[1], _emit_poly(gates, memo, num_vars, x[1])), x[2])
        return gates, [_emit_poly(gates, memo, num_vars, [(mids.setdefault(g, _emit_poly(gates, memo, num_vars, [ip(x) for x in g])),) for g in pd2[0][i]] + [ip(x) for x in pd2[1][i]]) for i in range(n_out)]

    best, cost, sl, seen = None, 10**9, [], set()
    for t in range(220):
        rng = _RNG(t + 1)
        rows = plan_d1(rng, (t % 7) * 0.35, 0.12 + (t % 11) * 0.055, t % 4)
        pd2 = groups_d2(rows, rng, (t % 8) * 0.26, (t % 9) * 0.2, t % 3 == 1)
        if pd2 is not None:
            c, net = _compact(num_vars, build(pd2))
            sl.append((c, t, rows))
            if c < cost:
                cost, best = c, net
    for _, t, rows in sorted(sl, key=lambda z: z[0]):
        sig = tuple(tuple(sorted(r)) for r in rows)
        if sig not in seen:
            seen.add(sig)
            for j in range(20):
                rng = _RNG(1000 + t * 20 + j)
                pd2 = groups_d2(rows, rng, (j % 6) * 0.6, (j % 5) * 0.22, j % 3 == 1)
                if pd2 is not None:
                    c, net = _compact(num_vars, build(pd2))
                    if c < cost:
                        cost, best = c, net
            if len(seen) > 12:
                break
    return best if best is not None else _fallback(num_vars, clean_rows)
