"""Cycle-accurate Amaranth RTL simulation tests for Track 3 secp256k1 cores."""

from __future__ import annotations

import random
import unittest

try:
    from amaranth.sim import Simulator

    from rtl.track3.cios_montgomery256 import CiosMontgomeryMul256
    from rtl.track3.divsteps256 import Divsteps256
    from rtl.track3.fe_mul256 import FeMul256Karatsuba92
    from rtl.track3.montgomery_batch_ring import MontgomeryBatchInvRing
    from rtl.track3.stream_shell import (
        CMD_LOAD_A,
        CMD_LOAD_B,
        CMD_READ_RING,
        CMD_START,
        CMD_STREAM_OUT,
        CMD_WRITE_RING,
        StreamShell32,
    )

    AMARANTH_AVAILABLE = True
except ImportError:
    AMARANTH_AVAILABLE = False

from experiments.track3_math_accel.secp256k1_pipeline_model import (
    MONT_R2_MOD_P,
    SECP256K1_GX,
    SECP256K1_GY,
    SECP256K1_P,
    SECP256K1_P_C,
    bernstein_yang_divsteps_inv_mod_p,
    cios_montgomery_mul_256,
    fe_mul_pseudo_mersenne_limbs,
    montgomery_batch_invert,
)


def _run_sim(dut, testbench) -> None:
    sim = Simulator(dut)
    sim.add_clock(1e-8)
    sim.add_testbench(testbench)
    sim.run()


