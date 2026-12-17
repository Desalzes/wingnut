# Wingnut Graveyard

Falsified hypotheses, negative results, and structural dead ends. **Read this file before starting any capsule or work packet.** Do not burn compute retrying a logged failure unless your new hypothesis explicitly removes the documented bottleneck.

## Strict 5-Line Failure Card Template

Append new entries at the bottom of this file using **exactly these 5 lines** (no multi-paragraph essays):

```markdown
### <FAIL-ID>: <Short Hypothesis Name> (<YYYY-MM-DD>, <capsule_or_packet_id>/<run_id>)
- **Claim**: <1-sentence hypothesis tested>
- **Result**: <Exact measured metric vs. pinned baseline_anchor & threshold>
- **Root Cause**: <1-sentence structural/physical/algorithmic reason it failed>
- **Do Not Retry Unless**: <Concrete condition that would invalidate this negative result>
```

## Seeded Phase 0 Falsifications (`SOFTWARE_TRACE_SIM`)

### FAIL-001: 8:1 LUT4 Dynamic CGRA Overlay (`EXP-001`, 2026-12-16, Phase-0/EXP-001)
- **Claim**: Time-multiplexing an `8:1` dynamic LUT4 CGRA overlay in software/reconfigurable fabric would outperform a straight 64-bit SWAR CPU baseline.
- **Result**: `0.76x` SWAR (`PARTIALLY_SUPPORTED` overall—dynamic overlay falsified; compile-time specialization separately validated at `6.08x` SWAR).
- **Root Cause**: Configuration switching, mux/routing dispatch overhead, and dynamic indirection erased the bit-level parallelism advantage over native SWAR instructions.
- **Do Not Retry Unless**: Wiring and LUT configuration are statically lowered at compile time (zero runtime overlay dispatch) or backed by dedicated hardware routing with measured `>1.5x` SWAR speedup.

### FAIL-002: Single-Queue MTP Prefetch for MoE Offload (`EXP-002`, 2026-12-16, Phase-0/EXP-002)
- **Claim**: A single-queue Multi-Token Prediction (MTP) prefetch stream would hide >= 30% of NVMe/PCIe weight-transfer latency for MoE inference.
- **Result**: `19.51% < 30%` latency hiding (`FALSIFIED`).
- **Root Cause**: Head-of-line blocking and serialized submission/completion on a single I/O queue starved overlap between expert prefetch and active compute.
- **Do Not Retry Unless**: I/O scheduling uses decoupled dual-queue / asynchronous submission-completion rings (e.g., `CAP-002` dual-queue `io_uring` NVMe + PCIe controller) with verified overlap >= 30%.

## Seeded Formal Hardware Kernel Falsifications (`wingnut_formal/`, `WP-004`)

### FAIL-003: Monolithic `bv_decide` Bit-Blasting on Wide Multipliers (`CAP-004`, 2026-12-16, WP-004/lean4-seed)
- **Claim**: Running Lean 4's `bv_decide` SAT bit-blaster monolithically on `>=32x32` bitvector multiplier identities would discharge hardware equivalence proofs interactively.
- **Result**: Timed out on `>=32x32` multiplier bit-blasting vs. `<0.6s` (`552 ms`) when splitting algebraic ring identities onto `grind` and local bit-width bounds onto `bv_decide`.
- **Root Cause**: CNF bit-blasting of full multiplier trees causes exponential SAT clause blowup without algebraic ring normalization.
- **Do Not Retry Unless**: Algebraic multiplier identities are discharged via `grind` (ring solver) and `bv_decide` is scoped to bounded limb/bit-slice obligations with `@[bv_normalize]` and `#print axioms` whitelist gating.

### FAIL-004: Existential 2-Packet Flags in Single-Harness k-Induction (`CAP-005`, 2026-12-16, WP-004/amaranth-seed)
- **Claim**: Proving FIFO data integrity and ready/valid protocol liveness for a 2-slot credit-skid buffer inside one monolithic k-induction harness using existential 2-packet tracking flags would close cleanly.
- **Result**: Failed to close 1-inductively without manual auxiliary invariants vs. `588 ms` pass when split into 1-inductive `SkidProtocolInductionHarness` + 12-cycle `SkidDataBmcHarness` + 1-bit mutant non-vacuity canary.
- **Root Cause**: Unconstrained existential tracking state admits unreachable pre-states during unbounded k-induction, breaking inductive strengthening.
- **Do Not Retry Unless**: Black-box verification separates unbounded 1-inductive protocol invariants from bounded golden shadow-queue data BMC and includes a failing mutant canary to prove non-vacuity.
