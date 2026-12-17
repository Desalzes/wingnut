# SPDX-License-Identifier: Apache-2.0 AND SHL-2.1
"""CAP-005 Baseline Submission: Verified 1-Cycle EBR Read + 2-Slot Credit Skid Controller.

Contributor & AI-Agent Goal:
  Edit ONLY `formal_capsules/CAP-005/submission_amaranth.py` (`<= 250` LOC, AST-sandboxed Amaranth)
  to minimize Lattice ECP5 silicon cost `LUT4 + 2 * TRELLIS_FF` (`champion_score = 119.0`,
  from `57 LUT4 + 2 * 31 TRELLIS_FF` on pinned `oss-cad-suite 2026-12-16`) while passing 100% of the locked `SkidFormalHarness`
  unbounded temporal k-induction invariants (2-credit conservation, zero skid overflow,
  zero credit-leak deadlock, `II=1` readiness, and two-packet symbolic FIFO ordering!).

Hint for agents: Notice `credits` is currently stored as a redundant 2-bit flip-flop register
even though `credits == 2 - fifo_count - pipe_valid`! Can you derive `credits` combinationally
or compress the skid pointer/count encoding without breaking 1-step k-induction or FIFO order?
"""

from __future__ import annotations

from typing import Any

from amaranth import Elaboratable, Module, Mux, Signal


class SubmissionSkidController(Elaboratable):
    def __init__(self, width: int = 8) -> None:
        self.width = width
        self.up_valid = Signal()
        self.up_ready = Signal()
        self.up_data = Signal(width)

        self.dn_valid = Signal()
        self.dn_ready = Signal()
        self.dn_data = Signal(width)

        self.pipe_valid = Signal(init=0)
        self.fifo_count = Signal(range(3), init=0)
        self.credits = Signal(range(3), init=2)
        self.overflow_err = Signal(init=0)

    def elaborate(self, platform: Any) -> Module:
        m = Module()

        pipe_data = Signal(self.width)
        slot0 = Signal(self.width)
        slot1 = Signal(self.width)
        rptr = Signal(1, init=0)
        wptr = Signal(1, init=0)

        fifo_head = Signal(self.width)
        m.d.comb += fifo_head.eq(Mux(rptr, slot1, slot0))

        with m.If(self.fifo_count != 0):
            m.d.comb += [
                self.dn_valid.eq(1),
                self.dn_data.eq(fifo_head),
            ]
        with m.Else():
            m.d.comb += [
                self.dn_valid.eq(self.pipe_valid),
                self.dn_data.eq(pipe_data),
            ]

        dn_fire = Signal()
        up_fire = Signal()
        m.d.comb += [
            dn_fire.eq(self.dn_valid & self.dn_ready),
            self.up_ready.eq(self.credits > 0),
            up_fire.eq(self.up_valid & self.up_ready),
        ]

        m.d.sync += self.pipe_valid.eq(up_fire)
        with m.If(up_fire):
            m.d.sync += pipe_data.eq(self.up_data)

        bypass_direct = Signal()
        push_skid = Signal()
        pop_skid = Signal()
        m.d.comb += [
            bypass_direct.eq((self.fifo_count == 0) & self.pipe_valid & self.dn_ready),
            push_skid.eq(self.pipe_valid & ~bypass_direct),
            pop_skid.eq((self.fifo_count != 0) & self.dn_ready),
            self.overflow_err.eq(push_skid & (self.fifo_count == 2) & ~pop_skid),
        ]

        with m.If(push_skid & ~self.overflow_err):
            with m.If(wptr == 0):
                m.d.sync += slot0.eq(pipe_data)
            with m.Else():
                m.d.sync += slot1.eq(pipe_data)
            m.d.sync += wptr.eq(~wptr)

        with m.If(pop_skid):
            m.d.sync += rptr.eq(~rptr)

        with m.If(push_skid & ~pop_skid & ~self.overflow_err):
            m.d.sync += self.fifo_count.eq(self.fifo_count + 1)
        with m.Elif(~push_skid & pop_skid):
            m.d.sync += self.fifo_count.eq(self.fifo_count - 1)

        with m.If(up_fire & ~dn_fire):
            m.d.sync += self.credits.eq(self.credits - 1)
        with m.Elif(~up_fire & dn_fire):
            m.d.sync += self.credits.eq(self.credits + 1)

        return m
