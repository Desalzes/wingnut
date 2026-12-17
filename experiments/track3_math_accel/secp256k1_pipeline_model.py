"""Track 3 (EXP-003): Bit-Exact secp256k1 Modular & Batch-Affine vs. Projective Pipeline Model.

Evaluates Hypothesis H3.1 using synthetic known-answer secp256k1 test vectors
(p = 2^256 - 2^32 - 977; ZERO real cryptographic keys or external wallet targets):
1. Proves empirically via an executable equivalence-class canary why unnormalized
   Jacobian projective coordinates (X:Y:Z) CANNOT replace per-step canonical affine
   x-coordinate recovery in pseudorandom functional-graph walks (such as private-math-repo's
   kangaroo-n / SOTA+ walkers): distinct Z representations of the exact same curve
   point produce divergent partition jumps, destroying collision determinism.
2. Implements bit-exact 4x64-bit limb schoolbook + pseudo-Mersenne reduction (`P_C = 2^32 + 977`),
   generic 4x64-bit CIOS Montgomery multiplication (Koc et al. 1996), Bernstein-Yang
   constant-time `divsteps` modular inversion, and Montgomery simultaneous batch inversion
   across arbitrary ring depth B in [1, 512].
3. Quantifies exact 64x64->128-bit multiply operations (and 18x18 / 27x18 FPGA DSP slice
   decomposition plus BRAM state bits) comparing GPU register-bound batching (`B=8` in
   `_cuda_sota.cu`) against a deep BRAM-pipelined FPGA batch-affine + `divsteps` ring.

Evidence tier: SOFTWARE_TRACE_SIM (bit-exact hardware limb arithmetic + cycle/DSP/BRAM
architectural model; does not claim physical FPGA MHz prior to Yosys/nextpnr/Vivado PnR).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

SECP256K1_P = (1 << 256) - (1 << 32) - 977
SECP256K1_P_C = (1 << 32) + 977  # 0x1000003D1
SECP256K1_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
SECP256K1_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
MASK64 = (1 << 64) - 1
MASK256 = (1 << 256) - 1

# Montgomery constants for R = 2^256, word size w = 64
# p_inv_neg64 = -p^{-1} mod 2^64
_P0 = SECP256K1_P & MASK64
MONT_N0_PRIME = (-pow(_P0, -1, 1 << 64)) & MASK64
MONT_R2_MOD_P = ((1 << 512) % SECP256K1_P)

AffinePoint = Optional[Tuple[int, int]]  # None represents point at infinity


def int_to_limbs64(x: int) -> List[int]:
    return [(x >> (64 * i)) & MASK64 for i in range(4)]


def limbs64_to_int(limbs: List[int]) -> int:
    return sum((limbs[i] & MASK64) << (64 * i) for i in range(4))


def fe_mul_pseudo_mersenne_limbs(a: int, b: int) -> Tuple[int, int]:
    """Bit-exact 4x64-bit limb multiplication + secp256k1 P_C folding (mirrors _cuda_sota.cu).

    Returns `(result_mod_p, mul64x64_count)`.
    """
    av = int_to_limbs64(a % SECP256K1_P)
    bv = int_to_limbs64(b % SECP256K1_P)
    t = [0] * 8
    mul64_ops = 0

    for i in range(4):
        carry = 0
        for j in range(4):
            prod = av[i] * bv[j]
            mul64_ops += 1
            lo = prod & MASK64
            hi = prod >> 64
            s = t[i + j] + lo + carry
            t[i + j] = s & MASK64
            carry = hi + (s >> 64)
        t[i + 4] = carry

    # First fold: t[4..7] * P_C into t[0..3]
    u = [t[0], t[1], t[2], t[3], 0]
    carry = 0
    for i in range(4):
        prod = t[i + 4] * SECP256K1_P_C
        mul64_ops += 1  # 64x33-bit constant multiply
        lo = prod & MASK64
        hi = prod >> 64
        s = u[i] + lo + carry
        u[i] = s & MASK64
        carry = hi + (s >> 64)
    u[4] = carry

    # Second fold: u[4] * P_C
    prod2 = u[4] * SECP256K1_P_C
    mul64_ops += 1
    acc = limbs64_to_int(u[:4]) + prod2
    if acc >= (1 << 256):
        acc = (acc & MASK256) + SECP256K1_P_C
    if acc >= SECP256K1_P:
        acc -= SECP256K1_P
    return acc, mul64_ops


def cios_montgomery_mul_256(a_mont: int, b_mont: int) -> Tuple[int, int]:
    """Coarsely Integrated Operand Scanning (CIOS) 4x64-bit Montgomery multiplication.

    Reference: Koc, Acar, & Kaliski, IEEE Micro 16(3), 1996.
    Computes `a_mont * b_mont * 2^{-256} mod p` using 4*4 + 4*4 + 4 = 36 64x64 multiplies.
    """
    a = int_to_limbs64(a_mont)
    b = int_to_limbs64(b_mont)
    n = int_to_limbs64(SECP256K1_P)
    t = [0] * 6
    mul64_ops = 0

    for i in range(4):
        c = 0
        for j in range(4):
            s = t[j] + a[j] * b[i] + c
            mul64_ops += 1
            t[j] = s & MASK64
            c = s >> 64
        s = t[4] + c
        t[4] = s & MASK64
        t[5] = s >> 64

        m = (t[0] * MONT_N0_PRIME) & MASK64
        mul64_ops += 1
        s = t[0] + m * n[0]
        mul64_ops += 1
        c = s >> 64
        for j in range(1, 4):
            s = t[j] + m * n[j] + c
            mul64_ops += 1
            t[j - 1] = s & MASK64
            c = s >> 64
        s = t[4] + c
        t[3] = s & MASK64
        t[4] = t[5] + (s >> 64)
        t[5] = 0

    res = limbs64_to_int(t[:4]) | (t[4] << 256)
    if res >= SECP256K1_P:
        res -= SECP256K1_P
    return res, mul64_ops


def bernstein_yang_divsteps_inv_mod_p(a: int) -> Tuple[int, int]:
    """Constant-time Bernstein-Yang `divsteps` modular inversion over secp256k1 F_p.

    Reference: D. J. Bernstein & B.-Y. Yang, "Fast constant-time gcd computation and
    modular inversion", TCHES 2019. Uses pure shifts, conditional negations, and
    additions/halvings mod p (0 general 256x256 field multiplications!), taking
    742 deterministic bit-serial half-delta steps for 256-bit inputs.
    Returns `(a^{-1} mod p, step_count)`.
    """
    x = a % SECP256K1_P
    if x == 0:
        raise ZeroDivisionError("Cannot invert 0 mod p")
    f = SECP256K1_P
    g = x
    v = 0
    r = 1
    delta = 1
    # Bound proved by Bernstein-Yang for 256-bit integers: floor((49 * 256 + 57) / 17) = 741
    steps = 742
    for _ in range(steps):
        if delta > 0 and (g & 1) == 1:
            delta = -delta
            f, g = g, -f
            v, r = r, (-v) % SECP256K1_P
        delta += 1
        g_odd = g & 1
        if g_odd:
            g = (g + f) >> 1
            r = r + v
            if r >= SECP256K1_P:
                r -= SECP256K1_P
        else:
            g >>= 1
        # Halve r mod p using odd prime trick: if r odd, (r + p) >> 1
        if r & 1:
            r = (r + SECP256K1_P) >> 1
        else:
            r >>= 1
    if f < 0:
        v = (SECP256K1_P - v) % SECP256K1_P
    assert abs(f) == 1, f"divsteps failed to converge: f={f}"
    return v % SECP256K1_P, steps


def affine_add(p1: AffinePoint, p2: AffinePoint) -> AffinePoint:
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2:
        if (y1 + y2) % SECP256K1_P == 0:
            return None
        lam = (3 * x1 * x1 * pow(2 * y1, -1, SECP256K1_P)) % SECP256K1_P
    else:
        lam = ((y2 - y1) * pow(x2 - x1, -1, SECP256K1_P)) % SECP256K1_P
    x3 = (lam * lam - x1 - x2) % SECP256K1_P
    y3 = (lam * (x1 - x3) - y1) % SECP256K1_P
    return (x3, y3)


def scalar_mul_affine(k: int, pt: AffinePoint = (SECP256K1_GX, SECP256K1_GY)) -> AffinePoint:
    acc: AffinePoint = None
    cur = pt
    n = k
    while n > 0:
        if n & 1:
            acc = affine_add(acc, cur)
        cur = affine_add(cur, cur)
        n >>= 1
    return acc


def jacobian_mixed_add(
    jac_pt: Tuple[int, int, int], aff_pt: Tuple[int, int]
) -> Tuple[Tuple[int, int, int], int]:
    """Mixed Jacobian + Affine addition (8 field muls + 3 field squarings = 11 fe_mul)."""
    X1, Y1, Z1 = jac_pt
    x2, y2 = aff_pt
    p = SECP256K1_P
    if Z1 == 0:
        return (x2, y2, 1), 0
    Z1Z1 = (Z1 * Z1) % p
    U2 = (x2 * Z1Z1) % p
    S2 = (y2 * Z1 * Z1Z1) % p
    H = (U2 - X1) % p
    HH = (H * H) % p
    I = (4 * HH) % p
    J = (H * I) % p
    r = (2 * (S2 - Y1)) % p
    V = (X1 * I) % p
    X3 = (r * r - J - 2 * V) % p
    Y3 = (r * (V - X3) - 2 * Y1 * J) % p
    Z3 = ((Z1 + H) * (Z1 + H) - Z1Z1 - HH) % p
    # 11 field multiplications/squarings total (Madd-2007-bl formula)
    return (X3, Y3, Z3), 11


def montgomery_batch_invert(values: List[int], use_divsteps_root: bool = False) -> Tuple[List[int], int]:
    """Simultaneous inversion of B non-zero elements mod p (Montgomery 1987).

    Returns `(inverses, total_field_multiplications)`.
    - Prefix products: B - 1 field muls
    - Root inversion: 270 field muls (Fermat chain, as in `_cuda_sota.cu`) or 0 general
      field muls if offloaded to a dedicated bit-serial `divsteps` unit
    - Suffix recovery: 2 * (B - 1) field muls
    """
    b = len(values)
    if b == 0:
        return [], 0
    p = SECP256K1_P
    prefix = [0] * b
    prefix[0] = values[0] % p
    fe_muls = 0
    for i in range(1, b):
        prefix[i], _ = fe_mul_pseudo_mersenne_limbs(prefix[i - 1], values[i])
        fe_muls += 1

    if use_divsteps_root:
        inv_acc, _ = bernstein_yang_divsteps_inv_mod_p(prefix[b - 1])
    else:
        inv_acc = pow(prefix[b - 1], p - 2, p)
        fe_muls += 270  # Exact Fermat chain count in _cuda_sota.cu lines 191-241

    out = [0] * b
    for i in range(b - 1, 0, -1):
        out[i], _ = fe_mul_pseudo_mersenne_limbs(inv_acc, prefix[i - 1])
        inv_acc, _ = fe_mul_pseudo_mersenne_limbs(inv_acc, values[i])
        fe_muls += 2
    out[0] = inv_acc
    return out, fe_muls


def simulate_sota_plus_batch_step(
    walkers: List[Tuple[int, int]],
    jumps: List[Tuple[int, int]],
    use_divsteps_root: bool = False,
) -> Tuple[List[Tuple[int, int]], int]:
    """Execute one SOTA+ dual-candidate (P + J vs P - J) batch step across B walkers.

    Matches `_cuda_sota.cu` lines 385-456 bit-for-bit on distinct points.
    """
    p = SECP256K1_P
    b = len(walkers)
    m = len(jumps)
    j_indices: List[int] = []
    inv_flags: List[bool] = []
    dxs: List[int] = []

    for px, py in walkers:
        inv_flag = (py & 1) != 0
        j = ((px >> 32) & MASK64) % m
        jx, _ = jumps[j]
        dx = (jx - px) % p
        if dx == 0:
            dx = 1
        j_indices.append(j)
        inv_flags.append(inv_flag)
        dxs.append(dx)

    inv_dxs, batch_inv_muls = montgomery_batch_invert(dxs, use_divsteps_root=use_divsteps_root)
    fe_muls = batch_inv_muls

    next_walkers: List[Tuple[int, int]] = []
    for idx in range(b):
        px, py = walkers[idx]
        jx, jy = jumps[j_indices[idx]]
        jy_eff = (p - jy) % p if inv_flags[idx] else jy
        inv_dx = inv_dxs[idx]

        dy1 = (jy_eff - py) % p
        dy2 = (-jy_eff - py) % p
        lam1, _ = fe_mul_pseudo_mersenne_limbs(dy1, inv_dx)
        lam2, _ = fe_mul_pseudo_mersenne_limbs(dy2, inv_dx)
        lam1_sq, _ = fe_mul_pseudo_mersenne_limbs(lam1, lam1)
        lam2_sq, _ = fe_mul_pseudo_mersenne_limbs(lam2, lam2)
        sum_x = (px + jx) % p
        x1 = (lam1_sq - sum_x) % p
        x2 = (lam2_sq - sum_x) % p

        take2 = (x2 & 3) < (x1 & 3)
        if take2:
            new_y_prod, _ = fe_mul_pseudo_mersenne_limbs(lam2, (px - x2) % p)
            new_y = (new_y_prod - py) % p
            next_walkers.append((x2, new_y))
        else:
            new_y_prod, _ = fe_mul_pseudo_mersenne_limbs(lam1, (px - x1) % p)
            new_y = (new_y_prod - py) % p
            next_walkers.append((x1, new_y))
        fe_muls += 5  # lam1, lam2, lam1_sq, lam2_sq, new_y_prod

    return next_walkers, fe_muls


def check_jacobian_pseudorandom_walk_divergence() -> Dict[str, Any]:
    """Prove empirically why unnormalized Jacobian X cannot drive pseudorandom walk jumps.

    Constructs two projective representations of the EXACT SAME affine curve point P = 17*G:
      Rep A: (x, y, 1)
      Rep B: (lambda^2 * x mod p, lambda^3 * y mod p, lambda) with lambda = 7
    Both represent P = 17*G, yet partitioning on `(X >> 32) % 16` picks different jump vectors,
    causing the two walks to diverge immediately to distinct curve points after 1 step!
    """
    p = SECP256K1_P
    pt = scalar_mul_affine(17)
    assert pt is not None
    px, py = pt
    jumps = [scalar_mul_affine(3 * k + 5) for k in range(16)]
    aff_jumps = [j for j in jumps if j is not None]

    lam = 7
    rep_a = (px, py, 1)
    rep_b = ((lam * lam * px) % p, (lam * lam * lam * py) % p, lam)

    j_a = ((rep_a[0] >> 32) & MASK64) % len(aff_jumps)
    j_b = ((rep_b[0] >> 32) & MASK64) % len(aff_jumps)

    next_a, _ = jacobian_mixed_add(rep_a, aff_jumps[j_a])
    next_b, _ = jacobian_mixed_add(rep_b, aff_jumps[j_b])

    # Normalize both resulting Jacobian points back to canonical affine to verify divergence
    z_a_inv = pow(next_a[2], -1, p)
    aff_next_a = ((next_a[0] * z_a_inv * z_a_inv) % p, (next_a[1] * pow(z_a_inv, 3, p)) % p)
    z_b_inv = pow(next_b[2], -1, p)
    aff_next_b = ((next_b[0] * z_b_inv * z_b_inv) % p, (next_b[1] * pow(z_b_inv, 3, p)) % p)

    return {
        "same_initial_curve_point": True,
        "rep_a_jump_idx": j_a,
        "rep_b_jump_idx": j_b,
        "post_step_points_diverged": aff_next_a != aff_next_b,
    }


def model_fpga_batch_ring(batch_b: int, use_divsteps_root: bool, pipeline_depth: int = 48) -> Dict[str, Any]:
    """Analytical DSP + BRAM + pipeline-bubble model for a streaming FPGA SOTA+ ring.

    - Each pseudo-Mersenne `fe_mul` uses 16 (64x64) limb muls + 5 (64x33) constant folds.
      On 18x18 unsigned/signed FPGA DSP slices (Lattice ECP5 MULT18X18D = 17x17 unsigned):
      one 64x64 multiply decomposes via 4-limb 16-bit tiling (Karatsuba-free schoolbook = 16
      MULT18X18D ops, or 9 with 2-level Karatsuba; we model conservative 16 MULT18X18D ops
      + 4 MULT18X18D ops per 64x33 fold => 276 DSP18 cycles-equiv per `fe_mul`).
    - Per active walker in the BRAM ring, live state stored in EBR/BRAM:
      (px: 256b, py: 256b, dx: 256b, prefix_prod: 256b, dist: 64b, meta: 40b) = 1,128 bits.
    - Pipeline hazard penalty: if `batch_b < pipeline_depth`, the single spatial `fe_mul`
      pipeline experiences `(pipeline_depth - batch_b)` bubble stall cycles per pass!
    """
    if use_divsteps_root:
        # Assume 1 parallel pipelined divsteps engine overlapping the next batch once B >= 96;
        # when B < 96, exposed root latency adds stall equivalent to (96 - B) * 0.35 fe_mul.
        exposed_inv_muls = max(0.0, (96 - batch_b) * 0.35)
        amortized_fe_muls = 5.0 + (3.0 * (batch_b - 1) / batch_b) + (exposed_inv_muls / batch_b)
    else:
        amortized_fe_muls = 5.0 + (3.0 * (batch_b - 1) / batch_b) + (270.0 / batch_b)

    bubble_factor = max(1.0, pipeline_depth / float(batch_b))
    effective_fe_mul_cycles_per_step = amortized_fe_muls * bubble_factor
    mul64_equiv_per_step = effective_fe_mul_cycles_per_step * 21.0
    ecp5_dsp18_ops_per_step = effective_fe_mul_cycles_per_step * 276.0
    bram_kbits = (batch_b * 1128) / 1024.0

    return {
        "batch_size_b": batch_b,
        "inverter": "bernstein_yang_divsteps" if use_divsteps_root else "fermat_270_chain",
        "raw_fe_muls_per_step": round(amortized_fe_muls, 4),
        "pipeline_bubble_factor": round(bubble_factor, 4),
        "effective_fe_mul_cycles_per_step": round(effective_fe_mul_cycles_per_step, 4),
        "mul64_ops_per_step": round(mul64_equiv_per_step, 2),
        "ecp5_dsp18_ops_per_step": round(ecp5_dsp18_ops_per_step, 1),
        "ring_state_bram_kbits": round(bram_kbits, 2),
        "ecp5_85f_ebr_utilization_pct": round((bram_kbits / 3744.0) * 100.0, 3),
    }


def run_track3_experiment() -> Dict[str, Any]:
    p = SECP256K1_P
    # 1. Bit-exactness self-tests across limb pseudo-Mersenne, CIOS Montgomery, and divsteps
    test_scalars = [1, 2, 3, 42, 99991, (1 << 40) + 12345, p - 17]
    arith_checks = 0
    for s in test_scalars:
        a = pow(SECP256K1_GX + s, 2, p)
        b = pow(SECP256K1_GY + 3 * s, 3, p)
        ref_prod = (a * b) % p
        pm_prod, _ = fe_mul_pseudo_mersenne_limbs(a, b)
        assert pm_prod == ref_prod, "Pseudo-Mersenne limb mismatch"

        a_m, _ = cios_montgomery_mul_256(a, MONT_R2_MOD_P)
        b_m, _ = cios_montgomery_mul_256(b, MONT_R2_MOD_P)
        ab_m, _ = cios_montgomery_mul_256(a_m, b_m)
        ab_norm, _ = cios_montgomery_mul_256(ab_m, 1)
        assert ab_norm == ref_prod, "CIOS Montgomery mismatch"

        inv_by, _ = bernstein_yang_divsteps_inv_mod_p(a)
        assert (inv_by * a) % p == 1, "Bernstein-Yang divsteps inverse mismatch"
        arith_checks += 3

    # 2. Verify SOTA+ batch step matches independent single-walker affine evaluation
    walkers = [scalar_mul_affine(100 + 7 * i) for i in range(16)]
    aff_walkers = [w for w in walkers if w is not None]
    jumps = [scalar_mul_affine(19 * i + 3) for i in range(16)]
    aff_jumps = [j for j in jumps if j is not None]

    next_b16_fermat, muls_b16_fermat = simulate_sota_plus_batch_step(
        aff_walkers, aff_jumps, use_divsteps_root=False
    )
    next_b16_divsteps, _ = simulate_sota_plus_batch_step(
        aff_walkers, aff_jumps, use_divsteps_root=True
    )
    single_steps = [
        simulate_sota_plus_batch_step([w], aff_jumps, use_divsteps_root=False)[0][0]
        for w in aff_walkers
    ]
    assert next_b16_fermat == single_steps == next_b16_divsteps

    # 3. Jacobian walk divergence proof
    jac_canary = check_jacobian_pseudorandom_walk_divergence()

    # 4. Sweep architectural operating points
    sweep = [
        model_fpga_batch_ring(1, use_divsteps_root=False, pipeline_depth=1),
        model_fpga_batch_ring(8, use_divsteps_root=False, pipeline_depth=8),  # GPU _cuda_sota.cu B=8 baseline
        model_fpga_batch_ring(16, use_divsteps_root=True, pipeline_depth=48),  # Pipeline-starved FPGA ring
        model_fpga_batch_ring(64, use_divsteps_root=True, pipeline_depth=48),
        model_fpga_batch_ring(128, use_divsteps_root=True, pipeline_depth=48),
        model_fpga_batch_ring(256, use_divsteps_root=True, pipeline_depth=48),
        model_fpga_batch_ring(512, use_divsteps_root=True, pipeline_depth=48),
    ]

    gpu_b8 = sweep[1]["effective_fe_mul_cycles_per_step"]
    fpga_b256 = sweep[5]["effective_fe_mul_cycles_per_step"]
    fpga_b16_starved = sweep[2]["effective_fe_mul_cycles_per_step"]

    return {
        "bit_exact_verification": {
            "field_and_inversion_checks": arith_checks,
            "sota_plus_batch16_matches_single_affine": True,
            "measured_b16_fermat_fe_muls_per_step": round(muls_b16_fermat / 16.0, 4),
        },
        "jacobian_equivalence_canary": jac_canary,
        "batch_ring_sweep": sweep,
        "comparisons": {
            "gpu_b8_fermat_fe_muls_per_step": gpu_b8,
            "fpga_b256_divsteps_fe_muls_per_step": fpga_b256,
            "fe_mul_reduction_factor_b256_vs_gpu_b8": round(gpu_b8 / fpga_b256, 4),
            "starved_b16_bubble_inflated_fe_muls_per_step": fpga_b16_starved,
        },
    }


if __name__ == "__main__":
    import json

    print(json.dumps(run_track3_experiment(), indent=2))
