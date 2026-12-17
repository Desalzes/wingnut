"""Compact 16-DSP 4x64-bit CIOS Montgomery multiplier for secp256k1.

Implements Koc, Acar, & Kaliski (IEEE Micro 1996) CIOS multiplication
``a_mont * b_mont * 2^{-256} mod p`` matching ``cios_montgomery_mul_256`` in
``experiments/track3_math_accel/secp256k1_pipeline_model.py`` bit-for-bit.
Uses one shared 16-DSP 64x64->128 pipelined multiplier and 32-bit chunked
carry accumulation (no 128-bit or 256-bit combinational carry chains).
"""

from __future__ import annotations

import amaranth as am

from rtl.track3.mul18_dsp import Mul18Pipelined

SECP256K1_P = (1 << 256) - (1 << 32) - 977
MASK64 = (1 << 64) - 1
MONT_N0_PRIME = (-pow(SECP256K1_P & MASK64, -1, 1 << 64)) & MASK64


class Mul64x64Pipelined(am.Elaboratable):
    """Pipelined 64x64 -> 128-bit unsigned multiplier using 16 Mul18Pipelined DSPs."""

    LATENCY = 9  # 1 input + 3 DSP + 2 column-sum + 3 chunked-recombine

    def __init__(self, use_ecp5_prim: bool = False) -> None:
        self.use_ecp5_prim = use_ecp5_prim
        self.in_valid = am.Signal()
        self.x = am.Signal(64)
        self.y = am.Signal(64)
        self.out_valid = am.Signal()
        self.prod = am.Signal(128)

    def elaborate(self, platform) -> am.Module:
        m = am.Module()

        vpipe = [self.in_valid] + [am.Signal(name=f"m64_vp_{k}") for k in range(1, self.LATENCY + 1)]
        for k in range(1, self.LATENCY + 1):
            m.d.sync += vpipe[k].eq(vpipe[k - 1])
        m.d.comb += self.out_valid.eq(vpipe[self.LATENCY])

        # Stage 1: register 16-bit unsigned limbs in signed(18)
        xl = [am.Signal(am.signed(18), name=f"xl_{i}") for i in range(4)]
        yl = [am.Signal(am.signed(18), name=f"yl_{j}") for j in range(4)]
        for i in range(4):
            m.d.sync += [
                xl[i].eq(self.x.word_select(i, 16)),
                yl[i].eq(self.y.word_select(i, 16)),
            ]

        # Stages 2..4: 16 Mul18Pipelined DSPs
        prods = [[None] * 4 for _ in range(4)]
        for i in range(4):
            for j in range(4):
                dsp = Mul18Pipelined(use_ecp5_prim=self.use_ecp5_prim)
                m.submodules[f"dsp_{i}_{j}"] = dsp
                m.d.comb += [dsp.a.eq(xl[i]), dsp.b.eq(yl[j])]
                prods[i][j] = dsp.p[:32]

        # Stages 5a..5b: 2-stage 3:2 CSA + pair tree over 16-bit columns c=0..7 (each <= 7 terms)
        def csa3_unsigned(a, b, c, width: int, prefix: str) -> am.Signal:
            ax = am.Signal(width, name=f"{prefix}_ax")
            bx = am.Signal(width, name=f"{prefix}_bx")
            cx = am.Signal(width, name=f"{prefix}_cx")
            csa_s = am.Signal(width, name=f"{prefix}_csas")
            csa_c = am.Signal(width, name=f"{prefix}_csac")
            out = am.Signal(width, name=f"{prefix}_out")
            m.d.comb += [
                ax.eq(a),
                bx.eq(b),
                cx.eq(c),
                csa_s.eq(ax ^ bx ^ cx),
                csa_c.eq((((ax & bx) | (bx & cx) | (ax & cx)) << 1)[:width]),
                out.eq((csa_s + csa_c)[:width]),
            ]
            return out

        col = [am.Signal(20, name=f"col_{c}") for c in range(8)]
        for c in range(8):
            terms = []
            for i in range(4):
                for j in range(4):
                    if i + j == c:
                        terms.append(prods[i][j][:16])
                    if i + j + 1 == c:
                        terms.append(prods[i][j][16:32])
            g0 = terms[0:2]
            g1 = terms[2:4]
            g2 = terms[4:7]

            p0 = am.Signal(17, name=f"col5a_p0_{c}")
            m.d.sync += p0.eq(g0[0] if len(g0) == 1 else g0[0] + g0[1])
            parts = [p0]

            if g1:
                p1 = am.Signal(17, name=f"col5a_p1_{c}")
                m.d.sync += p1.eq(g1[0] if len(g1) == 1 else g1[0] + g1[1])
                parts.append(p1)

            if g2:
                p2 = am.Signal(18, name=f"col5a_p2_{c}")
                if len(g2) == 1:
                    m.d.sync += p2.eq(g2[0])
                elif len(g2) == 2:
                    m.d.sync += p2.eq(g2[0] + g2[1])
                else:
                    m.d.sync += p2.eq(csa3_unsigned(g2[0], g2[1], g2[2], 18, f"c{c}_g2"))
                parts.append(p2)

            if len(parts) == 1:
                m.d.sync += col[c].eq(parts[0])
            elif len(parts) == 2:
                m.d.sync += col[c].eq(parts[0] + parts[1])
            else:
                m.d.sync += col[c].eq(csa3_unsigned(parts[0], parts[1], parts[2], 20, f"c{c}_5b"))

        # Stage 6: group into 4 x 32-bit chunks + 4-bit carries
        val32 = [am.Signal(32, name=f"val32_{k}") for k in range(4)]
        c_car = [am.Signal(4, name=f"c_car_{k}") for k in range(4)]
        for k in range(4):
            ch = am.Signal(36, name=f"ch_{k}")
            m.d.comb += ch.eq(col[2 * k] + (col[2 * k + 1] << 16))
            m.d.sync += [val32[k].eq(ch[:32]), c_car[k].eq(ch[32:36])]

        # Stage 7: local carry absorption -> u32[0..3], uc[0..3]
        u32 = [am.Signal(32, name=f"u32_{k}") for k in range(4)]
        uc = [am.Signal(name=f"uc_{k}") for k in range(4)]
        umax = [am.Signal(name=f"umax_{k}") for k in range(4)]
        for k in range(4):
            vk = am.Signal(33, name=f"vk_{k}")
            m.d.comb += vk.eq(val32[k] + (c_car[k - 1] if k > 0 else 0))
            m.d.sync += [
                u32[k].eq(vk[:32]),
                uc[k].eq(vk[32]),
                umax[k].eq(vk[:32] == 0xFFFFFFFF),
            ]

        # Stage 8: 4-chunk carry prefix -> 128-bit product
        cin = [am.Const(0)] + [am.Signal(name=f"cin_{k}") for k in range(1, 5)]
        out32 = [am.Signal(32, name=f"out32_{k}") for k in range(4)]
        for k in range(4):
            m.d.comb += cin[k + 1].eq(uc[k] | (umax[k] & cin[k]))
            m.d.sync += out32[k].eq((u32[k] + cin[k])[:32])
        m.d.comb += self.prod.eq(am.Cat(*out32))

        return m


