# CAP-003: anneal an exact XOR cover of all outputs with shared LUT4s at depth 3.
#
# Every output polynomial is an XOR of items, and an item is a product of variables
# with an optional Depth-1 LUT. Items sit in shared Depth-2 LUTs, private Depth-2
# LUTs or the output LUT itself. Each move rewrites items without changing any
# output, so the circuit stays correct and only its size is searched. All choices
# come from a fixed seed, and no instance data is stored.

from __future__ import annotations
from functools import reduce
from math import inf, log
from typing import Dict, FrozenSet, Iterable, List, Sequence, Tuple

Gate, Mon = Tuple[int, int, int, int, int], Tuple[int, ...]
# Cost shaping: credit for a nearly saved private LUT, and mild charges for LUTs
# that hold many monomials or serve many outputs.
SLOPE, SPREAD, SHARE = 0.6, 0.1, 0.1
T_START, T_END = 0.2, 0.15
P_MOVE, P_FORM, P_DROP, P_KEEP, P_JOIN = (int(p * 4096) for p in (0.55, 0.75, 0.7, 0.3, 0.8))
# Per output mask: one unit in each output's 4-bit field, and the sharing term.
SPLIT = [sum(1 << 4 * j for j in range(8) if u >> j & 1) for u in range(256)]
SHARED = [SHARE * (u.bit_count() - 2) for u in range(256)]
# (surviving starts, steps for each).
ROUNDS = ((12, 11000), (6, 22000), (3, 44000), (1, 132000))


def _norm_row(terms: Iterable[Sequence[int]]) -> List[Mon]:
    return sorted(reduce(lambda s, m: s ^ {tuple(sorted(set(m)))}, terms, set()))


def _emit_poly(gates: List[Gate], memo: Dict[Tuple[Mon, ...], int], nv: int, prods: Iterable[Sequence[int]]) -> int:
    norm = tuple(_norm_row(prods))
    if not norm or (len(norm) == 1 and len(norm[0]) == 1): return norm[0][0] if norm else nv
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
        if () in r: gates.append((lay[0] if lay else nv, nv, nv, nv, 0x5555 if lay else 0xFFFF))
        outs.append((nv + len(gates)) if () in r else (lay[0] if lay else nv))
    return gates, outs