@unittest.skipUnless(AMARANTH_AVAILABLE, "amaranth not installed")
class TestTrack3Rtl(unittest.TestCase):
    def test_fe_mul256_karatsuba92_bit_exact_and_ii1_streaming(self) -> None:
        dut = FeMul256Karatsuba92(use_ecp5_prim=False)
        self.assertLessEqual(dut.LATENCY, 28)

        rng = random.Random(20261216)
        p = SECP256K1_P
        max_limbs = int("FFFF" * 16, 16)
        vectors = [
            (0, 0, 0),
            (1, 1, 0),
            (p - 1, 1, 0),
            (p - 1, p - 1, 0),
            (SECP256K1_P_C, SECP256K1_P_C, 0),
            (1 << 255, 1 << 255, 0),
            (max_limbs, max_limbs, 0),
            (max_limbs, p - 1, 0),
            (p, p, 0),
            (SECP256K1_GX, SECP256K1_GY, 0),
        ]
        vectors.extend((rng.randrange(0, p), rng.randrange(0, p), 0) for _ in range(100))
        vectors.append((SECP256K1_GX, SECP256K1_GY, 1))

        outputs = []

        async def tb(ctx) -> None:
            total = len(vectors)
            for cyc in range(total + dut.LATENCY + 4):
                if cyc < total:
                    a, b, f = vectors[cyc]
                    ctx.set(dut.in_valid, 1)
                    ctx.set(dut.a_in, a)
                    ctx.set(dut.b_in, b)
                    ctx.set(dut.fault_inject, f)
                else:
                    ctx.set(dut.in_valid, 0)
                    ctx.set(dut.fault_inject, 0)
                await ctx.tick()
                if ctx.get(dut.out_valid):
                    outputs.append(ctx.get(dut.p_out))

        _run_sim(dut, tb)
        self.assertEqual(len(outputs), len(vectors))
        for idx, ((a, b, f), got) in enumerate(zip(vectors, outputs)):
            ref, _ = fe_mul_pseudo_mersenne_limbs(a % p, b % p)
            self.assertEqual(ref, (a * b) % p)
            if f:
                self.assertNotEqual(got, ref, f"Fault injection failed at idx={idx}")
                self.assertEqual(got ^ 1, ref)
            else:
                self.assertEqual(got, ref, f"Mismatch at idx={idx}")

    def test_divsteps256_bit_exact_and_negative_control(self) -> None:
        dut = Divsteps256()
        rng = random.Random(20261217)
        p = SECP256K1_P
        cases = [
            1,
            2,
            3,
            p - 1,
            p - 2,
            1 << 255,
            SECP256K1_P_C,
            SECP256K1_GX,
            SECP256K1_GY,
        ] + [rng.randrange(1, p) for _ in range(20)]

        results = []

        async def tb(ctx) -> None:
            for a in cases:
                ctx.set(dut.a_in, a)
                ctx.set(dut.fault_inject, 0)
                ctx.set(dut.start, 1)
                await ctx.tick()
                ctx.set(dut.start, 0)
                for _ in range(1800):
                    await ctx.tick()
                    if ctx.get(dut.done):
                        break
                self.assertEqual(ctx.get(dut.done), 1)
                results.append((a, ctx.get(dut.inv_out), ctx.get(dut.cycles_taken)))

            # Negative control: fault_inject=1
            ctx.set(dut.a_in, SECP256K1_GX)
            ctx.set(dut.fault_inject, 1)
            ctx.set(dut.start, 1)
            await ctx.tick()
            ctx.set(dut.start, 0)
            for _ in range(1800):
                await ctx.tick()
                if ctx.get(dut.done):
                    break
            bad = ctx.get(dut.inv_out)
            exp_gx, _ = bernstein_yang_divsteps_inv_mod_p(SECP256K1_GX)
            self.assertNotEqual(bad, exp_gx)
            self.assertEqual(bad ^ 1, exp_gx)

        _run_sim(dut, tb)
        cycles_seen = {c for _, _, c in results}
        self.assertEqual(len(cycles_seen), 1, "Divsteps256 latency must be constant-time")
        self.assertGreater(next(iter(cycles_seen)), 742)
        for a, got, _ in results:
            exp, _ = bernstein_yang_divsteps_inv_mod_p(a)
            self.assertEqual(got, exp)
            self.assertEqual((got * a) % p, 1)

    def test_cios_montgomery256_bit_exact_and_negative_control(self) -> None:
        dut = CiosMontgomeryMul256(use_ecp5_prim=False)
        rng = random.Random(20261218)
        p = SECP256K1_P
        cases = [
            (0, 0),
            (1, 1),
            (p - 1, p - 1),
            (p - 1, MONT_R2_MOD_P),
            (SECP256K1_GX, SECP256K1_GY),
        ] + [(rng.randrange(0, p), rng.randrange(0, p)) for _ in range(20)]

        outputs = []
        roundtrip = {}

        async def run_one(ctx, a: int, b: int, fault: int = 0) -> int:
            ctx.set(dut.a_in, a)
            ctx.set(dut.b_in, b)
            ctx.set(dut.fault_inject, fault)
            ctx.set(dut.start, 1)
            await ctx.tick()
            ctx.set(dut.start, 0)
            for _ in range(700):
                await ctx.tick()
                if ctx.get(dut.done):
                    return ctx.get(dut.p_out)
            raise TimeoutError("CiosMontgomeryMul256 timed out")

        async def tb(ctx) -> None:
            for a, b in cases:
                outputs.append((a, b, await run_one(ctx, a, b, 0)))

            am = await run_one(ctx, SECP256K1_GX, MONT_R2_MOD_P)
            bm = await run_one(ctx, SECP256K1_GY, MONT_R2_MOD_P)
            abm = await run_one(ctx, am, bm)
            ab = await run_one(ctx, abm, 1)
            roundtrip["prod"] = ab
            roundtrip["fault"] = await run_one(ctx, SECP256K1_GX, SECP256K1_GY, 1)

        _run_sim(dut, tb)
        for a, b, got in outputs:
            exp, _ = cios_montgomery_mul_256(a, b)
            self.assertEqual(got, exp)
        self.assertEqual(roundtrip["prod"], (SECP256K1_GX * SECP256K1_GY) % p)
        exp_fault_ref, _ = cios_montgomery_mul_256(SECP256K1_GX, SECP256K1_GY)
        self.assertNotEqual(roundtrip["fault"], exp_fault_ref)
        self.assertEqual(roundtrip["fault"] ^ 1, exp_fault_ref)

    def test_montgomery_batch_ring_b64_and_b256_bit_exact(self) -> None:
        for batch_size in (64, 256):
            dut = MontgomeryBatchInvRing(batch_size=batch_size, lanes=32, use_ecp5_prim=False)
            rng = random.Random(20261216 + batch_size)
            dxs = [
                (SECP256K1_GX + i * 97 + rng.randrange(1, 50000)) % SECP256K1_P
                for i in range(batch_size)
            ]
            exp_invs, _ = montgomery_batch_invert(dxs, use_divsteps_root=True)
            got_invs = []
            telemetry = {}
            bad_out = []

            async def tb(ctx) -> None:
                for i, val in enumerate(dxs):
                    ctx.set(dut.wr_en, 1)
                    ctx.set(dut.wr_addr, i)
                    ctx.set(dut.wr_data, val)
                    await ctx.tick()
                ctx.set(dut.wr_en, 0)

                ctx.set(dut.fault_inject, 0)
                ctx.set(dut.start, 1)
                await ctx.tick()
                ctx.set(dut.start, 0)
                for _ in range(4000):
                    await ctx.tick()
                    if ctx.get(dut.done):
                        break
                self.assertEqual(ctx.get(dut.done), 1)
                telemetry["total_cycles"] = ctx.get(dut.total_cycles)
                telemetry["mul_issue_count"] = ctx.get(dut.mul_issue_count)
                telemetry["divsteps_cycles"] = ctx.get(dut.divsteps_cycles)

                for i in range(batch_size):
                    ctx.set(dut.rd_addr, i)
                    await ctx.tick()
                    got_invs.append(ctx.get(dut.rd_data))

                # Negative control: fault_inject=1
                ctx.set(dut.fault_inject, 1)
                ctx.set(dut.start, 1)
                await ctx.tick()
                ctx.set(dut.start, 0)
                for _ in range(4000):
                    await ctx.tick()
                    if ctx.get(dut.done):
                        break
                ctx.set(dut.rd_addr, 0)
                await ctx.tick()
                bad_out.append(ctx.get(dut.rd_data))

            _run_sim(dut, tb)
            self.assertEqual(telemetry["mul_issue_count"], 3 * (batch_size - 1))
            self.assertGreater(telemetry["divsteps_cycles"], 742)
            self.assertEqual(got_invs, exp_invs)
            for dx, inv_dx in zip(dxs, got_invs):
                self.assertEqual((dx * inv_dx) % SECP256K1_P, 1)
            self.assertNotEqual(bad_out[0], exp_invs[0])

    def test_stream_shell32_functional_roundtrip(self) -> None:
        # 1. Divsteps256 via StreamShell32
        dut_inv = StreamShell32("divsteps256", use_ecp5_prim=False)
        a_val = (SECP256K1_GX + 12345) % SECP256K1_P
        inv_words = []

        async def send_cmd(ctx, dut, cmd: int, addr: int = 0, data: int = 0) -> None:
            while not ctx.get(dut.in_ready):
                await ctx.tick()
            ctx.set(dut.in_valid, 1)
            ctx.set(dut.in_cmd, cmd)
            ctx.set(dut.in_addr, addr)
            ctx.set(dut.in_data, data)
            await ctx.tick()
            ctx.set(dut.in_valid, 0)

        async def read_stream(ctx, dut) -> list[int]:
            await send_cmd(ctx, dut, CMD_STREAM_OUT)
            words = []
            for _ in range(16):
                if ctx.get(dut.out_valid):
                    words.append(ctx.get(dut.out_data))
                if len(words) == 8:
                    break
                await ctx.tick()
            return words

        async def tb_inv(ctx) -> None:
            ctx.set(dut_inv.out_ready, 1)
            ctx.set(dut_inv.fault_inject, 0)
            for k in range(8):
                await send_cmd(ctx, dut_inv, CMD_LOAD_A, k, (a_val >> (32 * k)) & 0xFFFFFFFF)
            await send_cmd(ctx, dut_inv, CMD_START)
            for _ in range(1800):
                await ctx.tick()
                if ctx.get(dut_inv.done):
                    break
            self.assertEqual(ctx.get(dut_inv.done), 1)
            inv_words.extend(await read_stream(ctx, dut_inv))

        _run_sim(dut_inv, tb_inv)
        got_inv = sum(w << (32 * k) for k, w in enumerate(inv_words))
        exp_inv, _ = bernstein_yang_divsteps_inv_mod_p(a_val)
        self.assertEqual(got_inv, exp_inv)

        # 2. FeMul256Karatsuba92 via StreamShell32
        dut_mul = StreamShell32("fe_mul256", use_ecp5_prim=False)
        mul_words = []

        async def tb_mul(ctx) -> None:
            ctx.set(dut_mul.out_ready, 1)
            ctx.set(dut_mul.fault_inject, 0)
            for k in range(8):
                await send_cmd(ctx, dut_mul, CMD_LOAD_A, k, (SECP256K1_GX >> (32 * k)) & 0xFFFFFFFF)
                await send_cmd(ctx, dut_mul, CMD_LOAD_B, k, (SECP256K1_GY >> (32 * k)) & 0xFFFFFFFF)
            await send_cmd(ctx, dut_mul, CMD_START)
            for _ in range(50):
                await ctx.tick()
                if ctx.get(dut_mul.done):
                    break
            self.assertEqual(ctx.get(dut_mul.done), 1)
            mul_words.extend(await read_stream(ctx, dut_mul))

        _run_sim(dut_mul, tb_mul)
        got_mul = sum(w << (32 * k) for k, w in enumerate(mul_words))
        self.assertEqual(got_mul, (SECP256K1_GX * SECP256K1_GY) % SECP256K1_P)


if __name__ == "__main__":
    unittest.main()