class CiosMontgomeryMul256(am.Elaboratable):
    """4x64-bit CIOS Montgomery multiplier over secp256k1 (16 MULT18X18D DSPs)."""

    def __init__(self, use_ecp5_prim: bool = False) -> None:
        self.use_ecp5_prim = use_ecp5_prim
        self.start = am.Signal()
        self.a_in = am.Signal(256)
        self.b_in = am.Signal(256)
        self.fault_inject = am.Signal()

        self.busy = am.Signal()
        self.done = am.Signal()
        self.p_out = am.Signal(256)
        self.cycles_taken = am.Signal(16)

    def elaborate(self, platform) -> am.Module:
        m = am.Module()
        mul64 = m.submodules.mul64 = Mul64x64Pipelined(use_ecp5_prim=self.use_ecp5_prim)

        n_limbs = [(SECP256K1_P >> (64 * k)) & MASK64 for k in range(4)]
        a = am.Array([am.Signal(64, name=f"a_{k}") for k in range(4)])
        b = am.Array([am.Signal(64, name=f"b_{k}") for k in range(4)])
        t = am.Array([am.Signal(64, name=f"t_{k}") for k in range(6)])
        c_reg = am.Signal(64)
        m_reg = am.Signal(64)
        prod_reg = am.Signal(128)

        outer_i = am.Signal(2)
        inner_j = am.Signal(2)
        phase = am.Signal(3)  # 0: ab_mul, 1: m_mul, 2: mn0_mul, 3: mnj_mul
        chunk_idx = am.Signal(3)
        acc_carry = am.Signal(2)
        t_lo_buf = am.Signal(64)
        c_hi_buf = am.Signal(64)
        t_cur_reg = am.Signal(64)
        c_cur_reg = am.Signal(64)
        t4_nonzero = am.Signal()
        sel_trial_reg = am.Signal()
        trial_w = am.Array([am.Signal(32, name=f"trial_w_{k}") for k in range(8)])
        fault_latched = am.Signal()
        cyc_cnt = am.Signal(16)

        # 32-bit chunk add datapath for 128-bit MAC step (reads pre-latched t_cur_reg/c_cur_reg)
        add_t32 = am.Mux(chunk_idx < 2, t_cur_reg.word_select(chunk_idx[0], 32), 0)
        add_c32 = am.Mux(chunk_idx < 2, c_cur_reg.word_select(chunk_idx[0], 32), 0)
        add_p32 = prod_reg.word_select(chunk_idx[:2], 32)
        add_sum = am.Signal(34)
        m.d.comb += add_sum.eq(add_t32 + add_c32 + add_p32 + acc_carry)

        # Final 32-bit chunked reduction (+ P_C)
        t_words32 = am.Array([t[k // 2].word_select(k % 2, 32) for k in range(8)])
        pc_adj = am.Mux(chunk_idx == 0, 977, am.Mux(chunk_idx == 1, 1, 0))
        red_sum = am.Signal(33)
        m.d.comb += red_sum.eq(t_words32[chunk_idx] + pc_adj + acc_carry[0])

        m.d.sync += [
            mul64.in_valid.eq(0),
            self.done.eq(0),
        ]

        with m.FSM(init="IDLE") as fsm:
            m.d.comb += self.busy.eq(~fsm.ongoing("IDLE"))

            with m.State("IDLE"):
                with m.If(self.start):
                    for k in range(4):
                        m.d.sync += [
                            a[k].eq(self.a_in.word_select(k, 64)),
                            b[k].eq(self.b_in.word_select(k, 64)),
                            t[k].eq(0),
                        ]
                    m.d.sync += [
                        t[4].eq(0),
                        t[5].eq(0),
                        c_reg.eq(0),
                        outer_i.eq(0),
                        inner_j.eq(0),
                        phase.eq(0),
                        fault_latched.eq(self.fault_inject),
                        cyc_cnt.eq(1),
                    ]
                    m.next = "LAUNCH_MUL"

            with m.State("LAUNCH_MUL"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                with m.If(phase == 0):
                    m.d.sync += [mul64.x.eq(a[inner_j]), mul64.y.eq(b[outer_i])]
                with m.Elif(phase == 1):
                    m.d.sync += [mul64.x.eq(t[0]), mul64.y.eq(MONT_N0_PRIME)]
                with m.Else():
                    m.d.sync += [
                        mul64.x.eq(m_reg),
                        mul64.y.eq(am.Array([am.Const(v, 64) for v in n_limbs])[inner_j]),
                    ]
                m.d.sync += mul64.in_valid.eq(1)
                m.next = "WAIT_MUL"

            with m.State("WAIT_MUL"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                with m.If(mul64.out_valid):
                    m.d.sync += [
                        prod_reg.eq(mul64.prod),
                        chunk_idx.eq(0),
                        acc_carry.eq(0),
                    ]
                    with m.If(phase == 1):
                        m.d.sync += [
                            m_reg.eq(mul64.prod[:64]),
                            phase.eq(2),
                            inner_j.eq(0),
                        ]
                        m.next = "LAUNCH_MUL"
                    with m.Else():
                        m.d.sync += [
                            t_cur_reg.eq(t[inner_j]),
                            c_cur_reg.eq(am.Mux(phase == 2, 0, c_reg)),
                        ]
                        m.next = "ACC_CHUNKS"

            with m.State("ACC_CHUNKS"):
                m.d.sync += [
                    cyc_cnt.eq(cyc_cnt + 1),
                    acc_carry.eq(add_sum[32:34]),
                ]
                with m.If(chunk_idx == 0):
                    m.d.sync += t_lo_buf[:32].eq(add_sum[:32])
                with m.Elif(chunk_idx == 1):
                    m.d.sync += t_lo_buf[32:64].eq(add_sum[:32])
                with m.Elif(chunk_idx == 2):
                    m.d.sync += c_hi_buf[:32].eq(add_sum[:32])
                with m.Elif(chunk_idx == 3):
                    lo_val = t_lo_buf
                    hi_val = am.Cat(c_hi_buf[:32], add_sum[:32])
                    with m.If(phase == 0):
                        m.d.sync += [
                            t[inner_j].eq(lo_val),
                            c_reg.eq(hi_val),
                        ]
                        with m.If(inner_j == 3):
                            m.d.sync += [chunk_idx.eq(0), acc_carry.eq(0)]
                            m.next = "CARRY_TOP_AB"
                        with m.Else():
                            m.d.sync += inner_j.eq(inner_j + 1)
                            m.next = "LAUNCH_MUL"
                    with m.Elif(phase == 2):
                        m.d.sync += [
                            c_reg.eq(hi_val),
                            phase.eq(3),
                            inner_j.eq(1),
                        ]
                        m.next = "LAUNCH_MUL"
                    with m.Else():  # phase == 3, inner_j in 1..3
                        m.d.sync += [
                            t[(inner_j - 1)[:2]].eq(lo_val),
                            c_reg.eq(hi_val),
                        ]
                        with m.If(inner_j == 3):
                            m.d.sync += [chunk_idx.eq(0), acc_carry.eq(0)]
                            m.next = "CARRY_TOP_MN"
                        with m.Else():
                            m.d.sync += inner_j.eq(inner_j + 1)
                            m.next = "LAUNCH_MUL"
                with m.If(chunk_idx < 3):
                    m.d.sync += chunk_idx.eq(chunk_idx + 1)

            with m.State("CARRY_TOP_AB"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                s_ab = am.Signal(33)
                m.d.comb += s_ab.eq(
                    t[4].word_select(chunk_idx[0], 32)
                    + c_reg.word_select(chunk_idx[0], 32)
                    + acc_carry[0]
                )
                m.d.sync += acc_carry.eq(s_ab[32])
                with m.If(chunk_idx == 0):
                    m.d.sync += [t_lo_buf[:32].eq(s_ab[:32]), chunk_idx.eq(1)]
                with m.Else():
                    m.d.sync += [
                        t[4].eq(am.Cat(t_lo_buf[:32], s_ab[:32])),
                        t[5].eq(s_ab[32]),
                        phase.eq(1),
                    ]
                    m.next = "LAUNCH_MUL"

            with m.State("CARRY_TOP_MN"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                s_mn = am.Signal(33)
                m.d.comb += s_mn.eq(
                    t[4].word_select(chunk_idx[0], 32)
                    + c_reg.word_select(chunk_idx[0], 32)
                    + acc_carry[0]
                )
                m.d.sync += acc_carry.eq(s_mn[32])
                with m.If(chunk_idx == 0):
                    m.d.sync += [t_lo_buf[:32].eq(s_mn[:32]), chunk_idx.eq(1)]
                with m.Else():
                    m.d.sync += [
                        t[3].eq(am.Cat(t_lo_buf[:32], s_mn[:32])),
                        t[4].eq(t[5] + s_mn[32]),
                        t[5].eq(0),
                    ]
                    with m.If(outer_i == 3):
                        m.d.sync += [
                            t4_nonzero.eq((t[5] + s_mn[32]) != 0),
                            chunk_idx.eq(0),
                            acc_carry.eq(0),
                        ]
                        m.next = "FINAL_REDUCE"
                    with m.Else():
                        m.d.sync += [
                            outer_i.eq(outer_i + 1),
                            inner_j.eq(0),
                            c_reg.eq(0),
                            phase.eq(0),
                        ]
                        m.next = "LAUNCH_MUL"

            with m.State("FINAL_REDUCE"):
                m.d.sync += [
                    cyc_cnt.eq(cyc_cnt + 1),
                    trial_w[chunk_idx].eq(red_sum[:32]),
                    acc_carry.eq(red_sum[32]),
                ]
                with m.If(chunk_idx == 7):
                    m.d.sync += sel_trial_reg.eq(t4_nonzero | red_sum[32])
                    m.next = "FINAL_SELECT"
                with m.Else():
                    m.d.sync += chunk_idx.eq(chunk_idx + 1)

            with m.State("FINAL_SELECT"):
                trial_cat = am.Cat(*[trial_w[k] for k in range(8)])
                raw_cat = am.Cat(t[0], t[1], t[2], t[3])
                final_val = am.Mux(sel_trial_reg, trial_cat, raw_cat)
                m.d.sync += [
                    self.p_out.eq(final_val ^ fault_latched),
                    self.done.eq(1),
                    self.cycles_taken.eq(cyc_cnt),
                ]
                m.next = "IDLE"

        return m
