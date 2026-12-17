"""Track 3 EXP-003 / H3.1 Montgomery batch-inversion ring + Bernstein-Yang divsteps.

Streams ``B`` 256-bit elements stored in dual-port EBR memories (``dx_mem``,
``pref_mem``, ``inv_mem``) at ``II=1`` through a single 92-DSP
``FeMul256Karatsuba92`` pipeline using ``K=32`` strided prefix/suffix lanes
plus a 5-level binary reduction tree, while offloading the root modular
inversion to a 0-DSP ``Divsteps256`` unit.
"""

from __future__ import annotations

from typing import List, Tuple

import amaranth as am
from amaranth.lib.memory import Memory

from rtl.track3.divsteps256 import Divsteps256
from rtl.track3.fe_mul256 import FeMul256Karatsuba92

TAG_NONE = 0
TAG_PREF = 1
TAG_INV = 2
TAG_ROOT = 3

SRC_PREF_DX = 0
SRC_LEFT_PREF = 1
SRC_INVP_PREF = 2
SRC_INVP_PREFL = 3
SRC_INV_PREF = 4
SRC_INV_DX = 5


def _tree_level_specs(batch_size: int, lanes: int) -> List[Tuple[int, int, int]]:
    """Return ``[(base_in, base_out, pair_count), ...]`` for the lane reduction tree."""
    m = batch_size // lanes
    specs: List[Tuple[int, int, int]] = []
    cur_in = (m - 1) * lanes
    cur_out = batch_size
    count = lanes // 2
    while count >= 1:
        specs.append((cur_in, cur_out, count))
        cur_in = cur_out
        cur_out = cur_out + count
        count //= 2
    return specs


