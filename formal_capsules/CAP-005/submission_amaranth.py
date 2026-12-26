# SPDX-License-Identifier: Apache-2.0 AND SHL-2.1
"""Two-credit skid controller with one input register and one spill word.

A new word replaces the input register only on a handshake. If the previous
word is stalled, copy it to the spill register before accepting its successor.
A full controller permits no upstream transfer, even on a downstream pop.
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

        newest = Signal(self.width)
        older = Signal(self.width)
        occupied = Signal()
        full = Signal()
        accept = Signal()
        spill = Signal()

        # The two valid bits encode occupancy in thermometer code. The newest
        # word remains in its register during stalls, even after its pipe cycle.
        m.d.comb += [
            self.up_ready.eq(~full),
            accept.eq(self.up_valid & self.up_ready),
            self.dn_valid.eq(occupied),
            self.dn_data.eq(Mux(full, older, newest)),
            spill.eq(accept & occupied & ~self.dn_ready),
            self.overflow_err.eq(full & spill),
            self.credits.eq(2 - occupied - full),
            self.fifo_count.eq(occupied + full - self.pipe_valid),
        ]

        with m.If(accept):
            m.d.sync += newest.eq(self.up_data)
        with m.If(spill):
            m.d.sync += older.eq(newest)

        m.d.sync += [
            self.pipe_valid.eq(accept),
            occupied.eq(accept | full | (occupied & ~self.dn_ready)),
            full.eq(spill | (full & ~self.dn_ready)),
        ]
        return m
