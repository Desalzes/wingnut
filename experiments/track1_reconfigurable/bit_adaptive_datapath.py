"""Track 1 (EXP-001): Bit-Adaptive Reconfigurable Datapath vs. Fixed-64 Word-Serial Model.

Evaluates Hypothesis H1.1 on Lattice ECP5-class FPGA primitives (LUT4 + CCU2C 2-bit
carry slices + MULT18X18D blocks):
Does a runtime-configurable subword-segmented CGRA ALU lane achieve >= 1.50x
throughput-per-1k-LUT4 over a SWAR-packed fixed 64-bit word-serial lane on mixed
narrow/irregular bit-width kernels once crossbar and carry-gating multiplexer LUT
overhead is charged?

Evidence tier: SOFTWARE_TRACE_SIM (bit-exact functional datapath + analytical LUT4/cycle model;
must be validated via Yosys + nextpnr-ecp5 synthesis before claiming FPGA PPA).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

MASK64 = (1 << 64) - 1


def segmented_add_64(word_a: int, word_b: int, lane_bits: int) -> int:
    """Bit-exact 64-bit carry-segmented subword addition.

    Breaks carry propagation at every `lane_bits` boundary (2, 4, 8, 16, 32, or 64),
    modeling hardware carry-chain gating cells inside an FPGA ALU slice.
    """
    if lane_bits not in (2, 4, 8, 16, 32, 64):
        raise ValueError(f"Unsupported lane_bits: {lane_bits}")
    lanes = 64 // lane_bits
    lane_mask = (1 << lane_bits) - 1
    out = 0
    for idx in range(lanes):
        shift = idx * lane_bits
        a_lane = (word_a >> shift) & lane_mask
        b_lane = (word_b >> shift) & lane_mask
        s_lane = (a_lane + b_lane) & lane_mask
        out |= s_lane << shift
    return out & MASK64


def swar_add_64_reference(lanes_a: List[int], lanes_b: List[int], lane_bits: int) -> Tuple[int, int]:
    """Software-within-a-register (SWAR) bit-masked addition on a fixed 64-bit ALU.

    A standard 64-bit adder without hardware carry breaks requires masking off the MSB
    of each subword (`msb_mask`), adding low bits (`(a & ~msb) + (b & ~msb)`), and XORing
    back the carry-free MSBs (`^ ((a ^ b) & msb)`), costing 4 ALU cycles per packed add
    instead of 1 hardware-gated cycle.
    """
    lane_mask = (1 << lane_bits) - 1
    lanes = 64 // lane_bits
    assert len(lanes_a) == lanes and len(lanes_b) == lanes

    word_a = 0
    word_b = 0
    msb_mask = 0
    for i in range(lanes):
        shift = i * lane_bits
        word_a |= (lanes_a[i] & lane_mask) << shift
        word_b |= (lanes_b[i] & lane_mask) << shift
        msb_mask |= 1 << (shift + lane_bits - 1)

    low_mask = MASK64 ^ msb_mask
    low_sum = ((word_a & low_mask) + (word_b & low_mask)) & MASK64
    result = (low_sum ^ ((word_a ^ word_b) & msb_mask)) & MASK64
    swar_alu_cycles = 4  # 2 AND masks + 1 ADD64 + 2 XORs folded to 4 scalar ALU cycles
    return result, swar_alu_cycles


@dataclass(frozen=True)
class KernelSpec:
    name: str
    bit_width: int
    ops_per_item: int
    batch_items: int
    description: str


DEFAULT_WORKLOAD_SUITE: Tuple[KernelSpec, ...] = (
    KernelSpec(
        name="ternary_int4_lut_accum",
        bit_width=4,
        ops_per_item=64,
        batch_items=16384,
        description="4-bit quantized activation accumulation (16 subwords per 64-bit lane)",
    ),
    KernelSpec(
        name="gf2_anf_deg3_eval",
        bit_width=2,
        ops_per_item=96,
        batch_items=16384,
        description="2-bit saturating/mod-4 Boolean polynomial batch evaluation",
    ),
    KernelSpec(
        name="int8_sparse_index_delta",
        bit_width=8,
        ops_per_item=48,
        batch_items=16384,
        description="8-bit delta-index stream decoding for sparse matrix blocks",
    ),
    KernelSpec(
        name="mod16_ntt_butterfly_stage",
        bit_width=16,
        ops_per_item=32,
        batch_items=16384,
        description="16-bit small-prime modular butterfly add/sub stage",
    ),
)


def estimate_ecp5_pe_lut4(
    *,
    arch_mode: str,
    mux_fanin: int = 4,
    target_bit_width: int = 64,
) -> Dict[str, int]:
    """Analytical Lattice ECP5 LUT4 resource model for one 64-bit processing element.

    Grounded in ECP5 slice architecture (2 LUT4s per CCU2C carry slice):
    - Base 64-bit ripple/CCU2C add/logic lane + pipeline register control: 168 LUT4
    - Runtime carry-chain segmentation gates across 31 subword boundaries (2-bit granularity):
      31 boundaries * 2 LUT4 = 62 LUT4 + mode decoder (24 LUT4) = 86 LUT4
    - Runtime CGRA input routing crossbar (2 operands * 64 bits):
      - fanin=4 requires ~2 LUT4 per bit per operand = 256 LUT4
      - fanin=8 requires ~5 LUT4 per bit per operand = 640 LUT4
    - Compile-time specialized spatial lane eliminates unused bit slices (when narrow lanes
      are packed to full 64-bit width, it uses 64 bits of carry logic = 144 LUT4 with 0 crossbar muxes).
    """
    if arch_mode == "fixed64_unpacked":
        return {"datapath_lut4": 168, "carry_gate_lut4": 0, "routing_mux_lut4": 0, "total_lut4": 168}
    if arch_mode == "fixed64_swar":
        # Requires barrel shifter / mask constant ROM table for SWAR masks (+72 LUT4)
        return {"datapath_lut4": 168, "carry_gate_lut4": 0, "routing_mux_lut4": 72, "total_lut4": 240}
    if arch_mode == "runtime_cgra":
        if mux_fanin <= 2:
            mux_luts = 128
        elif mux_fanin <= 4:
            mux_luts = 256
        elif mux_fanin <= 8:
            mux_luts = 640
        else:
            mux_luts = 640 + (mux_fanin - 8) * 96
        total = 168 + 86 + mux_luts
        return {
            "datapath_lut4": 168,
            "carry_gate_lut4": 86,
            "routing_mux_lut4": mux_luts,
            "total_lut4": total,
        }
    if arch_mode == "compile_specialized":
        # Direct point-to-point wired 64-bit packed subword lane with static carry breaks (0 LUT cost in CCU2C init)
        base = max(48, int(144 * (min(64, max(target_bit_width, 64)) / 64.0)))
        return {"datapath_lut4": base, "carry_gate_lut4": 0, "routing_mux_lut4": 16, "total_lut4": base + 16}
    raise ValueError(f"Unknown arch_mode: {arch_mode}")


def run_track1_experiment(
    suite: Tuple[KernelSpec, ...] = DEFAULT_WORKLOAD_SUITE,
    fmax_fixed_mhz: float = 165.0,
    fmax_cgra_fanin4_mhz: float = 135.0,
    fmax_cgra_fanin8_mhz: float = 112.0,
    fmax_specialized_mhz: float = 185.0,
    reconfig_time_ms: float = 18.0,
    inject_carry_leak_bug: bool = False,
) -> Dict[str, Any]:
    """Execute functional verification and LUT-efficiency comparison across architectures."""
    # 1. Bit-exact functional verification across all supported subword widths
    functional_checks = 0
    mismatches = 0
    for bits in (2, 4, 8, 16, 32):
        lanes = 64 // bits
        mask = (1 << bits) - 1
        for trial in range(32):
            vec_a = [((trial * 17 + k * 13 + 3) & mask) for k in range(lanes)]
            vec_b = [((trial * 29 + k * 7 + 5) & mask) for k in range(lanes)]
            swar_word, _ = swar_add_64_reference(vec_a, vec_b, bits)
            word_a = sum((vec_a[i] << (i * bits)) for i in range(lanes))
            word_b = sum((vec_b[i] << (i * bits)) for i in range(lanes))
            if inject_carry_leak_bug:
                # Negative control: leaked carry across subword boundaries (plain 64-bit add)
                hw_word = (word_a + word_b) & MASK64
            else:
                hw_word = segmented_add_64(word_a, word_b, bits)
            functional_checks += 1
            if hw_word != swar_word:
                mismatches += 1

    # 2. Evaluate throughput (Gops/s) and efficiency (Gops/s per 1k LUT4) across suite
    configs = [
        ("fixed64_unpacked", estimate_ecp5_pe_lut4(arch_mode="fixed64_unpacked"), fmax_fixed_mhz),
        ("fixed64_swar", estimate_ecp5_pe_lut4(arch_mode="fixed64_swar"), fmax_fixed_mhz),
        ("runtime_cgra_fanin4", estimate_ecp5_pe_lut4(arch_mode="runtime_cgra", mux_fanin=4), fmax_cgra_fanin4_mhz),
        ("runtime_cgra_fanin8", estimate_ecp5_pe_lut4(arch_mode="runtime_cgra", mux_fanin=8), fmax_cgra_fanin8_mhz),
        ("compile_specialized", estimate_ecp5_pe_lut4(arch_mode="compile_specialized"), fmax_specialized_mhz),
    ]

    results_by_arch: Dict[str, Any] = {}
    for arch_name, lut_info, fmax_mhz in configs:
        total_ops = 0
        total_time_s = 0.0
        for kernel in suite:
            lanes = 64 // kernel.bit_width
            kernel_ops = kernel.batch_items * kernel.ops_per_item
            total_ops += kernel_ops

            if arch_name == "fixed64_unpacked":
                cycles = kernel_ops  # 1 narrow op per 64-bit cycle
            elif arch_name == "fixed64_swar":
                # 4 ALU cycles per packed vector add + 1 mode setup cycle per item
                packed_steps = (kernel_ops + lanes - 1) // lanes
                cycles = packed_steps * 4 + kernel.batch_items
            elif arch_name.startswith("runtime_cgra"):
                # 1 cycle per packed subword vector + 2 cycles runtime mode-switch header per kernel
                packed_steps = (kernel_ops + lanes - 1) // lanes
                cycles = packed_steps + 2
            elif arch_name == "compile_specialized":
                packed_steps = (kernel_ops + lanes - 1) // lanes
                cycles = packed_steps
            else:
                raise AssertionError(arch_name)

            compute_s = cycles / (fmax_mhz * 1e6)
            if arch_name == "compile_specialized":
                # Charge full FPGA SRAM reconfiguration penalty per distinct kernel!
                compute_s_amortized = compute_s + (reconfig_time_ms * 1e-3)
            else:
                compute_s_amortized = compute_s
            total_time_s += compute_s_amortized

        gops_per_s = (total_ops / total_time_s) / 1e9
        lut4 = lut_info["total_lut4"]
        gops_per_1k_lut4 = gops_per_s / (lut4 / 1000.0)
        results_by_arch[arch_name] = {
            "lut4_breakdown": lut_info,
            "fmax_assumed_mhz": fmax_mhz,
            "total_subword_ops": total_ops,
            "wall_time_ms": round(total_time_s * 1e3, 4),
            "throughput_gops_s": round(gops_per_s, 4),
            "efficiency_gops_s_per_1k_lut4": round(gops_per_1k_lut4, 4),
        }

    # Also evaluate large-batch streaming regime (100M items/kernel) for compile_specialized amortization
    large_suite = tuple(
        KernelSpec(k.name, k.bit_width, k.ops_per_item, batch_items=4_000_000, description=k.description)
        for k in suite
    )
    large_time_spec_s = 0.0
    large_ops = 0
    for k in large_suite:
        lanes = 64 // k.bit_width
        ops = k.batch_items * k.ops_per_item
        large_ops += ops
        cycles = (ops + lanes - 1) // lanes
        large_time_spec_s += (cycles / (fmax_specialized_mhz * 1e6)) + (reconfig_time_ms * 1e-3)
    spec_large_gops = (large_ops / large_time_spec_s) / 1e9
    spec_large_eff = spec_large_gops / (results_by_arch["compile_specialized"]["lut4_breakdown"]["total_lut4"] / 1000.0)

    swar_eff = results_by_arch["fixed64_swar"]["efficiency_gops_s_per_1k_lut4"]
    cgra4_eff = results_by_arch["runtime_cgra_fanin4"]["efficiency_gops_s_per_1k_lut4"]
    cgra8_eff = results_by_arch["runtime_cgra_fanin8"]["efficiency_gops_s_per_1k_lut4"]

    return {
        "functional_verification": {
            "checks_executed": functional_checks,
            "mismatches": mismatches,
            "bit_exact_pass": mismatches == 0,
        },
        "architectures": results_by_arch,
        "comparisons": {
            "cgra_fanin4_vs_swar_lut_efficiency_ratio": round(cgra4_eff / swar_eff, 4),
            "cgra_fanin8_vs_swar_lut_efficiency_ratio": round(cgra8_eff / swar_eff, 4),
            "cgra_fanin4_vs_unpacked64_lut_efficiency_ratio": round(
                cgra4_eff / results_by_arch["fixed64_unpacked"]["efficiency_gops_s_per_1k_lut4"], 4
            ),
            "compile_specialized_small_batch_16k_eff_gops_1klut": results_by_arch["compile_specialized"][
                "efficiency_gops_s_per_1k_lut4"
            ],
            "compile_specialized_large_batch_4m_eff_gops_1klut": round(spec_large_eff, 4),
            "compile_specialized_large_vs_cgra_fanin4_ratio": round(spec_large_eff / cgra4_eff, 4),
        },
    }


if __name__ == "__main__":
    import json

    print(json.dumps(run_track1_experiment(), indent=2))
