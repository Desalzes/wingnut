"""32-bit streaming synthesis wrapper (StreamShell32) for Track 3 RTL cores.

Connects 256-bit operands and outputs through 8-beat 32-bit word registers so
every core fits comfortably within Lattice LFE5U-85F CABGA381 user I/O counts
(~116 total pins) without trimming any datapath logic during synthesis.
"""

from __future__ import annotations

import amaranth as am

from rtl.track3.cios_montgomery256 import CiosMontgomeryMul256
from rtl.track3.divsteps256 import Divsteps256
from rtl.track3.fe_mul256 import FeMul256Karatsuba92
from rtl.track3.montgomery_batch_ring import MontgomeryBatchInvRing

CMD_LOAD_A = 0
CMD_LOAD_B = 1
CMD_WRITE_RING = 2
CMD_START = 3
CMD_READ_RING = 4
CMD_STREAM_OUT = 5


class StreamShell32(am.Elaboratable):
    """32-bit word-serial command/stream shell around a Track 3 256-bit core."""

    TARGETS = (
        "divsteps256",
        "cios_montgomery256",
        "fe_mul256",
        "montgomery_batch_ring",
    )

    def __init__(
        self,
        target: str,
        use_ecp5_prim: bool = False,
        batch_size: int = 256,
    ) -> None:
        if target not in self.TARGETS:
            raise ValueError(f"Unknown target {target!r}; expected one of {self.TARGETS}")
        self.target = target
        self.use_ecp5_prim = use_ecp5_prim
        self.batch_size = batch_size

        self.in_valid = am.Signal()
        self.in_ready = am.Signal()
        self.in_data = am.Signal(32)
        self.in_addr = am.Signal(8)
        self.in_cmd = am.Signal(3)
        self.fault_inject = am.Signal()

        self.out_valid = am.Signal()
        self.out_ready = am.Signal()
        self.out_data = am.Signal(32)
        self.busy = am.Signal()
        self.done = am.Signal()
        self.perf_cycles = am.Signal(32)

    def elaborate(self, platform) -> am.Module:
        m = am.Module()

        a_words = am.Array([am.Signal(32, name=f"a_w_{k}") for k in range(8)])
        b_words = am.Array([am.Signal(32, name=f"b_w_{k}") for k in range(8)])
        out_words = am.Array([am.Signal(32, name=f"out_w_{k}") for k in range(8)])

        a_bus = am.Cat(*[a_words[k] for k in range(8)])
        b_bus = am.Cat(*[b_words[k] for k in range(8)])

        out_beat = am.Signal(3)
        streaming = am.Signal()
        rd_wait = am.Signal(2)
        core_busy = am.Signal()
        core_done = am.Signal()
        core_result = am.Signal(256)
        running_perf = am.Signal()

        if self.target == "divsteps256":
            core = m.submodules.core = Divsteps256()
            m.d.comb += [
                core.a_in.eq(a_bus),
                core.fault_inject.eq(self.fault_inject),
                core_busy.eq(core.busy),
                core_done.eq(core.done),
                core_result.eq(core.inv_out),
            ]
        elif self.target == "cios_montgomery256":
            core = m.submodules.core = CiosMontgomeryMul256(use_ecp5_prim=self.use_ecp5_prim)
            m.d.comb += [
                core.a_in.eq(a_bus),
                core.b_in.eq(b_bus),
                core.fault_inject.eq(self.fault_inject),
                core_busy.eq(core.busy),
                core_done.eq(core.done),
                core_result.eq(core.p_out),
            ]
        elif self.target == "fe_mul256":
            core = m.submodules.core = FeMul256Karatsuba92(use_ecp5_prim=self.use_ecp5_prim)
            m.d.comb += [
                core.a_in.eq(a_bus),
                core.b_in.eq(b_bus),
                core.fault_inject.eq(self.fault_inject),
                core_busy.eq(running_perf),
                core_done.eq(core.out_valid),
                core_result.eq(core.p_out),
            ]
        else:
            core = m.submodules.core = MontgomeryBatchInvRing(
                batch_size=self.batch_size, use_ecp5_prim=self.use_ecp5_prim
            )
            m.d.comb += [
                core.wr_data.eq(a_bus),
                core.fault_inject.eq(self.fault_inject),
                core_busy.eq(core.busy),
                core_done.eq(core.done),
                core_result.eq(core.rd_data),
            ]

        m.d.comb += [
            self.in_ready.eq(~core_busy & ~streaming & (rd_wait == 0)),
            self.busy.eq(core_busy | streaming | (rd_wait != 0)),
            self.out_valid.eq(streaming),
            self.out_data.eq(out_words[out_beat]),
        ]

        # Default pulse clearing
        m.d.sync += self.done.eq(0)
        if self.target == "fe_mul256":
            m.d.sync += core.in_valid.eq(0)
        else:
            m.d.sync += core.start.eq(0)
        if self.target == "montgomery_batch_ring":
            m.d.sync += core.wr_en.eq(0)

        with m.If(running_perf):
            m.d.sync += self.perf_cycles.eq(self.perf_cycles + 1)

        with m.If(core_done):
            m.d.sync += [
                running_perf.eq(0),
                self.done.eq(1),
            ]
            if self.target != "montgomery_batch_ring":
                for k in range(8):
                    m.d.sync += out_words[k].eq(core_result.word_select(k, 32))

        with m.If(rd_wait == 1):
            m.d.sync += rd_wait.eq(2)
        with m.Elif(rd_wait == 2):
            m.d.sync += rd_wait.eq(0)
            for k in range(8):
                m.d.sync += out_words[k].eq(core_result.word_select(k, 32))

        with m.If(streaming & self.out_ready):
            with m.If(out_beat == 7):
                m.d.sync += [streaming.eq(0), out_beat.eq(0)]
            with m.Else():
                m.d.sync += out_beat.eq(out_beat + 1)

        with m.If(self.in_valid & self.in_ready):
            with m.Switch(self.in_cmd):
                with m.Case(CMD_LOAD_A):
                    m.d.sync += a_words[self.in_addr[:3]].eq(self.in_data)
                with m.Case(CMD_LOAD_B):
                    m.d.sync += b_words[self.in_addr[:3]].eq(self.in_data)
                with m.Case(CMD_WRITE_RING):
                    if self.target == "montgomery_batch_ring":
                        m.d.sync += [
                            core.wr_en.eq(1),
                            core.wr_addr.eq(self.in_addr),
                        ]
                with m.Case(CMD_START):
                    m.d.sync += [
                        self.perf_cycles.eq(1),
                        running_perf.eq(1),
                    ]
                    if self.target == "fe_mul256":
                        m.d.sync += core.in_valid.eq(1)
                    else:
                        m.d.sync += core.start.eq(1)
                with m.Case(CMD_READ_RING):
                    if self.target == "montgomery_batch_ring":
                        m.d.sync += [
                            core.rd_addr.eq(self.in_addr),
                            rd_wait.eq(1),
                        ]
                with m.Case(CMD_STREAM_OUT):
                    m.d.sync += [
                        streaming.eq(1),
                        out_beat.eq(0),
                    ]

        return m
