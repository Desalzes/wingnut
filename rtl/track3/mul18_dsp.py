"""Pipelined 18x18 signed multiplier wrapper targeting Lattice ECP5 MULT18X18D."""

from __future__ import annotations

import amaranth as am


class Mul18Pipelined(am.Elaboratable):
    """Three-cycle pipelined signed 18x18 -> 36-bit multiplier.

    When ``use_ecp5_prim`` is False (simulation and generic elaboration), emits a
    three-stage synchronous Amaranth pipeline matching Lattice ECP5 ``MULT18X18D``
    with Input, Pipeline, and Output registers enabled (``LATENCY = 3`` cycles).
    When ``use_ecp5_prim`` is True, instantiates ``MULT18X18D`` directly so Yosys
    packs all three internal DSP register stages without consuming fabric FFs.
    """

    LATENCY = 3

    def __init__(self, use_ecp5_prim: bool = False) -> None:
        self.use_ecp5_prim = use_ecp5_prim
        self.a = am.Signal(am.signed(18))
        self.b = am.Signal(am.signed(18))
        self.p = am.Signal(am.signed(36))

    def elaborate(self, platform) -> am.Module:
        m = am.Module()
        if not self.use_ecp5_prim:
            a_r = am.Signal(am.signed(18))
            b_r = am.Signal(am.signed(18))
            prod_r = am.Signal(am.signed(36))
            p_r = am.Signal(am.signed(36))
            m.d.sync += [
                a_r.eq(self.a),
                b_r.eq(self.b),
                prod_r.eq(a_r * b_r),
                p_r.eq(prod_r),
            ]
            m.d.comb += self.p.eq(p_r)
            return m

        kw = {}
        for i in range(18):
            kw[f"i_A{i}"] = self.a[i]
            kw[f"i_B{i}"] = self.b[i]
            kw[f"i_C{i}"] = am.Const(0)
        for i in range(36):
            kw[f"o_P{i}"] = self.p[i]

        m.submodules.dsp = am.Instance(
            "MULT18X18D",
            p_REG_INPUTA_CLK="CLK0",
            p_REG_INPUTA_CE="CE0",
            p_REG_INPUTA_RST="RST0",
            p_REG_INPUTB_CLK="CLK0",
            p_REG_INPUTB_CE="CE0",
            p_REG_INPUTB_RST="RST0",
            p_REG_INPUTC_CLK="NONE",
            p_REG_PIPELINE_CLK="CLK0",
            p_REG_PIPELINE_CE="CE0",
            p_REG_PIPELINE_RST="RST0",
            p_REG_OUTPUT_CLK="CLK0",
            p_REG_OUTPUT_CE="CE0",
            p_REG_OUTPUT_RST="RST0",
            p_RESETMODE="SYNC",
            p_GSR="ENABLED",
            i_SIGNEDA=am.Const(1),
            i_SIGNEDB=am.Const(1),
            i_SOURCEA=am.Const(0),
            i_SOURCEB=am.Const(0),
            i_CLK0=am.ClockSignal(),
            i_CE0=am.Const(1),
            i_RST0=am.ResetSignal(),
            **kw,
        )
        return m
