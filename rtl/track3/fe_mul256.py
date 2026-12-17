"""II=1, 92-DSP 256-bit secp256k1 modular multiplier (CAP-001 Karatsuba + P_C folding).

Directly elaborates the formally bounded 92-MUL18 DAG from
``capsules/CAP-001/submission.py`` with ``Mul18Pipelined`` DSP blocks, followed
by a 6-stage 512-bit chunked recombination pipeline and an 11-stage 0-DSP
pseudo-Mersenne (``P_C = 2^32 + 977``) reduction pipeline. Every combinational
adder is at most 45 bits wide.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Dict, List, Tuple

import amaranth as am

from rtl.track3.mul18_dsp import Mul18Pipelined

NUM_LIMBS = 16
CAP001_PATH = Path(__file__).resolve().parents[2] / "capsules" / "CAP-001" / "submission.py"


def _load_cap001_dag() -> Tuple[List[Tuple[str, int, int]], List[int]]:
    spec = importlib.util.spec_from_file_location("_wingnut_cap001_submission", CAP001_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load CAP-001 submission from {CAP001_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.build_mul16_circuit()


def _signed_width(lo: int, hi: int) -> int:
    if lo >= 0:
        return max(1, hi.bit_length()) + 1
    return max((-lo - 1).bit_length(), max(0, hi).bit_length()) + 1


def _compute_dag_metadata(
    nodes: List[Tuple[str, int, int]],
    outputs: List[int],
) -> Tuple[List[int], List[int], List[int], List[int], List[int], int]:
    """Compute exact integer interval bounds and K=2 post-DSP pipeline schedule."""
    lo = [0] * (2 * NUM_LIMBS)
    hi = [65535] * (2 * NUM_LIMBS)
    t_w = [1] * (2 * NUM_LIMBS)
    raw_d = [0] * (2 * NUM_LIMBS)
    stage_of = [0] * (2 * NUM_LIMBS)

    pre_muls = 0
    for op, u, v in nodes:
        if op in ("ADD_A", "ADD_B", "ADD_P"):
            l_val, h_val = lo[u] + lo[v], hi[u] + hi[v]
        elif op in ("SUB_A", "SUB_B", "SUB_P"):
            l_val, h_val = lo[u] - hi[v], hi[u] - lo[v]
        elif op == "MUL18":
            assert -131072 <= lo[u] <= hi[u] <= 131071, f"A operand out of 18-bit range: {[lo[u], hi[u]]}"
            assert -131072 <= lo[v] <= hi[v] <= 131071, f"B operand out of 18-bit range: {[lo[v], hi[v]]}"
            prods = (lo[u] * lo[v], lo[u] * hi[v], hi[u] * lo[v], hi[u] * hi[v])
            l_val, h_val = min(prods), max(prods)
            pre_muls += 1
        else:
            raise ValueError(f"Unsupported CAP-001 op: {op}")
        lo.append(l_val)
        hi.append(h_val)
        if op in ("ADD_A", "SUB_A", "ADD_B", "SUB_B"):
            raw_d.append(0)
            stage_of.append(0)
            t_w.append(max(t_w[u], t_w[v]) + 1)
        elif op == "MUL18":
            raw_d.append(0)
            stage_of.append(0)
            t_w.append(3 + Mul18Pipelined.LATENCY)
        else:
            d_node = max(raw_d[u], raw_d[v]) + 1
            s_node = (d_node + 1) // 2
            raw_d.append(d_node)
            stage_of.append(s_node)
            t_w.append(3 + Mul18Pipelined.LATENCY + s_node)

    assert pre_muls == 92, f"Expected 92 MUL18 ops in CAP-001, got {pre_muls}"
    t_dag_out = max(t_w[o] for o in outputs)
    return lo, hi, t_w, raw_d, stage_of, t_dag_out


class FeMul256Karatsuba92(am.Elaboratable):
    """Pipelined II=1 secp256k1 field multiplier using 92 MULT18X18D DSP slices."""

    _NODES, _OUTPUTS = _load_cap001_dag()
    _LO, _HI, _TW, _RAW_D, _STAGE_OF, _T_DAG_OUT = _compute_dag_metadata(_NODES, _OUTPUTS)
    LATENCY = _T_DAG_OUT + 17  # 6 recombination + 11 reduction stages = 28 cycles

    def __init__(self, use_ecp5_prim: bool = False) -> None:
        self.use_ecp5_prim = use_ecp5_prim
        self.in_valid = am.Signal()
        self.a_in = am.Signal(256)
        self.b_in = am.Signal(256)
        self.fault_inject = am.Signal()

        self.out_valid = am.Signal()
        self.p_out = am.Signal(256)

    def elaborate(self, platform) -> am.Module:
        m = am.Module()
        nodes = self._NODES
        outputs = self._OUTPUTS
        lo = self._LO
        hi = self._HI
        t_w = self._TW
        raw_d = self._RAW_D
        stage_of = self._STAGE_OF
        t_dag_out = self._T_DAG_OUT

        valid_pipe = [self.in_valid] + [am.Signal(name=f"vpipe_{k}") for k in range(1, self.LATENCY + 1)]
        fault_pipe = [self.fault_inject] + [am.Signal(name=f"fpipe_{k}") for k in range(1, self.LATENCY + 1)]
        for k in range(1, self.LATENCY + 1):
            m.d.sync += [
                valid_pipe[k].eq(valid_pipe[k - 1]),
                fault_pipe[k].eq(fault_pipe[k - 1]),
            ]
        m.d.comb += self.out_valid.eq(valid_pipe[self.LATENCY])

        wire_at: Dict[Tuple[int, int], am.Signal] = {}
        comb_sig: Dict[int, am.Signal] = {}

        def get_at(w_idx: int, target_t: int) -> am.Signal:
            key = (w_idx, target_t)
            if key in wire_at:
                return wire_at[key]
            base_t = t_w[w_idx]
            assert target_t >= base_t, f"Cannot pull wire {w_idx} back from {base_t} to {target_t}"
            if (w_idx, base_t) not in wire_at:
                assert w_idx in comb_sig, f"Missing base signal for wire {w_idx} at t={base_t}"
                c_sig = comb_sig[w_idx]
                reg = am.Signal(am.signed(c_sig.shape().width), name=f"r_w{w_idx}_t{base_t}")
                m.d.sync += reg.eq(c_sig)
                wire_at[(w_idx, base_t)] = reg
            prev = wire_at[(w_idx, base_t)]
            width = prev.shape().width
            for cyc in range(base_t + 1, target_t + 1):
                cur_key = (w_idx, cyc)
                if cur_key not in wire_at:
                    nxt = am.Signal(am.signed(width), name=f"d_w{w_idx}_t{cyc}")
                    m.d.sync += nxt.eq(prev)
                    wire_at[cur_key] = nxt
                prev = wire_at[cur_key]
            return wire_at[key]

        # Stage 1 (t=1): register 16-bit unsigned input limbs in signed(17)
        for i in range(NUM_LIMBS):
            wa = am.Signal(am.signed(17), name=f"a_limb_{i}")
            wb = am.Signal(am.signed(17), name=f"b_limb_{i}")
            m.d.sync += [
                wa.eq(self.a_in.word_select(i, 16)),
                wb.eq(self.b_in.word_select(i, 16)),
            ]
            wire_at[(i, 1)] = wa
            wire_at[(NUM_LIMBS + i, 1)] = wb

        # Schedule CAP-001 DAG nodes (pre-DSP 1 level/stage, post-DSP 2 ADD_P levels/stage)
        mul_idx = 0
        t_dsp_out = 3 + Mul18Pipelined.LATENCY
        for offset, (op, u, v) in enumerate(nodes):
            w_idx = 2 * NUM_LIMBS + offset
            width = _signed_width(lo[w_idx], hi[w_idx])
            if op in ("ADD_A", "SUB_A", "ADD_B", "SUB_B"):
                t_node = t_w[w_idx]
                reg = am.Signal(am.signed(width), name=f"n{w_idx}_{op}")
                lhs = get_at(u, t_node - 1)
                rhs = get_at(v, t_node - 1)
                m.d.sync += reg.eq(lhs + rhs if op.startswith("ADD") else lhs - rhs)
                wire_at[(w_idx, t_node)] = reg
            elif op == "MUL18":
                dsp = Mul18Pipelined(use_ecp5_prim=self.use_ecp5_prim)
                m.submodules[f"dsp_{mul_idx}"] = dsp
                mul_idx += 1
                m.d.comb += [
                    dsp.a.eq(get_at(u, 3)),
                    dsp.b.eq(get_at(v, 3)),
                ]
                wire_at[(w_idx, t_w[w_idx])] = dsp.p
            else:
                s_node = stage_of[w_idx]
                t_in = t_dsp_out + s_node - 1
                lhs = comb_sig[u] if stage_of[u] == s_node else get_at(u, t_in)
                rhs = comb_sig[v] if stage_of[v] == s_node else get_at(v, t_in)
                expr = lhs + rhs if op == "ADD_P" else lhs - rhs
                if raw_d[w_idx] % 2 == 1:
                    sig = am.Signal(am.signed(width), name=f"c{w_idx}_{op}")
                    m.d.comb += sig.eq(expr)
                    comb_sig[w_idx] = sig
                else:
                    reg = am.Signal(am.signed(width), name=f"n{w_idx}_{op}")
                    m.d.sync += reg.eq(expr)
                    wire_at[(w_idx, t_w[w_idx])] = reg

        # Align all 31 limb-polynomial coefficients c_0..c_30 to t_dag_out (width <= 42)
        c_wires = []
        for k, out_w in enumerate(outputs):
            cw = am.Signal(am.signed(42), name=f"c_aligned_{k}")
            m.d.comb += cw.eq(get_at(out_w, t_dag_out))
            c_wires.append(cw)

        # Stage R1: split signed 42b coefficients into 16b columns s[0..31] (signed 19b)
        s_col = [am.Signal(am.signed(19), name=f"r1_s_{j}") for j in range(32)]
        for j in range(32):
            terms = []
            if j <= 30:
                terms.append(c_wires[j][:16])
            if 1 <= j <= 31:
                terms.append(c_wires[j - 1][16:32])
            if j >= 2:
                terms.append(c_wires[j - 2][32:42].as_signed())
            m.d.sync += s_col[j].eq(sum(terms))

        # Stage R2: pair 16b columns into 32b chunks + signed 4b inter-chunk carries
        val32 = [am.Signal(32, name=f"r2_val32_{k}") for k in range(16)]
        c_car = [am.Signal(am.signed(4), name=f"r2_c_{k}") for k in range(16)]
        for k in range(16):
            ch = am.Signal(am.signed(36), name=f"r2_ch_{k}")
            m.d.comb += ch.eq(s_col[2 * k] + (s_col[2 * k + 1] << 16))
            m.d.sync += [
                val32[k].eq(ch[:32]),
                c_car[k].eq(ch[32:].as_signed()),
            ]

        # Stage R3: local carry hop reducing inter-chunk carries to {-1, 0, +1}
        u32 = [am.Signal(32, name=f"r3_u32_{k}") for k in range(16)]
        d_car = [am.Signal(am.signed(2), name=f"r3_d_{k}") for k in range(16)]
        for k in range(16):
            vk = am.Signal(am.signed(34), name=f"r3_v_{k}")
            m.d.comb += vk.eq(val32[k] + (c_car[k - 1] if k > 0 else 0))
            m.d.sync += [
                u32[k].eq(vk[:32]),
                d_car[k].eq(vk[32:].as_signed()),
            ]

        # Stage R4a1 + R4a2: 2-stage Kogge-Stone parallel prefix for signed {-1, 0, +1} carry
        def unpack_tf(sig: am.Signal):
            return (sig[0], sig[1], sig[2], sig[3], sig[4], sig[5])

        def compose_tf(g, f):
            gp, gn, g0p, g0n, gmp, gmn = g
            fp, fn, f0p, f0n, fmp, fmn = f
            out = []
            for ap, an in ((fp, fn), (f0p, f0n), (fmp, fmn)):
                out.append(am.Mux(ap, gp, am.Mux(an, gmp, g0p)))
                out.append(am.Mux(ap, gn, am.Mux(an, gmn, g0n)))
            return tuple(out)

        # Stage R4a1: local transfer functions + stride-1 prefix
        L0 = [am.Signal(6, name=f"r4_l0_{k}") for k in range(15)]
        L1_r = [am.Signal(6, name=f"r4_l1r_{k}") for k in range(15)]
        u32_r1 = [am.Signal(32, name=f"r4_u32_r1_{k}") for k in range(16)]
        for k in range(15):
            is_max_k = u32[k] == 0xFFFFFFFF
            is_zero_k = u32[k] == 0
            d_p1 = d_car[k] == 1
            d_0 = d_car[k] == 0
            d_m1 = d_car[k] == -1
            m.d.comb += L0[k].eq(
                am.Cat(
                    d_p1 | (d_0 & is_max_k),
                    d_m1 & ~is_max_k,
                    d_p1,
                    d_m1,
                    d_p1 & ~is_zero_k,
                    d_m1 | (d_0 & is_zero_k),
                )
            )
            if k == 0:
                m.d.sync += L1_r[k].eq(L0[k])
            else:
                m.d.sync += L1_r[k].eq(am.Cat(*compose_tf(unpack_tf(L0[k]), unpack_tf(L0[k - 1]))))
        for k in range(16):
            m.d.sync += u32_r1[k].eq(u32[k])

        # Stage R4a2: stride-2, stride-4, and stride-8 prefix evaluation
        L2 = [am.Signal(6, name=f"r4_l2_{k}") for k in range(15)]
        L3 = [am.Signal(6, name=f"r4_l3_{k}") for k in range(15)]
        pos_r = [am.Signal(name=f"r4_pos_r_{k}") for k in range(16)]
        neg_r = [am.Signal(name=f"r4_neg_r_{k}") for k in range(16)]
        u32_r = [am.Signal(32, name=f"r4_u32_r_{k}") for k in range(16)]
        for k in range(15):
            if k < 2:
                m.d.comb += L2[k].eq(L1_r[k])
            else:
                m.d.comb += L2[k].eq(am.Cat(*compose_tf(unpack_tf(L1_r[k]), unpack_tf(L1_r[k - 2]))))
            if k < 4:
                m.d.comb += L3[k].eq(L2[k])
            else:
                m.d.comb += L3[k].eq(am.Cat(*compose_tf(unpack_tf(L2[k]), unpack_tf(L2[k - 4]))))
        m.d.sync += [
            pos_r[0].eq(0),
            neg_r[0].eq(0),
        ]
        for k in range(15):
            if k < 8:
                pk, nk = L3[k][2], L3[k][3]
            else:
                ap, an = L3[k - 8][2], L3[k - 8][3]
                gp, gn, g0p, g0n, gmp, gmn = unpack_tf(L3[k])
                pk = am.Mux(ap, gp, am.Mux(an, gmp, g0p))
                nk = am.Mux(ap, gn, am.Mux(an, gmn, g0n))
            m.d.sync += [
                pos_r[k + 1].eq(pk),
                neg_r[k + 1].eq(nk),
            ]
        for k in range(16):
            m.d.sync += u32_r[k].eq(u32_r1[k])

        # Stage R4b: single 32-bit increment/decrement per chunk -> lo[0..7], hi[0..7]
        prod32 = [am.Signal(32, name=f"r4_prod_{k}") for k in range(16)]
        for k in range(16):
            inc = am.Mux(neg_r[k], am.Const(0xFFFFFFFF, 32), am.Cat(pos_r[k], am.Const(0, 31)))
            m.d.sync += prod32[k].eq((u32_r[k] + inc)[:32])

        lo32 = prod32[:8]
        hi32 = prod32[8:]

        # Stage M1a: compute hi * 1025 and hi * 48 in parallel
        lo_m1a = [am.Signal(32, name=f"m1a_lo_{k}") for k in range(8)]
        hi_m1a = [am.Signal(32, name=f"m1a_hi_{k}") for k in range(8)]
        p_pos = [am.Signal(43, name=f"m1a_ppos_{k}") for k in range(8)]
        p_neg = [am.Signal(38, name=f"m1a_pneg_{k}") for k in range(8)]
        for k in range(8):
            m.d.sync += [
                lo_m1a[k].eq(lo32[k]),
                hi_m1a[k].eq(hi32[k]),
                p_pos[k].eq((hi32[k] << 10) + hi32[k]),
                p_neg[k].eq((hi32[k] << 5) + (hi32[k] << 4)),
            ]

        # Stage M1b: hk = hi * 977 = p_pos - p_neg
        lo_m1b = [am.Signal(32, name=f"m1b_lo_{k}") for k in range(8)]
        hi_m1b = [am.Signal(32, name=f"m1b_hi_{k}") for k in range(8)]
        hk = [am.Signal(42, name=f"m1b_hk_{k}") for k in range(8)]
        for k in range(8):
            m.d.sync += [
                lo_m1b[k].eq(lo_m1a[k]),
                hi_m1b[k].eq(hi_m1a[k]),
                hk[k].eq((p_pos[k] - p_neg[k])[:42]),
            ]

        # Stage M1c: balanced 2-level sum f1 = (lo + hk_lo) + (hi + hk_hi)
        f1_lo = [am.Signal(32, name=f"m1c_lo_{k}") for k in range(9)]
        f1_c = [am.Signal(3, name=f"m1c_c_{k}") for k in range(9)]
        for k in range(9):
            pa = am.Signal(33, name=f"m1c_pa_{k}")
            pb = am.Signal(33, name=f"m1c_pb_{k}")
            f1 = am.Signal(35, name=f"m1c_f1_{k}")
            if k < 8:
                m.d.comb += pa.eq(lo_m1b[k] + hk[k][:32])
            else:
                m.d.comb += pa.eq(0)
            if k > 0:
                m.d.comb += pb.eq(hi_m1b[k - 1] + hk[k - 1][32:42])
            else:
                m.d.comb += pb.eq(0)
            m.d.comb += f1.eq(pa + pb)
            m.d.sync += [
                f1_lo[k].eq(f1[:32]),
                f1_c[k].eq(f1[32:35]),
            ]

        # Stage M2: local carry absorption across 10 chunks
        um32 = [am.Signal(32, name=f"m2_u32_{k}") for k in range(10)]
        uc = [am.Signal(name=f"m2_uc_{k}") for k in range(10)]
        umax = [am.Signal(name=f"m2_umax_{k}") for k in range(10)]
        for k in range(10):
            uk = am.Signal(33, name=f"m2_u_{k}")
            m.d.comb += uk.eq((f1_lo[k] if k < 9 else 0) + (f1_c[k - 1] if k > 0 else 0))
            m.d.sync += [
                um32[k].eq(uk[:32]),
                uc[k].eq(uk[32]),
                umax[k].eq(uk[:32] == 0xFFFFFFFF),
            ]

        # Stage M3: 10-chunk hardware CCU2C carry prefix -> U_lo[0..7], U_hi (34b)
        m3_a = am.Signal(10, name="m3_agp")
        m3_b = am.Signal(10, name="m3_bg")
        m3_s = am.Signal(11, name="m3_sgp")
        m.d.comb += [
            m3_a.eq(am.Cat(*(uc[k] | umax[k] for k in range(10)))),
            m3_b.eq(am.Cat(*uc)),
            m3_s.eq(m3_a + m3_b),
        ]
        U_lo = [am.Signal(32, name=f"m3_ulo_{k}") for k in range(8)]
        U_c8 = am.Signal(32, name="m3_u8")
        U_c9 = am.Signal(2, name="m3_u9")
        for k in range(10):
            cin_k = (m3_s[k] ^ m3_a[k] ^ m3_b[k]) if k > 0 else 0
            sum_k = (um32[k] + cin_k)[:32]
            if k < 8:
                m.d.sync += U_lo[k].eq(sum_k)
            elif k == 8:
                m.d.sync += U_c8.eq(sum_k)
            else:
                m.d.sync += U_c9.eq(sum_k[:2])

        # Stage M4a: compute U_hi*1025 and U_hi*48 while pre-adding U_hi into U_lo[1..2]
        U_hi = am.Signal(34, name="m4a_uhi")
        m.d.comb += U_hi.eq(am.Cat(U_c8, U_c9))
        p0 = am.Signal(45, name="m4a_p0")
        n0 = am.Signal(40, name="m4a_n0")
        s1_lo = am.Signal(32, name="m4a_s1lo")
        s1_c = am.Signal(name="m4a_s1c")
        s2_lo = am.Signal(32, name="m4a_s2lo")
        s2_c = am.Signal(name="m4a_s2c")
        U_lo_a = {k: am.Signal(32, name=f"m4a_ulo_{k}") for k in (0, 3, 4, 5, 6, 7)}
        s1 = am.Signal(33, name="m4a_s1")
        s2 = am.Signal(33, name="m4a_s2")
        m.d.comb += [
            s1.eq(U_lo[1] + U_hi[:32]),
            s2.eq(U_lo[2] + U_hi[32:34]),
        ]
        m.d.sync += [
            p0.eq(((U_hi << 10) + U_hi)[:45]),
            n0.eq(((U_hi << 5) + (U_hi << 4))[:40]),
            s1_lo.eq(s1[:32]),
            s1_c.eq(s1[32]),
            s2_lo.eq(s2[:32]),
            s2_c.eq(s2[32]),
        ]
        for k, reg_k in U_lo_a.items():
            m.d.sync += reg_k.eq(U_lo[k])

        # Stage M4b: complete uh977_r = p0 - n0 and absorb s1_c into s2
        uh977_r = am.Signal(44, name="m4b_uh977r")
        s2_fin = am.Signal(32, name="m4b_s2fin")
        s2_c_fin = am.Signal(name="m4b_s2cfin")
        s1_lo_b = am.Signal(32, name="m4b_s1lo")
        U_lo_b = {k: am.Signal(32, name=f"m4b_ulo_{k}") for k in (0, 3, 4, 5, 6, 7)}
        s2_adj = am.Signal(33, name="m4b_s2adj")
        m.d.comb += s2_adj.eq(s2_lo + s1_c)
        m.d.sync += [
            uh977_r.eq((p0 - n0)[:44]),
            s2_fin.eq(s2_adj[:32]),
            s2_c_fin.eq(s2_c | s2_adj[32]),
            s1_lo_b.eq(s1_lo),
        ]
        for k, reg_a in U_lo_a.items():
            m.d.sync += U_lo_b[k].eq(reg_a)

        # Stage M4c: second fold U_lo + U_hi * (2^32 + 977)
        v32 = [am.Signal(32, name=f"m4c_v32_{k}") for k in range(8)]
        vc = [am.Signal(name=f"m4c_vc_{k}") for k in range(3)]
        vmax = [am.Signal(name=f"m4c_vmax_{k}") for k in range(8)]
        v0 = am.Signal(33, name="m4c_v0")
        v1 = am.Signal(33, name="m4c_v1")
        m.d.comb += [
            v0.eq(U_lo_b[0] + uh977_r[:32]),
            v1.eq(s1_lo_b + uh977_r[32:44]),
        ]
        m.d.sync += [
            v32[0].eq(v0[:32]),
            vc[0].eq(v0[32]),
            vmax[0].eq(v0[:32] == 0xFFFFFFFF),
            v32[1].eq(v1[:32]),
            vc[1].eq(v1[32]),
            vmax[1].eq(v1[:32] == 0xFFFFFFFF),
            v32[2].eq(s2_fin),
            vc[2].eq(s2_c_fin),
            vmax[2].eq(s2_fin == 0xFFFFFFFF),
        ]
        for k in range(3, 8):
            m.d.sync += [
                v32[k].eq(U_lo_b[k]),
                vmax[k].eq(U_lo_b[k] == 0xFFFFFFFF),
            ]

        # Stage M5: 8-chunk hardware CCU2C carry prefix -> V_lo[0..7], V_wrap
        vc_all = [vc[k] if k < 3 else am.Const(0) for k in range(8)]
        m5_a = am.Signal(8, name="m5_agp")
        m5_b = am.Signal(8, name="m5_bg")
        m5_s = am.Signal(9, name="m5_sgp")
        m.d.comb += [
            m5_a.eq(am.Cat(*(vc_all[k] | vmax[k] for k in range(8)))),
            m5_b.eq(am.Cat(*vc_all)),
            m5_s.eq(m5_a + m5_b),
        ]
        V_lo = [am.Signal(32, name=f"m5_vlo_{k}") for k in range(8)]
        V_wrap = am.Signal(name="m5_vwrap")
        for k in range(8):
            vcin_k = (m5_s[k] ^ m5_a[k] ^ m5_b[k]) if k > 0 else 0
            m.d.sync += V_lo[k].eq((v32[k] + vcin_k)[:32])
        m.d.sync += V_wrap.eq(m5_s[8])

        # Stage M6a: precompute T0 = V_lo[0] + 977, T1_base = V_lo[1] + 1, and V_max[2..7]
        V_d = [am.Signal(32, name=f"m6a_vd_{k}") for k in range(8)]
        V_wrap_d = am.Signal(name="m6a_vwrapd")
        t0_lo = am.Signal(32, name="m6a_t0lo")
        t0_c = am.Signal(name="m6a_t0c")
        t1_base = am.Signal(32, name="m6a_t1base")
        t1_c_base = am.Signal(name="m6a_t1cbase")
        t1_is_max = am.Signal(name="m6a_t1max")
        V_max = [am.Signal(name=f"m6a_vmax_{k}") for k in range(2, 8)]
        t0_sum = am.Signal(33, name="m6a_t0sum")
        t1_pre = am.Signal(33, name="m6a_t1pre")
        m.d.comb += [
            t0_sum.eq(V_lo[0] + 977),
            t1_pre.eq(V_lo[1] + 1),
        ]
        m.d.sync += [
            t0_lo.eq(t0_sum[:32]),
            t0_c.eq(t0_sum[32]),
            t1_base.eq(t1_pre[:32]),
            t1_c_base.eq(t1_pre[32]),
            t1_is_max.eq(V_lo[1] == 0xFFFFFFFE),
            V_wrap_d.eq(V_wrap),
        ]
        for k in range(8):
            m.d.sync += V_d[k].eq(V_lo[k])
        for k in range(2, 8):
            m.d.sync += V_max[k - 2].eq(V_lo[k] == 0xFFFFFFFF)

        # Stage M6b: balanced prefix + canonical selection with no post-adder mux on chunks 2..7
        t1_carry = am.Signal(name="m6b_t1c")
        p01 = am.Signal(name="m6b_p01")
        p012 = am.Signal(name="m6b_p012")
        p34 = am.Signal(name="m6b_p34")
        p345 = am.Signal(name="m6b_p345")
        tcin = [am.Signal(name=f"m6b_tcin_{k}") for k in range(7)]
        sel_t = am.Signal(name="m6b_selt")
        m.d.comb += [
            t1_carry.eq(t1_c_base | (t1_is_max & t0_c)),
            p01.eq(V_max[0] & V_max[1]),
            p012.eq(p01 & V_max[2]),
            p34.eq(V_max[3] & V_max[4]),
            p345.eq(p34 & V_max[5]),
            tcin[0].eq(t1_carry),
            tcin[1].eq(t1_carry & V_max[0]),
            tcin[2].eq(t1_carry & p01),
            tcin[3].eq(t1_carry & p012),
            tcin[4].eq(t1_carry & p012 & V_max[3]),
            tcin[5].eq(t1_carry & p012 & p34),
            tcin[6].eq(t1_carry & p012 & p345),
            sel_t.eq(V_wrap_d | tcin[6]),
        ]
        res_chunks = [
            am.Mux(sel_t, t0_lo, V_d[0]),
            am.Mux(sel_t, (t1_base + t0_c)[:32], V_d[1]),
        ]
        for k in range(2, 8):
            res_chunks.append((V_d[k] + (sel_t & tcin[k - 2]))[:32])
        res_256 = am.Cat(*res_chunks)
        m.d.sync += self.p_out.eq(res_256 ^ fault_pipe[self.LATENCY - 1])

        return m