class _Cover:
    # State of an exact XOR cover of every output by shared Depth-1 and Depth-2 LUTs.
    #
    # An item (c, v) stands for XOR(c) AND the variables in mask v. XOR(c) is one
    # LUT4 over at most four variables, and an empty c means a plain product of
    # variables, which costs no LUT. An item reads one wire per variable in v and
    # one for XOR(c). A LUT4 holds any items that read at most four distinct wires.

    def __init__(self, nv: int, rows: Sequence[Sequence[int]]) -> None:
        self.nv, self.n_out = nv, len(rows)
        self.ids: Dict[Tuple[FrozenSet[int], int], int] = {(frozenset(), 0): 0}
        self.body, self.var, self.mons, self.wires = [frozenset()], [0], [()], [0]
        self.fn, self.fn_cost, self.order = [0], [0.0], [0]
        self.fn_ids, self.toggles, self.forms, self.needs = {}, {}, {}, {}
        self.start = [frozenset(self.item(frozenset((m,)), 0) for m in r) for r in rows]

    def item(self, c: FrozenSet[int], v: int) -> int:
        # Intern an item. 0 is the empty XOR and -1 does not fit.
        if len(c) == 1:
            m = next(iter(c))
            if m & (m - 1) == 0: c, v = frozenset(), v | m
        got = self.ids.get((c, v))
        if got is None:
            sup = reduce(lambda a, m: a | m, c, 0)
            if sup & v or sup.bit_count() > 4 or (0 in c and not v) or v.bit_count() > (2 if c else 3): got = -1
            else:
                got = len(self.fn)
                if c and c not in self.fn_ids:
                    self.fn_ids[c] = len(self.fn_cost)
                    self.fn_cost.append(1.0 + SPREAD * (len(c) - 1))
                f = self.fn_ids[c] if c else 0
                wires = v | (1 << self.nv + f if f else 0)
                row = (c, v, tuple(sorted(m | v for m in c)) if c else (v,), wires, f, got - (wires.bit_count() << 24))
                for column, x in zip((self.body, self.var, self.mons, self.wires, self.fn, self.order), row): column.append(x)
            self.ids[(c, v)] = got
        return got

    def toggle(self, a: int, m: int) -> int:
        # Item a XOR monomial m.
        got = self.toggles.get((a, m))
        if got is None:
            c, v = self.body[a], self.var[a]
            d = c ^ {m & ~v}
            if not c: got = 0 if m == v else self.item(frozenset((v, m)), 0)
            else: got = -1 if m & v != v else self.item(d, v) if d else 0
            self.toggles[(a, m)] = got
        return got

    def other_forms(self, a: int) -> List[int]:
        # The same function with other variables factored out.
        if a not in self.forms:
            ms = self.mons[a]
            common = v = reduce(lambda x, m: x & m, ms)
            got = {self.item(frozenset(ms), 0)}
            while v:
                got.add(self.item(frozenset(m & ~v for m in ms), v))
                v = (v - 1) & common
            self.forms[a] = sorted(x for x in got if x > 0 and x != a)
        return self.forms[a]

    def pack(self, items: Iterable[int], free: int):
        # Fit items into the output LUT's free pins using the fewest private LUTs.
        wires, order = self.wires, sorted(items, key=lambda a: self.order[a])
        every = reduce(lambda x, a: x | wires[a], order, 0)
        # A private LUT takes one pin and holds four wires.
        for d in range(max(0, (every.bit_count() - free + 2) // 3), free + 1):
            bins, room, held = [0] * (d + 1), [4] * d + [free - d], []
            for a in order:
                w, fit, best = wires[a], -1, 99
                for k, b in enumerate(bins):
                    total = (b | w).bit_count()
                    if total <= room[k]:
                        rank = 8 * total - 9 * b.bit_count()
                        if rank < best: best, fit = rank, k
                if fit < 0: break
                bins[fit] |= w
                held.append((fit, a))
            else: return d, [[a for k, a in held if k == b] for b in range(d + 1)]
        return 9, None

    def need(self, items: FrozenSet[int], used: int) -> Tuple[int, float]:
        # Private LUTs for one output, and the same with a slope toward the next one saved.
        got = (99, 12.0)
        if used <= 4:
            d, pins = self.pack(items, 4 - used)[0], sum([self.wires[a].bit_count() for a in items])
            got = (d if d < 9 else 99, d + SLOPE * (max(0.0, (pins - 4 + used) / 3) - d))
        self.needs[(items, used)] = got
        return got

    def blocks(self, left, groups) -> Tuple[int, float]:
        # (Depth-1 LUTs in use, their smoothed cost).
        used = {self.fn[a] for a in frozenset().union(*left, *groups)}
        return len(used) - (0 in used), sum([self.fn_cost[f] for f in used])

    def price(self, left, groups, blocks: Tuple[int, float], limit: float = inf):
        # (LUTs below the output layer, smoothed cost), or None once the cost passes limit.
        hard, soft, taken, needs = len(groups) + blocks[0], len(groups) + blocks[1], 0, self.needs
        for u in groups.values():
            taken, soft = taken + SPLIT[u], soft + SHARED[u]
        for l in left:
            if soft > limit: return None
            d, s = needs.get((l, taken & 15)) or self.need(l, taken & 15)
            hard, soft, taken = hard + d, soft + s, taken >> 4
        return (hard, soft) if soft <= limit else None

    def anneal(self, state, steps: int, rng: int):
        # Metropolis walk. Every move keeps each output's polynomial exact.
        left, groups = state
        n_out, wires, mons, toggles = self.n_out, self.wires, self.mons, self.toggles
        blocks, best_state, pools, temp = self.blocks(left, groups), state, [None] * n_out, T_START
        best, cur = self.price(left, groups, blocks)
        for step in range(steps):
            if not step & 1023: temp = T_START * (T_END / T_START) ** (step / steps)
            # One draw supplies the move kind, the output and two item picks.
            rng = (rng * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
            kind, i = rng >> 52, (rng >> 41 & 2047) * n_out >> 11
            if kind < P_FORM:
                pool = pools[i]
                if pool is None: pool = pools[i] = sorted(left[i]) + [a for g, u in groups.items() if u >> i & 1 for a in sorted(g)]
                a = pool[(rng >> 29 & 4095) * len(pool) >> 12]
                if kind < P_MOVE:
                    # Move monomial m between two items of one output.
                    b = pool[(rng >> 17 & 4095) * len(pool) >> 12]
                    if a == b: continue
                    m = mons[a][(rng >> 9 & 255) * len(mons[a]) >> 8]
                    nb = toggles.get((b, m))
                    if nb is None: nb = self.toggle(b, m)
                    if nb <= 0: continue
                    na = self.toggle(a, m)
                    if na < 0: continue
                else:
                    forms = self.other_forms(a)
                    if not forms: continue
                    b, nb, m, na = -1, -1, 0, forms[(rng >> 17 & 4095) * len(forms) >> 12]
                new = self._replace(left, groups, a, na, b, nb, m)
                if new is None: continue
                (new_left, new_groups), new_blocks = new, self.blocks(*new)
            else:
                new_left, new_groups, new_blocks = left, groups, blocks
                q = rng >> 29 & 4095
                if groups and q < P_DROP:
                    g = list(groups)[(rng >> 17 & 4095) * len(groups) >> 12]
                    new_groups = dict(groups)
                    u = new_groups.pop(g)
                    new_left = [l | g if u >> j & 1 else l for j, l in enumerate(left)]
                if q > P_KEEP or not groups:
                    rng = (rng * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
                    k = (rng >> 32) * n_out >> 32
                    both = sorted(new_left[i] & new_left[k]) if k != i else ()
                    if not both: continue
                    pick, w = [], 0
                    while both:
                        rng = (rng * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
                        a = both.pop((rng >> 32) * len(both) >> 32)
                        if (w | wires[a]).bit_count() <= 4: pick, w = pick + [a], w | wires[a]
                    if w & (w - 1) == 0: continue
                    g, u, new_left = frozenset(pick), 0, list(new_left)
                    for j, l in enumerate(new_left):
                        if g <= l:
                            rng = (rng * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
                            if j == i or j == k or rng >> 52 < P_JOIN: new_left[j], u = l - g, u | 1 << j
                    if new_groups is groups: new_groups = dict(groups)
                    new_groups[g] = new_groups.get(g, 0) | u
            rng = (rng * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
            priced = self.price(new_left, new_groups, new_blocks, cur - temp * log(((rng >> 32) + 1) / 4294967296.0))
            if priced is None: continue
            hard, soft = priced
            cur, left, groups, blocks, pools = soft, new_left, new_groups, new_blocks, [None] * n_out
            if hard < best: best, best_state = hard, (left, groups)
        return best, best_state

    def _replace(self, left, groups, a, na, b, nb, m):
        # Swap a -> na and b -> nb everywhere, then repair outputs that used only one.
        wires, pair, with_a, with_b = self.wires, frozenset((a, b)), 0, 0
        fresh, new_left, new_groups, loose, every = {na, nb}, list(left), {}, [], range(self.n_out)

        def swap(old):
            h = set(old)
            h -= pair
            if not fresh.isdisjoint(h): return None
            if na and a in old: h.add(na)
            if b in old: h.add(nb)
            return h

        for g, u in groups.items():
            if a in g or b in g:
                h, w = swap(g), 0
                if h is None: return None
                with_a, with_b = with_a | (u if a in g else 0), with_b | (u if b in g else 0)
                for x in h: w |= wires[x]
                if w.bit_count() > 4: return None
                if w & (w - 1) == 0:
                    loose.append((h, u))
                    continue
                g = frozenset(h)
            if g in new_groups: return None
            new_groups[g] = u
        for j, l in enumerate(left):
            if a in l or b in l:
                new_left[j] = swap(l)
                if new_left[j] is None: return None
                with_a, with_b = with_a | (1 << j if a in l else 0), with_b | (1 << j if b in l else 0)
        for h, u in loose:
            for j in [j for j in every if u >> j & 1]:
                if not h.isdisjoint(new_left[j]): return None
                new_left[j] = new_left[j] | h
        odd = with_a ^ with_b if m else 0
        s = self.item(frozenset((m,)), 0) if odd else 0
        for j in [j for j in every if odd >> j & 1]:
            # The leftover monomial must leave any shared LUT before it toggles.
            for g, u in [(g, u) for g, u in new_groups.items() if u >> j & 1 and s in g]:
                if not g.isdisjoint(new_left[j]): return None
                new_left[j] = new_left[j] | g
                if u == 1 << j: del new_groups[g]
                else: new_groups[g] = u ^ 1 << j
            new_left[j] = new_left[j] ^ {s}
        for j in [j for j in every if (with_a | with_b) >> j & 1]:
            l, mine = new_left[j], [g for g, u in new_groups.items() if u >> j & 1]
            if len(l.union(*mine)) != len(l) + sum(map(len, mine)) or len(l) > 40: return None
        return [l if type(l) is frozenset else frozenset(l) for l in new_left], new_groups

    def build(self, state) -> Tuple[List[Gate], List[int]]:
        gates, memo, outs, nv = [], {}, [], self.nv
        split = lambda mask: tuple(v for v in range(nv) if mask >> v & 1)

        def product(a):
            if not self.body[a]: return split(self.var[a])
            return (_emit_poly(gates, memo, nv, [split(m) for m in sorted(self.body[a])]),) + split(self.var[a])

        for j, l in enumerate(state[0]):
            shared = [sorted(g) for g, u in state[1].items() if u >> j & 1]
            private = self.pack(l, 4 - len(shared))[1]
            tops = [(_emit_poly(gates, memo, nv, [product(a) for a in g]),) for g in shared + private[:-1]]
            outs.append(_emit_poly(gates, memo, nv, tops + [product(a) for a in private[-1]]))
        return gates, outs


def synthesize_lut4_netlist(num_vars: int, output_anf: List[List[Tuple[int, ...]]]) -> Tuple[List[Gate], List[int]]:
    rows = [_norm_row(r) for r in output_anf]
    if not rows or len(rows) > 8 or any(not r or len(r) > 16 or not 0 < len(m) <= 4 for r in rows for m in r or [()]):
        return _fallback(num_vars, rows)
    cover = _Cover(num_vars, [[sum(1 << v for v in m) for m in r] for r in rows])
    found = [(999, k, (cover.start, {})) for k in range(ROUNDS[0][0])]
    for r, (keep, steps) in enumerate(ROUNDS):
        for n, (cost, k, state) in enumerate(found[:keep]):
            got, best = cover.anneal(state, steps, 7919 * (64 * r + k) + 12345)
            if got <= cost: found[n] = (got, k, best)
        found.sort(key=lambda f: f[:2])
    return cover.build(found[0][2])
