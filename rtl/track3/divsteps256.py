"""Constant-time 256-bit Bernstein-Yang divsteps modular inverter over secp256k1 F_p.

Uses 16 redundant 16-bit signed limbs (``signed(18)`` registers), two-cycle
pipelined divstep execution (STEP_A / STEP_B) with an 8-entry LUT4 table for
``qp * 977``, and a 4-pass shift-register limb-serial canonicalizer so there
are ZERO 256-bit combinational carry chains, ZERO 16:1 limb multiplexers, and
ZERO DSP multipliers (0 MULT18X18D).
"""

from __future__ import annotations

import amaranth as am

SECP256K1_P = (1 << 256) - (1 << 32) - 977
DIVSTEPS_COUNT = 742
NUM_LIMBS = 16


def _const_limbs16(val: int) -> list[int]:
    return [(val >> (16 * k)) & 0xFFFF for k in range(NUM_LIMBS)]


class Divsteps256(am.Elaboratable):
    """Constant-time 742-step Bernstein-Yang modular inverter for secp256k1."""

    def __init__(self) -> None:
        self.start = am.Signal()
        self.a_in = am.Signal(256)
        self.fault_inject = am.Signal()

        self.busy = am.Signal()
        self.done = am.Signal()
        self.inv_out = am.Signal(256)
        self.cycles_taken = am.Signal(16)

    def elaborate(self, platform) -> am.Module:
        m = am.Module()

        p_limbs = _const_limbs16(SECP256K1_P)

        f = [am.Signal(am.signed(18), name=f"f_{k}") for k in range(NUM_LIMBS)]
        g = [am.Signal(am.signed(18), name=f"g_{k}") for k in range(NUM_LIMBS)]
        v = [am.Signal(am.signed(18), name=f"v_{k}") for k in range(NUM_LIMBS)]
        r = [am.Signal(am.signed(18), name=f"r_{k}") for k in range(NUM_LIMBS)]

        # Pipeline registers between STEP_A (swap + add/sub) and STEP_B (fold + halving)
        tg_reg = [am.Signal(am.signed(20), name=f"tg_reg_{k}") for k in range(NUM_LIMBS)]
        sr_reg = [am.Signal(am.signed(20), name=f"sr_reg_{k}") for k in range(NUM_LIMBS)]

        out_limbs = [am.Signal(16, name=f"out_limb_{k}") for k in range(NUM_LIMBS)]
        trial_limbs = [am.Signal(16, name=f"trial_limb_{k}") for k in range(NUM_LIMBS)]

        delta = am.Signal(am.signed(12), init=1)
        delta_pos = am.Signal(init=1)
        swap_r = [
            am.Signal(name=f"swap_r_{k}", attrs={"keep": 1, "nomerge": 1})
            for k in range(NUM_LIMBS)
        ]
        g_odd_r = [
            am.Signal(name=f"g_odd_r_{k}", attrs={"keep": 1, "nomerge": 1})
            for k in range(NUM_LIMBS)
        ]
        step_cnt = am.Signal(10)
        limb_idx = am.Signal(4)
        carry = am.Signal(am.signed(8))
        f_neg = am.Signal()
        top_c = am.Signal(am.signed(5))
        top_c_977 = am.Signal(am.signed(13))
        final_c = am.Signal(am.signed(3))
        sel_trial_reg = am.Signal()
        fault_latched = am.Signal()
        cyc_cnt = am.Signal(16)

        delta_next = am.Signal(am.signed(13))
        m.d.comb += delta_next.eq(am.Mux(swap_r[0], 1 - delta, delta + 1))

        # STEP_B combinational signals from registered tg_reg / sr_reg
        ug = [am.Signal(am.signed(20), name=f"ug_{k}") for k in range(NUM_LIMBS)]
        m.d.comb += ug[0].eq(tg_reg[0][:16])
        for k in range(1, NUM_LIMBS - 1):
            m.d.comb += ug[k].eq(tg_reg[k][:16] + tg_reg[k - 1][16:].as_signed())
        m.d.comb += ug[15].eq(tg_reg[15] + tg_reg[14][16:].as_signed())

        q = am.Signal(am.signed(4))
        fold_odd = am.Signal()
        qp = am.Signal(am.signed(4))
        m.d.comb += [
            q.eq(sr_reg[15][16:].as_signed()),
            fold_odd.eq(sr_reg[0][0] ^ q[0]),
            qp.eq(q - fold_odd),
        ]

        qp977_lut = am.Array([am.Const(val * 977, am.signed(13)) for val in range(-4, 4)])
        qp977 = am.Signal(am.signed(13))
        m.d.comb += qp977.eq(qp977_lut[(qp + 4)[:3]])

        tr = [am.Signal(am.signed(20), name=f"tr_{k}") for k in range(NUM_LIMBS)]
        for k in range(NUM_LIMBS):
            if k == 0:
                m.d.comb += tr[0].eq(sr_reg[0] + qp977)
            elif k == 2:
                m.d.comb += tr[2].eq(sr_reg[2] + qp)
            elif k == 15:
                m.d.comb += tr[15].eq(sr_reg[15][:16] + (fold_odd << 16))
            else:
                m.d.comb += tr[k].eq(sr_reg[k])

        ur = [am.Signal(am.signed(20), name=f"ur_{k}") for k in range(NUM_LIMBS)]
        m.d.comb += ur[0].eq(tr[0][:16])
        for k in range(1, NUM_LIMBS - 1):
            m.d.comb += ur[k].eq(tr[k][:16] + tr[k - 1][16:].as_signed())
        m.d.comb += ur[15].eq(tr[15] + tr[14][16:].as_signed())

        # Limb-serial shift-register canonicalizer (single-adder / 3:2 CSA datapaths)
        def csa3_signed(a, b, c, width: int, prefix: str) -> am.Signal:
            ax = am.Signal(am.signed(width), name=f"{prefix}_ax")
            bx = am.Signal(am.signed(width), name=f"{prefix}_bx")
            cx = am.Signal(am.signed(width), name=f"{prefix}_cx")
            csa_s = am.Signal(width, name=f"{prefix}_csas")
            csa_c = am.Signal(width, name=f"{prefix}_csac")
            out = am.Signal(am.signed(width), name=f"{prefix}_out")
            xu, yu, zu = ax.as_unsigned(), bx.as_unsigned(), cx.as_unsigned()
            m.d.comb += [
                ax.eq(a),
                bx.eq(b),
                cx.eq(c),
                csa_s.eq(xu ^ yu ^ zu),
                csa_c.eq((((xu & yu) | (yu & zu) | (xu & zu)) << 1)[:width]),
                out.eq((csa_s + csa_c)[:width].as_signed()),
            ]
            return out

        s_f = am.Signal(am.signed(20))
        v_ext = am.Signal(am.signed(20))
        c_ext = am.Signal(am.signed(20))
        v_inv = am.Signal(20)
        v0_sum21 = am.Signal(21)
        s_v0 = am.Signal(am.signed(20))
        fold_term = am.Signal(am.signed(13))
        adj_term = am.Signal(am.signed(13))

        m.d.comb += [
            s_f.eq(f[0] + carry),
            v_ext.eq(v[0]),
            c_ext.eq(carry),
            v_inv.eq(am.Mux(f_neg, ~v_ext.as_unsigned(), v_ext.as_unsigned())),
            v0_sum21.eq(am.Cat(f_neg, c_ext.as_unsigned()) + am.Cat(f_neg, v_inv)),
            s_v0.eq(v0_sum21[1:21].as_signed()),
            fold_term.eq(
                am.Mux(
                    limb_idx == 0,
                    top_c_977,
                    am.Mux(limb_idx == 2, top_c, 0),
                )
            ),
            adj_term.eq(
                am.Mux(
                    final_c >= 0,
                    am.Mux(limb_idx == 0, 977, am.Mux(limb_idx == 2, 1, 0)),
                    am.Mux(limb_idx == 0, -977, am.Mux(limb_idx == 2, -1, 0)),
                )
            ),
        ]
        s_v1 = csa3_signed(out_limbs[0], fold_term, carry, 21, "sv1")
        s_fin = csa3_signed(out_limbs[0], adj_term, carry, 20, "sfin")

        m.d.sync += self.done.eq(0)

        with m.FSM(init="IDLE") as fsm:
            m.d.comb += self.busy.eq(~fsm.ongoing("IDLE"))

            with m.State("IDLE"):
                with m.If(self.start):
                    for k in range(NUM_LIMBS):
                        m.d.sync += [
                            f[k].eq(p_limbs[k]),
                            g[k].eq(self.a_in.word_select(k, 16)),
                            v[k].eq(0),
                            r[k].eq(1 if k == 0 else 0),
                            swap_r[k].eq(self.a_in[0]),
                            g_odd_r[k].eq(self.a_in[0]),
                        ]
                    m.d.sync += [
                        delta.eq(1),
                        delta_pos.eq(1),
                        step_cnt.eq(0),
                        cyc_cnt.eq(1),
                        fault_latched.eq(self.fault_inject),
                    ]
                    m.next = "STEP_A"

            with m.State("STEP_A"):
                m.d.sync += [
                    cyc_cnt.eq(cyc_cnt + 1),
                    delta.eq(delta_next),
                    delta_pos.eq(delta_next > 0),
                ]
                for k in range(NUM_LIMBS):
                    with m.If(swap_r[k]):
                        m.d.sync += [
                            f[k].eq(g[k]),
                            v[k].eq(r[k]),
                            tg_reg[k].eq(g[k] - f[k]),
                            sr_reg[k].eq(r[k] - v[k]),
                        ]
                    with m.Elif(g_odd_r[k]):
                        m.d.sync += [
                            tg_reg[k].eq(g[k] + f[k]),
                            sr_reg[k].eq(r[k] + v[k]),
                        ]
                    with m.Else():
                        m.d.sync += [
                            tg_reg[k].eq(g[k]),
                            sr_reg[k].eq(r[k]),
                        ]
                m.next = "STEP_B"

            with m.State("STEP_B"):
                g_odd_next = tg_reg[0][1]
                swap_next = delta_pos & g_odd_next
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                for k in range(NUM_LIMBS - 1):
                    m.d.sync += [
                        g[k].eq((ug[k] >> 1) + (ug[k + 1][0] << 15)),
                        r[k].eq((ur[k] >> 1) + (ur[k + 1][0] << 15)),
                    ]
                m.d.sync += [
                    g[15].eq(ug[15] >> 1),
                    r[15].eq(ur[15] >> 1),
                ]
                for k in range(NUM_LIMBS):
                    m.d.sync += [
                        swap_r[k].eq(swap_next),
                        g_odd_r[k].eq(g_odd_next),
                    ]
                with m.If(step_cnt == (DIVSTEPS_COUNT - 1)):
                    m.d.sync += [
                        limb_idx.eq(0),
                        carry.eq(0),
                    ]
                    m.next = "PASS_F"
                with m.Else():
                    m.d.sync += step_cnt.eq(step_cnt + 1)
                    m.next = "STEP_A"

            with m.State("PASS_F"):
                m.d.sync += [
                    cyc_cnt.eq(cyc_cnt + 1),
                    carry.eq(s_f[16:].as_signed()),
                ]
                for k in range(NUM_LIMBS - 1):
                    m.d.sync += f[k].eq(f[k + 1])
                m.d.sync += f[15].eq(f[0])

                with m.If(limb_idx == (NUM_LIMBS - 1)):
                    m.d.sync += [
                        f_neg.eq(s_f[16:].as_signed() < 0),
                        limb_idx.eq(0),
                        carry.eq(0),
                    ]
                    m.next = "PASS_V0"
                with m.Else():
                    m.d.sync += limb_idx.eq(limb_idx + 1)

            with m.State("PASS_V0"):
                m.d.sync += [
                    cyc_cnt.eq(cyc_cnt + 1),
                    carry.eq(s_v0[16:].as_signed()),
                ]
                for k in range(NUM_LIMBS - 1):
                    m.d.sync += [
                        v[k].eq(v[k + 1]),
                        out_limbs[k].eq(out_limbs[k + 1]),
                    ]
                m.d.sync += [
                    v[15].eq(v[0]),
                    out_limbs[15].eq(s_v0[:16]),
                ]

                with m.If(limb_idx == (NUM_LIMBS - 1)):
                    top_c_next = s_v0[16:].as_signed()
                    m.d.sync += [
                        top_c.eq(top_c_next),
                        top_c_977.eq(qp977_lut[(top_c_next + 4)[:3]]),
                        limb_idx.eq(0),
                        carry.eq(0),
                    ]
                    m.next = "PASS_V1"
                with m.Else():
                    m.d.sync += limb_idx.eq(limb_idx + 1)

            with m.State("PASS_V1"):
                m.d.sync += [
                    cyc_cnt.eq(cyc_cnt + 1),
                    carry.eq(s_v1[16:].as_signed()),
                ]
                for k in range(NUM_LIMBS - 1):
                    m.d.sync += out_limbs[k].eq(out_limbs[k + 1])
                m.d.sync += out_limbs[15].eq(s_v1[:16])

                with m.If(limb_idx == (NUM_LIMBS - 1)):
                    m.d.sync += [
                        final_c.eq(s_v1[16:].as_signed()),
                        limb_idx.eq(0),
                        carry.eq(0),
                    ]
                    m.next = "PASS_FINAL"
                with m.Else():
                    m.d.sync += limb_idx.eq(limb_idx + 1)

            with m.State("PASS_FINAL"):
                m.d.sync += [
                    cyc_cnt.eq(cyc_cnt + 1),
                    carry.eq(s_fin[16:].as_signed()),
                ]
                for k in range(NUM_LIMBS - 1):
                    m.d.sync += [
                        out_limbs[k].eq(out_limbs[k + 1]),
                        trial_limbs[k].eq(trial_limbs[k + 1]),
                    ]
                m.d.sync += [
                    out_limbs[15].eq(out_limbs[0]),
                    trial_limbs[15].eq(s_fin[:16]),
                ]

                with m.If(limb_idx == (NUM_LIMBS - 1)):
                    m.d.sync += sel_trial_reg.eq((final_c != 0) | (s_fin[16:].as_signed() == 1))
                    m.next = "PASS_FINAL_SEL"
                with m.Else():
                    m.d.sync += limb_idx.eq(limb_idx + 1)

            with m.State("PASS_FINAL_SEL"):
                trial_cat = am.Cat(*trial_limbs)
                out_cat = am.Cat(*out_limbs)
                raw_out = am.Mux(sel_trial_reg, trial_cat, out_cat)
                m.d.sync += [
                    self.inv_out.eq(raw_out ^ fault_latched),
                    self.done.eq(1),
                    self.cycles_taken.eq(cyc_cnt),
                ]
                m.next = "IDLE"

        return m
