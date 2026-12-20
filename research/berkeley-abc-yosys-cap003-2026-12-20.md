# EXT-013 & EXT-017 — Independent Logic-Synthesis Baseline Comparison on CAP-003 (Berkeley ABC & Yosys `synth_ecp5`)

**Date:** 2026-12-20

**Queue IDs:** `EXT-013` (Berkeley ABC, P0) · `EXT-017` (Yosys `synth_ecp5`, P0)

**Target Capsule:** `CAP-003` (16-variable, 6-output degree-4 Boolean ANF $\to$ 4-input `LUT4` DAG synthesis)

**Evidence Tiers:** `SOFTWARE_TRACE_SIM` (exhaustive $2^{16} = 65,536$-vector truth-table verification) + `SYNTHESIS_PNR_ESTIMATE` (Yosys `0.23` + UC Berkeley ABC `1.01` technology mapping + Lattice ECP5 `cells_sim.v` whitebox SAT equivalence)

## 1. Question & Falsification Hypothesis

Does an established C++ And-Inverter-Graph (AIG) logic synthesis and technology-mapping pipeline (`Yosys` + `Berkeley ABC` `dc2; dch; if -K 4; mfs2; lutpack` or `synth_ecp5 -abc9`) match or beat an algebraic normal form ($\mathbb{F}_2$ polynomial) synthesizer on multi-output degree-4 Boolean systems (`CAP-003`)?

* **Null / Prior-Art Dominance Criterion:** If standalone `berkeley-abc` (`strash; dc2; dc2; dch; if -K 4; mfs2; lutpack`) or `yosys -p "synth_ecp5 -abc9"` achieves $\le 43$ `LUT4` at depth $\le 3$ (area-delay score $\le 559$) across `CAP-003` public and holdout instances, then `CAP-003` reduces to calling standard AIG cut-mapping and custom algebraic synthesis adds no structural value.

## 2. Reproducible Experimental Setup

* **Pinned Toolchain:**

  * `Yosys 0.23 (git sha1 7ce5011c24b)` (`ISC` license, upstream `https://github.com/YosysHQ/yosys`)

  * `UC Berkeley ABC 1.01` (`MIT`-like permissive license, upstream `https://github.com/berkeley-abc/abc`)

  * Lattice ECP5 simulation cell model: `/usr/share/yosys/ecp5/cells_sim.v` (`LUT4 #(.INIT(16'h...)) (.A, .B, .C, .D, .Z)`)