class MontgomeryBatchInvRing(am.Elaboratable):
    """Pipelined EBR-backed Montgomery simultaneous batch inverter over secp256k1."""

    def __init__(
        self,
        batch_size: int = 256,
        lanes: int = 32,
        use_ecp5_prim: bool = False,
    ) -> None:
        if batch_size < 2 * lanes or (batch_size & (batch_size - 1)) != 0:
            raise ValueError(f"batch_size must be a power of 2 >= {2 * lanes}, got {batch_size}")
        if (lanes & (lanes - 1)) != 0 or lanes < FeMul256Karatsuba92.LATENCY + 2:
            raise ValueError(
                f"lanes must be a power of 2 >= {FeMul256Karatsuba92.LATENCY + 2}, got {lanes}"
            )

        self.batch_size = batch_size
        self.lanes = lanes
        self.use_ecp5_prim = use_ecp5_prim

        addr_bits = (batch_size - 1).bit_length()
        self.wr_en = am.Signal()
        self.wr_addr = am.Signal(addr_bits)
        self.wr_data = am.Signal(256)

        self.start = am.Signal()
        self.fault_inject = am.Signal()
        self.busy = am.Signal()
        self.done = am.Signal()

        self.rd_addr = am.Signal(addr_bits)
        self.rd_data = am.Signal(256)

        self.total_cycles = am.Signal(32)
        self.mul_issue_count = am.Signal(32)
        self.divsteps_cycles = am.Signal(32)

    def elaborate(self, platform) -> am.Module:
        m = am.Module()
        B = self.batch_size
        L = self.lanes
        M = B // L
        mem_depth = B + 2 * L
        mem_abits = (mem_depth - 1).bit_length()
        lane_bits = (L - 1).bit_length()
        step_bits = max(1, (M - 1).bit_length())
        tree_specs = _tree_level_specs(B, L)
        num_lvls = len(tree_specs)
        lvl_bits = max(1, (num_lvls - 1).bit_length())

        mul = m.submodules.mul = FeMul256Karatsuba92(use_ecp5_prim=self.use_ecp5_prim)
        inv = m.submodules.inv = Divsteps256()

        dx_mem = m.submodules.dx_mem = Memory(shape=256, depth=B, init=[])
        pref_mem = m.submodules.pref_mem = Memory(shape=256, depth=mem_depth, init=[])
        inv_mem = m.submodules.inv_mem = Memory(shape=256, depth=mem_depth, init=[])

        dx_wp = dx_mem.write_port()
        dx_rp = dx_mem.read_port()
        pref_wp = pref_mem.write_port()
        pref_rp = pref_mem.read_port()
        inv_wp = inv_mem.write_port()
        inv_rp = inv_mem.read_port()

        m.d.comb += self.rd_data.eq(inv_rp.data)

        # Writeback metadata pipeline aligned with FeMul256Karatsuba92 latency
        lat = FeMul256Karatsuba92.LATENCY
        wb_tag_pipe = [am.Signal(2, name=f"wb_tag_{k}") for k in range(lat + 1)]
        wb_addr_pipe = [am.Signal(mem_abits, name=f"wb_addr_{k}") for k in range(lat + 1)]
        for k in range(1, lat + 1):
            m.d.sync += [
                wb_tag_pipe[k].eq(wb_tag_pipe[k - 1]),
                wb_addr_pipe[k].eq(wb_addr_pipe[k - 1]),
            ]

        # Pipeline issue staging (1 cycle after EBR address launch)
        issue_valid = am.Signal()
        issue_src = am.Signal(3)
        issue_tag = am.Signal(2)
        issue_dst = am.Signal(mem_abits)

        left_buf = am.Signal(256)
        pref_l_buf = am.Signal(256)
        inv_p_buf = am.Signal(256)
        root_reg = am.Signal(256)
        fault_latched = am.Signal()
        cyc_cnt = am.Signal(32)
        inflight = am.Signal(6)

        step_idx = am.Signal(step_bits)
        lane_idx = am.Signal(lane_bits)
        lvl_idx = am.Signal(lvl_bits)
        pair_idx = am.Signal(lane_bits)
        sub_cyc = am.Signal(2)
        pass_b = am.Signal()
        copy_pending = am.Signal()
        copy_dst = am.Signal(mem_abits)

        lvl_base_in = am.Array([am.Const(s[0], mem_abits) for s in tree_specs])[lvl_idx]
        lvl_base_out = am.Array([am.Const(s[1], mem_abits) for s in tree_specs])[lvl_idx]
        lvl_count = am.Array([am.Const(s[2], lane_bits + 1) for s in tree_specs])[lvl_idx]

        # Multiplier operand source mux (reads EBR outputs 1 cycle after addr)
        mul_a = am.Signal(256)
        mul_b = am.Signal(256)
        with m.Switch(issue_src):
            with m.Case(SRC_PREF_DX):
                m.d.comb += [mul_a.eq(pref_rp.data), mul_b.eq(dx_rp.data)]
            with m.Case(SRC_LEFT_PREF):
                m.d.comb += [mul_a.eq(left_buf), mul_b.eq(pref_rp.data)]
            with m.Case(SRC_INVP_PREF):
                m.d.comb += [mul_a.eq(inv_p_buf), mul_b.eq(pref_rp.data)]
            with m.Case(SRC_INVP_PREFL):
                m.d.comb += [mul_a.eq(inv_p_buf), mul_b.eq(pref_l_buf)]
            with m.Case(SRC_INV_PREF):
                m.d.comb += [mul_a.eq(inv_rp.data), mul_b.eq(pref_rp.data)]
            with m.Case(SRC_INV_DX):
                m.d.comb += [mul_a.eq(inv_rp.data), mul_b.eq(dx_rp.data)]
            with m.Default():
                m.d.comb += [mul_a.eq(0), mul_b.eq(0)]

        m.d.comb += [
            mul.in_valid.eq(issue_valid),
            mul.a_in.eq(mul_a),
            mul.b_in.eq(mul_b),
            mul.fault_inject.eq(0),
            wb_tag_pipe[0].eq(am.Mux(issue_valid, issue_tag, TAG_NONE)),
            wb_addr_pipe[0].eq(issue_dst),
        ]

        # Defaults for synchronous signals
        m.d.sync += [
            issue_valid.eq(0),
            inv.start.eq(0),
            self.done.eq(0),
            copy_pending.eq(0),
        ]

        # Track inflight count cleanly
        m.d.sync += inflight.eq(inflight + issue_valid - mul.out_valid)
        with m.If(issue_valid):
            m.d.sync += self.mul_issue_count.eq(self.mul_issue_count + 1)

        # FSM read addresses default to external / idle
        fsm_dx_raddr = am.Signal(B.bit_length() - 1)
        fsm_pref_raddr = am.Signal(mem_abits)
        fsm_inv_raddr = am.Signal(mem_abits)
        m.d.comb += [
            dx_rp.addr.eq(fsm_dx_raddr),
            pref_rp.addr.eq(fsm_pref_raddr),
            inv_rp.addr.eq(am.Mux(self.busy, fsm_inv_raddr, self.rd_addr)),
        ]

        # Writeback arbitration (root_inv_write and copy_step0 never overlap mul.out_valid)
        root_write = am.Signal()
        wb_is_pref = mul.out_valid & (
            (wb_tag_pipe[lat] == TAG_PREF) | (wb_tag_pipe[lat] == TAG_ROOT)
        )
        wb_is_inv = mul.out_valid & (wb_tag_pipe[lat] == TAG_INV)
        wb_is_root = mul.out_valid & (wb_tag_pipe[lat] == TAG_ROOT)
        with m.If(wb_is_root):
            m.d.sync += root_reg.eq(mul.p_out)

        m.d.comb += [
            dx_wp.addr.eq(self.wr_addr),
            dx_wp.data.eq(self.wr_data),
            dx_wp.en.eq((~self.busy) & self.wr_en),
            pref_wp.addr.eq(am.Mux(self.busy, wb_addr_pipe[lat], self.wr_addr)),
            pref_wp.data.eq(am.Mux(self.busy, mul.p_out, self.wr_data)),
            pref_wp.en.eq(
                am.Mux(
                    self.busy,
                    wb_is_pref,
                    self.wr_en & (self.wr_addr < L),
                )
            ),
            inv_wp.addr.eq(
                am.Mux(
                    root_write,
                    B + 30,
                    am.Mux(copy_pending, copy_dst, wb_addr_pipe[lat]),
                )
            ),
            inv_wp.data.eq(
                am.Mux(
                    root_write,
                    inv.inv_out,
                    am.Mux(copy_pending, inv_rp.data, mul.p_out),
                )
            ),
            inv_wp.en.eq(root_write | copy_pending | wb_is_inv),
        ]

        with m.FSM(init="IDLE") as fsm:
            m.d.comb += self.busy.eq(~fsm.ongoing("IDLE"))

            with m.State("IDLE"):
                with m.If(self.start):
                    m.d.sync += [
                        step_idx.eq(1),
                        lane_idx.eq(0),
                        cyc_cnt.eq(1),
                        self.mul_issue_count.eq(0),
                        self.divsteps_cycles.eq(0),
                        fault_latched.eq(self.fault_inject),
                    ]
                    m.next = "PREFIX_LANES"

            with m.State("PREFIX_LANES"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                m.d.comb += [
                    fsm_pref_raddr.eq((step_idx - 1) * L + lane_idx),
                    fsm_dx_raddr.eq(step_idx * L + lane_idx),
                ]
                m.d.sync += [
                    issue_valid.eq(1),
                    issue_src.eq(SRC_PREF_DX),
                    issue_tag.eq(TAG_PREF),
                    issue_dst.eq(step_idx * L + lane_idx),
                ]
                with m.If(lane_idx == (L - 1)):
                    m.d.sync += lane_idx.eq(0)
                    with m.If(step_idx == (M - 1)):
                        m.next = "PREFIX_LANES_DRAIN"
                    with m.Else():
                        m.d.sync += step_idx.eq(step_idx + 1)
                with m.Else():
                    m.d.sync += lane_idx.eq(lane_idx + 1)

            with m.State("PREFIX_LANES_DRAIN"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                with m.If((inflight == 0) & (~issue_valid)):
                    m.d.sync += [
                        lvl_idx.eq(0),
                        pair_idx.eq(0),
                        sub_cyc.eq(0),
                    ]
                    m.next = "PREFIX_TREE"

            with m.State("PREFIX_TREE"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                with m.If(sub_cyc == 0):
                    m.d.comb += fsm_pref_raddr.eq(lvl_base_in + (pair_idx << 1))
                    m.d.sync += sub_cyc.eq(1)
                with m.Elif(sub_cyc == 1):
                    m.d.sync += left_buf.eq(pref_rp.data)
                    m.d.comb += fsm_pref_raddr.eq(lvl_base_in + (pair_idx << 1) + 1)
                    m.d.sync += [
                        issue_valid.eq(1),
                        issue_src.eq(SRC_LEFT_PREF),
                        issue_tag.eq(am.Mux(lvl_idx == (num_lvls - 1), TAG_ROOT, TAG_PREF)),
                        issue_dst.eq(lvl_base_out + pair_idx),
                        sub_cyc.eq(0),
                    ]
                    with m.If(pair_idx == (lvl_count - 1)):
                        m.d.sync += pair_idx.eq(0)
                        m.next = "PREFIX_TREE_DRAIN"
                    with m.Else():
                        m.d.sync += pair_idx.eq(pair_idx + 1)

            with m.State("PREFIX_TREE_DRAIN"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                with m.If((inflight == 0) & (~issue_valid)):
                    with m.If(lvl_idx == (num_lvls - 1)):
                        m.d.sync += [
                            inv.a_in.eq(root_reg),
                            inv.fault_inject.eq(fault_latched),
                            inv.start.eq(1),
                        ]
                        m.next = "ROOT_INV"
                    with m.Else():
                        m.d.sync += [
                            lvl_idx.eq(lvl_idx + 1),
                            pair_idx.eq(0),
                            sub_cyc.eq(0),
                        ]
                        m.next = "PREFIX_TREE"

            with m.State("ROOT_INV"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                with m.If(inv.done):
                    m.d.comb += root_write.eq(1)
                    m.d.sync += [
                        self.divsteps_cycles.eq(inv.cycles_taken),
                        lvl_idx.eq(num_lvls - 1),
                        pair_idx.eq(0),
                        sub_cyc.eq(0),
                    ]
                    m.next = "SUFFIX_TREE"

            with m.State("SUFFIX_TREE"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                left_dst = am.Mux(lvl_idx == 0, B + L + (pair_idx << 1), lvl_base_in + (pair_idx << 1))
                right_dst = am.Mux(
                    lvl_idx == 0, B + L + (pair_idx << 1) + 1, lvl_base_in + (pair_idx << 1) + 1
                )
                with m.If(sub_cyc == 0):
                    m.d.comb += [
                        fsm_inv_raddr.eq(lvl_base_out + pair_idx),
                        fsm_pref_raddr.eq(lvl_base_in + (pair_idx << 1)),
                    ]
                    m.d.sync += sub_cyc.eq(1)
                with m.Elif(sub_cyc == 1):
                    m.d.sync += [
                        inv_p_buf.eq(inv_rp.data),
                        pref_l_buf.eq(pref_rp.data),
                    ]
                    m.d.comb += fsm_pref_raddr.eq(lvl_base_in + (pair_idx << 1) + 1)
                    m.d.sync += [
                        issue_valid.eq(1),
                        issue_src.eq(SRC_INVP_PREF),
                        issue_tag.eq(TAG_INV),
                        issue_dst.eq(left_dst),
                        sub_cyc.eq(2),
                    ]
                with m.Elif(sub_cyc == 2):
                    m.d.sync += [
                        issue_valid.eq(1),
                        issue_src.eq(SRC_INVP_PREFL),
                        issue_tag.eq(TAG_INV),
                        issue_dst.eq(right_dst),
                        sub_cyc.eq(0),
                    ]
                    with m.If(pair_idx == (lvl_count - 1)):
                        m.d.sync += pair_idx.eq(0)
                        m.next = "SUFFIX_TREE_DRAIN"
                    with m.Else():
                        m.d.sync += pair_idx.eq(pair_idx + 1)

            with m.State("SUFFIX_TREE_DRAIN"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                with m.If((inflight == 0) & (~issue_valid)):
                    with m.If(lvl_idx == 0):
                        m.d.sync += [
                            step_idx.eq(M - 1),
                            lane_idx.eq(0),
                            pass_b.eq(0),
                        ]
                        m.next = "SUFFIX_LANES"
                    with m.Else():
                        m.d.sync += [
                            lvl_idx.eq(lvl_idx - 1),
                            pair_idx.eq(0),
                            sub_cyc.eq(0),
                        ]
                        m.next = "SUFFIX_TREE"

            with m.State("SUFFIX_LANES"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                m.d.comb += [
                    fsm_inv_raddr.eq(B + L + lane_idx),
                    fsm_pref_raddr.eq((step_idx - 1) * L + lane_idx),
                    fsm_dx_raddr.eq(step_idx * L + lane_idx),
                ]
                with m.If(~pass_b):
                    m.d.sync += [
                        issue_valid.eq(1),
                        issue_src.eq(SRC_INV_PREF),
                        issue_tag.eq(TAG_INV),
                        issue_dst.eq(step_idx * L + lane_idx),
                    ]
                    with m.If(lane_idx == (L - 1)):
                        m.d.sync += [lane_idx.eq(0), pass_b.eq(1)]
                    with m.Else():
                        m.d.sync += lane_idx.eq(lane_idx + 1)
                with m.Else():
                    m.d.sync += [
                        issue_valid.eq(1),
                        issue_src.eq(SRC_INV_DX),
                        issue_tag.eq(TAG_INV),
                        issue_dst.eq(B + L + lane_idx),
                    ]
                    with m.If(lane_idx == (L - 1)):
                        m.d.sync += [lane_idx.eq(0), pass_b.eq(0)]
                        with m.If(step_idx == 1):
                            m.next = "SUFFIX_LANES_DRAIN"
                        with m.Else():
                            m.d.sync += step_idx.eq(step_idx - 1)
                    with m.Else():
                        m.d.sync += lane_idx.eq(lane_idx + 1)

            with m.State("SUFFIX_LANES_DRAIN"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                with m.If((inflight == 0) & (~issue_valid)):
                    m.d.sync += lane_idx.eq(0)
                    m.next = "COPY_STEP0"

            with m.State("COPY_STEP0"):
                m.d.sync += cyc_cnt.eq(cyc_cnt + 1)
                m.d.comb += fsm_inv_raddr.eq(B + L + lane_idx)
                m.d.sync += [
                    copy_pending.eq(1),
                    copy_dst.eq(lane_idx),
                ]
                with m.If(lane_idx == (L - 1)):
                    m.next = "FINISH"
                with m.Else():
                    m.d.sync += lane_idx.eq(lane_idx + 1)

            with m.State("FINISH"):
                m.d.sync += [
                    self.total_cycles.eq(cyc_cnt),
                    self.done.eq(1),
                ]
                m.next = "IDLE"

        return m
