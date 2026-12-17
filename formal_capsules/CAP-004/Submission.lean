-- SPDX-License-Identifier: Apache-2.0
import Std.Tactic.BVDecide

/-!
# `CAP-004` Baseline Submission: Lean 4.37.0 Verified 4-Limb `MULT18X18D` + `secp256k1` `P_C` Fold
Contributor & AI-Agent Rules:
  * Edit ONLY `formal_capsules/CAP-004/Submission.lean`.
  * Custom `axiom`, `opaque`, `native_decide`, `ofReduceBool`, or `skipKernelTC` are blocked by `trust_gate.py`.
  * Locked CI Judge verifies exact type signatures of `dsp18_bounds_valid`, `karatsuba4_cross_identity`,
    and `secp256k1_pc_fold_fits_64`.
-/

namespace CAP004

/-- Baseline 2-level 4-limb subtractive Karatsuba counts: 9 `MULT18X18D` muls + 24 add/sub ops = 1104.0 cost. -/
def dsp18Count : Nat := 9
def addSubCount : Nat := 24

/-- 1. Signed 18-bit Lattice ECP5 `MULT18X18D` input safety for 2-level subtractive Karatsuba. -/
theorem dsp18_bounds_valid (a0 a1 a2 a3 : BitVec 16) :
    (((a0.setWidth 20 - a1.setWidth 20) - (a2.setWidth 20 - a3.setWidth 20)).truncate 18).signExtend 20 =
      ((a0.setWidth 20 - a1.setWidth 20) - (a2.setWidth 20 - a3.setWidth 20)) := by
  bv_decide

/-- 2. Arbitrary-width `BitVec w` subtractive Karatsuba recombination proved via `grind` (`C3` kernel). -/
theorem karatsuba4_cross_identity {w : Nat} (u0 u1 v0 v1 : BitVec w) :
    (u0 * v0) + (u1 * v1) + (u0 - u1) * (v1 - v0) = u0 * v1 + u1 * v0 := by
  grind

/-- 3. `secp256k1` pseudo-Mersenne `P_C = 2^32 + 977` single-limb fold fits strictly within 50 bits
    (zero 64-bit accumulator overflow when folding a 16-bit high limb into a 32-bit low accumulator). -/
theorem secp256k1_pc_fold_fits_64 (hi16 : BitVec 16) (lo32 : BitVec 32) :
    let pc64 : BitVec 64 := (1#64 <<< 32) + 977#64
    (hi16.setWidth 64) * pc64 + (lo32.setWidth 64) < (1#64 <<< 50) := by
  bv_decide

end CAP004