* **Compared Flows across 6 Seeded `CAP-003` Instances (`offsets = 0, 1, 7, 13, 31, 77`):**

  1. `Wingnut main` (`2d2ad9b` pre-#34 / `30aa49c` PR #34 multistart cut-packing baseline).

  2. `Yosys synth_ecp5` (default ECP5 flow): `read_verilog gold.v; synth_ecp5 -top anf_gold; stat; ltp -noff`.

  3. `Yosys synth_ecp5 -abc9` (timing-driven Lutpack/XAIG flow): `read_verilog gold.v; synth_ecp5 -abc9 -top anf_gold; stat; ltp -noff`.

  4. `Yosys abc -lut 4` (generic 4-LUT flow): `read_verilog gold.v; synth -top anf_gold -flatten; abc -lut 4; stat; ltp -noff`.

  5. `Berkeley ABC heavy multi-pass` (BLIF export + choice networks + SAT-based don't-care `mfs2` + `lutpack` + `cec` equivalence check): `read_blif gold.blif; strash; dc2; dc2; dch; if -K 4; mfs2; lutpack; print_stats; cec gold.blif`.

  6. `Wingnut runtime algebraic cofactor & kernel ANF synthesizer` (`capsules/CAP-003/submission.py`, PR #35 `c3a1a85`, 246 non-comment stdlib Python lines, zero hardcoded instance tables), cross-verified by both `wingnut_bench`'s exhaustive 65,536-row truth-table checker and Yosys formal whitebox SAT (`flatten -wb anf_ecp5; miter -equiv -flatten anf_gold anf_ecp5 miter; sat -verify -prove trigger 0`).

## 3. Verified Results (`LUT4` Count, Topological LUT Depth, and `CAP-003` Score)

Score formula: $\text{lut4\_count} \times (10 + \text{critical\_path\_lut\_depth})$ (lower is better).

| Seed Offset | `main` (`2d2ad9b` $\to$ `30aa49c` PR #34) | Yosys `synth_ecp5` (default) | Yosys `synth_ecp5 -abc9` | Yosys `abc -lut 4` | Berkeley ABC `dc2+dch+if+mfs2+lutpack` (`cec=True`) | **Wingnut Algebraic Cofactor ANF (PR #35)** (`ECP5 SAT=True`) |
| ----- | ----- | ----- | ----- | ----- | ----- | ----- |
| `0` (public) | 559 $\to$ 42 LUT4, $d=3$ (546) | 81 LUT4 + 23 PFUMX, $d=7$ (1377) | 86 LUT4, $d=6$ (1376) | 57 LUT4, $d=4$ (798) | 61 LUT4, $d=4$ (854) | **41 LUT4,** $d=3$ **(533)** |
| `1` (CI holdout) | 741 $\to$ 44 LUT4, $d=3$ (572) | 160 LUT4 + 75 PFUMX, $d=8$ (2880) | 101 LUT4, $d=6$ (1616) | 59 LUT4, $d=4$ (826) | 59 LUT4, $d=4$ (826) | **42 LUT4,** $d=3$ **(546)** |
| `7` | 741 $\to$ 43 LUT4, $d=3$ (559) | 191 LUT4 + 90 PFUMX, $d=8$ (3438) | 83 LUT4, $d=6$ (1328) | 64 LUT4, $d=4$ (896) | 64 LUT4, $d=4$ (896) | **42 LUT4,** $d=3$ **(546)** |
| `13` | 741 $\to$ 41 LUT4, $d=3$ (533) | 159 LUT4 + 75 PFUMX, $d=8$ (2862) | 91 LUT4, $d=6$ (1456) | 59 LUT4, $d=4$ (826) | 55 LUT4, $d=4$ (770) | **42 LUT4,** $d=3$ **(546)** *(39 / 507 greedy ANF)* |
| `31` | 741 $\to$ 46 LUT4, $d=3$ (598) | 176 LUT4 + 83 PFUMX, $d=8$ (3168) | 66 LUT4, $d=5$ (990) | 59 LUT4, $d=4$ (826) | 56 LUT4, $d=4$ (784) | **44 LUT4,** $d=3$ **(572)** |
| `77` (CI holdout) | 728 $\to$ 42 LUT4, $d=3$ (546) | 147 LUT4 + 68 PFUMX, $d=8$ (2646) | 72 LUT4, $d=5$ (1080) | 59 LUT4, $d=4$ (826) | 62 LUT4, $d=4$ (868) | **41 LUT4,** $d=3$ **(533)** |

## 4. Architectural Diagnosis: Why AIG Cut Mapping Loses 27%–39% Area and +1 LUT Level

1. **XOR Expansion Destroys Global** $\mathbb{F}_2$ **Linear Visibility in 2-Input AIGs:** Lowering a 16-term multi-output ANF system into a 2-input And-Inverter Graph turns each 2-input XOR into three 2-input AND/INV nodes (`a ^ b = ~(~(a & ~b) & ~(~a & b))`). When `if -K 4` enumerates local 4-feasible cuts on the resulting AIG, multi-output linear combinations spanning more than four AIG leaves are invisible to local cut enumeration.

2. **Wide-Mux Over-Packing in `synth_ecp5`:** Default `synth_ecp5` maps wide cuts into `LUT5`/`LUT6`/`LUT7` macro-primitives (`2x`/`4x`/`8x` `LUT4` + `PFUMX`/`L6MUX21` trees), inflating `LUT4` count to `81–191` and topological depth to `7–8`. Enabling `-abc9` eliminates `PFUMX` bloat (`66–101` `LUT4`, depth `5–6`) but still uses `1.4x–2.4x` more `LUT4` cells than direct algebraic synthesis.

3. **Four Structural Mechanisms Driving the Runtime Algebraic Gain:**

   * **5-variable algebraic cofactoring & shared degree-3 kernel extraction:** Factors pairs of overlapping monomials spanning 5 inputs ($x_v(c_1 \oplus c_2)$ where $|vars(c_1) \cup vars(c_2)| \le 4$) and degree-4 quads sharing a 3-variable prefix ($w_K \cdot x_r$) into a single Depth-1 `LUT4` plus a 2-pin product folded directly into Depth 2, breaking past pure 4-variable Depth-1 cut boundaries.

   * **Multi-output Depth-1 packing & spare-pin piggybacking:** Packs compatible monomials spanning $\le 4$ inputs alongside spare-pin degree-1 linear absorption without duplicating high-fanout monomials.

   * **GF(2) 3-of-4 differential reuse (`(a ^ b ^ c ^ d) ^ d = a ^ b ^ c`) & multi-fanout contraction:** Outputs reuse an existing 4-term Depth-2 wire by XOR-cancelling one unwanted single-pin wire, followed by bit-parallel truth-table contraction across both fanout-1 and fanout-2 cones.

   * **Physical ECP5 pin-delay note (`cells_sim.v`):** In Lattice ECP5 silicon (`cells_sim.v`), `LUT4` input-to-output delays are asymmetric (`A => Z = 141 ps`, `B => Z = 275 ps`, `C => Z = 379 ps`, `D => Z = 379 ps`). Emitting explicit `LUT4 #(.INIT(...))` primitives (rather than letting `synth_ecp5` re-lower equations through an AIG) preserves the exact 41–42 `LUT4` / depth-3 topology on ECP5 targets; a future Track 1 physical refinery pass (analogous to `CAP-001`'s ECP5 refinery bridge) should instantiate explicit `LUT4` cells directly and assign critical arrival wires to pins `A` and `B`.

## 5. Disposition for Queue (`EXT-013` & `EXT-017`)

* **EXT-013 (Berkeley ABC):** `REPRODUCED` as an independent external C++ synthesis baseline and `cec` equivalence oracle (`55–64` `LUT4` at depth `4` across tested `CAP-003` seeds; outperformed by `-27%` to `-39%` in `CAP-003` area-delay score by Wingnut's algebraic runtime synthesizer). Do **not** add ABC as a capsule runtime dependency; retain as an offline physical reference baseline and equivalence oracle.

* **EXT-017 (Yosys `synth_ecp5`):** `REPRODUCED` for Track 1 LUT4 synthesis and whitebox ECP5 `cells_sim.v` formal SAT verification (`flatten -wb`). Confirmed that feeding raw behavioral ANF XOR-of-AND expressions into `synth_ecp5` (with or without `-abc9`) inflates ECP5 `LUT4` count by `1.5x–4.5x`; Track 1 RTL emission must instantiate `LUT4 #(.INIT(...))` primitives directly.