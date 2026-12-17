# SPDX-License-Identifier: SHL-2.1
"""Stage 1 -> Stage 3 bridge: a CAP-001 schedule lowered to ECP5 DSP hardware.

`capsules/CAP-001/submission.py` is the discovery artifact: a bilinear DAG over
`MUL18`, `ADD_A/SUB_A`, `ADD_B/SUB_B` and `ADD_P/SUB_P` whose `MUL18` operands
are provably inside the signed 18-bit `MULT18X18D` window. `rtl/track3/` is the
physical artifact. This module is the only path between them, so the two cannot
drift apart: there is no second, hand-maintained copy of the schedule.

What it guarantees before any gates are emitted:

1. **Isolation.** The submission runs through `wingnut_bench`'s worker
   subprocess, the same zero-trust path the scorer uses, and comes back as
   plain integers. The RTL build never imports contributor code.
2. **Algebraic exactness.** `wingnut_bench.runner._score_cap001_circuit`
   re-derives every output's 256-coefficient bilinear form and rejects the DAG
   unless `c_k == sum_{i+j=k} a_i * b_j` exactly, which is equivalence over all
   2^512 input pairs rather than over a sample.
3. **Numeric equivalence.** The DAG is then evaluated on concrete 16-limb
   vectors and compared against Python's own `a * b` on the reassembled
   256-bit integers, which catches a limb-order or output-index mistake that
   an algebraic identity alone would not.
4. **Physical bounds.** Exact interval arithmetic per wire, so every `MUL18`
   operand is inside `[-131072, 131071]` and every adder width is known
   before elaboration.

The DSP count is reported, never asserted: a contributor who beats 92 `MUL18`
should get working hardware, not an assertion failure.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

NUM_LIMBS = 16
LIMB_BITS = 16
LIMB_MAX = (1 << LIMB_BITS) - 1
NUM_OUTPUTS = 2 * NUM_LIMBS - 1
DSP18_MIN = -131072
DSP18_MAX = 131071

REPO_ROOT = Path(__file__).resolve().parents[2]
CAP001_PATH = REPO_ROOT / "capsules" / "CAP-001" / "submission.py"

LINEAR_OPS = ("ADD_A", "SUB_A", "ADD_B", "SUB_B")
PRODUCT_OPS = ("ADD_P", "SUB_P")


class Cap001BridgeError(ValueError):
    """The CAP-001 schedule cannot be lowered to hardware."""


@dataclass(frozen=True)
class Cap001Schedule:
    """A validated CAP-001 DAG plus everything the datapath needs to emit it.

    `lo`/`hi` are exact integer bounds per wire, `width` the signed width that
    holds them, `t_w` the cycle a wire is available in, `stage_of` its position
    in the `K=2` post-DSP adder chain (two adds retimed per pipeline stage).
    Index space: `0..15` are `a` limbs, `16..31` are `b` limbs, then one entry
    per node in order.
    """

    nodes: Tuple[Tuple[str, int, int], ...]
    outputs: Tuple[int, ...]
    lo: Tuple[int, ...]
    hi: Tuple[int, ...]
    width: Tuple[int, ...]
    t_w: Tuple[int, ...]
    raw_depth: Tuple[int, ...]
    stage_of: Tuple[int, ...]
    t_dag_out: int
    dsp18_muls: int
    narrow_add_sub_ops: int
    wide_add_sub_ops: int
    composite_cost: float

    @property
    def num_wires(self) -> int:
        return 2 * NUM_LIMBS + len(self.nodes)


def signed_width(lo: int, hi: int) -> int:
    """Narrowest signed width holding [lo, hi]."""
    if lo >= 0:
        return max(1, hi.bit_length()) + 1
    return max((-lo - 1).bit_length(), max(0, hi).bit_length()) + 1


def load_cap001_dag(
    submission_path: Path | str = CAP001_PATH,
) -> Tuple[List[Tuple[str, int, int]], List[int]]:
    """Run the submission in the isolated worker and return its DAG as plain data."""
    import sys

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from wingnut_bench import runner
    from wingnut_bench.sandbox_guard import assert_safe_submission

    path = Path(submission_path)
    assert_safe_submission(path)
    out = runner._run_in_worker(
        {
            "capsule_id": "CAP-001",
            "source": path.read_bytes().decode("utf-8"),
            "filename": str(path),
            "module_name": "wingnut_sub_cap_001_bridge",
        }
    )
    nodes = [(str(op), int(u), int(v)) for op, u, v in out["nodes"]]
    return nodes, [int(o) for o in out["outputs"]]


def _dag_metadata(nodes: Sequence[Tuple[str, int, int]], outputs: Sequence[int]):
    """Exact per-wire bounds, widths and the K=2 retimed stage assignment."""
    from rtl.track3.mul18_dsp import Mul18Pipelined

    lo = [0] * (2 * NUM_LIMBS)
    hi = [LIMB_MAX] * (2 * NUM_LIMBS)
    t_w = [1] * (2 * NUM_LIMBS)
    raw_d = [0] * (2 * NUM_LIMBS)
    stage_of = [0] * (2 * NUM_LIMBS)
    dsp = narrow = wide = 0

    for idx, (op, u, v) in enumerate(nodes):
        if op in ("ADD_A", "ADD_B", "ADD_P"):
            l_val, h_val = lo[u] + lo[v], hi[u] + hi[v]
        elif op in ("SUB_A", "SUB_B", "SUB_P"):
            l_val, h_val = lo[u] - hi[v], hi[u] - lo[v]
        elif op == "MUL18":
            for side, w in (("A", u), ("B", v)):
                if not (DSP18_MIN <= lo[w] <= hi[w] <= DSP18_MAX):
                    raise Cap001BridgeError(
                        f"node {idx} (MUL18) {side} operand range [{lo[w]}, {hi[w]}] leaves the "
                        f"signed 18-bit MULT18X18D window [{DSP18_MIN}, {DSP18_MAX}]"
                    )
            prods = (lo[u] * lo[v], lo[u] * hi[v], hi[u] * lo[v], hi[u] * hi[v])
            l_val, h_val = min(prods), max(prods)
            dsp += 1
        else:
            raise Cap001BridgeError(f"node {idx}: unsupported CAP-001 op {op!r}")

        lo.append(l_val)
        hi.append(h_val)
        if op in LINEAR_OPS:
            narrow += 1
            raw_d.append(0)
            stage_of.append(0)
            t_w.append(max(t_w[u], t_w[v]) + 1)
        elif op == "MUL18":
            raw_d.append(0)
            stage_of.append(0)
            t_w.append(3 + Mul18Pipelined.LATENCY)
        else:
            wide += 1
            d_node = max(raw_d[u], raw_d[v]) + 1
            s_node = (d_node + 1) // 2  # two wide adds retimed per pipeline stage
            raw_d.append(d_node)
            stage_of.append(s_node)
            t_w.append(3 + Mul18Pipelined.LATENCY + s_node)

    width = [signed_width(l, h) for l, h in zip(lo, hi)]
    return lo, hi, width, t_w, raw_d, stage_of, max(t_w[o] for o in outputs), dsp, narrow, wide


def evaluate_dag(
    schedule_nodes: Sequence[Tuple[str, int, int]],
    outputs: Sequence[int],
    a_limbs: Sequence[int],
    b_limbs: Sequence[int],
) -> List[int]:
    """Evaluate the DAG on concrete limbs and return c_0..c_30 as exact integers."""
    vals: List[int] = list(a_limbs) + list(b_limbs)
    for op, u, v in schedule_nodes:
        if op in ("ADD_A", "ADD_B", "ADD_P"):
            vals.append(vals[u] + vals[v])
        elif op in ("SUB_A", "SUB_B", "SUB_P"):
            vals.append(vals[u] - vals[v])
        else:
            vals.append(vals[u] * vals[v])
    return [vals[o] for o in outputs]


def _limbs(value: int) -> List[int]:
    return [(value >> (LIMB_BITS * i)) & LIMB_MAX for i in range(NUM_LIMBS)]


def _recombine(coeffs: Sequence[int]) -> int:
    return sum(int(c) << (LIMB_BITS * k) for k, c in enumerate(coeffs))


def check_numeric_equivalence(
    schedule: Cap001Schedule,
    vectors: Sequence[Tuple[int, int]] | None = None,
    num_random: int = 24,
    seed: int = 20261217,
) -> int:
    """Check the DAG against Python's own 256-bit product. Returns the vector count.

    Deliberately includes the corner cases interval arithmetic is most likely to
    get wrong: zero, one, all-ones, alternating limb patterns, and the secp256k1
    prime itself.
    """
    p256 = (1 << 256) - (1 << 32) - 977
    cases: List[Tuple[int, int]] = list(vectors or [])
    if not cases:
        edge = [0, 1, (1 << 256) - 1, p256, 0xFFFF, 1 << 255,
                int("FFFF0000" * 8, 16), int("0000FFFF" * 8, 16)]
        cases = [(x, y) for x in edge for y in (edge[0], edge[2], edge[3])]
        rng = random.Random(seed)
        cases += [(rng.getrandbits(256), rng.getrandbits(256)) for _ in range(num_random)]

    for a_val, b_val in cases:
        got = evaluate_dag(schedule.nodes, schedule.outputs, _limbs(a_val), _limbs(b_val))
        if len(got) != NUM_OUTPUTS:
            raise Cap001BridgeError(f"expected {NUM_OUTPUTS} outputs, got {len(got)}")
        if _recombine(got) != a_val * b_val:
            raise Cap001BridgeError(
                f"bit-exactness failed: DAG product differs from the 256-bit reference for "
                f"a=0x{a_val:064x}, b=0x{b_val:064x}"
            )
    return len(cases)


def load_and_validate(
    submission_path: Path | str = CAP001_PATH,
    numeric_check: bool = True,
) -> Cap001Schedule:
    """Load, verify and schedule a CAP-001 DAG, or raise `Cap001BridgeError`."""
    import sys

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from wingnut_bench import runner

    nodes, outputs = load_cap001_dag(submission_path)
    if len(outputs) != NUM_OUTPUTS:
        raise Cap001BridgeError(f"expected {NUM_OUTPUTS} outputs, got {len(outputs)}")

    # The scorer's own algebraic check: equivalence over all 2^512 input pairs.
    try:
        scored = runner._score_cap001_circuit(list(nodes), list(outputs), 0.0)
    except ValueError as exc:
        raise Cap001BridgeError(f"CAP-001 DAG failed algebraic verification: {exc}") from None

    lo, hi, width, t_w, raw_d, stage_of, t_out, dsp, narrow, wide = _dag_metadata(nodes, outputs)
    schedule = Cap001Schedule(
        nodes=tuple(nodes),
        outputs=tuple(outputs),
        lo=tuple(lo),
        hi=tuple(hi),
        width=tuple(width),
        t_w=tuple(t_w),
        raw_depth=tuple(raw_d),
        stage_of=tuple(stage_of),
        t_dag_out=t_out,
        dsp18_muls=dsp,
        narrow_add_sub_ops=narrow,
        wide_add_sub_ops=wide,
        composite_cost=float(scored["score"]),
    )
    if numeric_check:
        check_numeric_equivalence(schedule)
    return schedule


def schedule_summary(schedule: Cap001Schedule) -> Dict[str, object]:
    """Receipt-ready description of what was lowered."""
    return {
        "source": str(CAP001_PATH.relative_to(REPO_ROOT)),
        "dsp18_muls": schedule.dsp18_muls,
        "narrow_add_sub_ops": schedule.narrow_add_sub_ops,
        "wide_add_sub_ops": schedule.wide_add_sub_ops,
        "composite_cost": schedule.composite_cost,
        "dag_output_cycle": schedule.t_dag_out,
        "max_adder_width_bits": max(schedule.width),
        "max_dsp_operand_magnitude": max(
            max(abs(schedule.lo[u]), abs(schedule.hi[u]), abs(schedule.lo[v]), abs(schedule.hi[v]))
            for op, u, v in schedule.nodes
            if op == "MUL18"
        ),
        "algebraic_512bit_identity_proved": True,
        "numeric_equivalence_checked": True,
    }


if __name__ == "__main__":
    import json

    print(json.dumps(schedule_summary(load_and_validate()), indent=2))
