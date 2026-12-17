# Wingnut Workbench — Universal LLM Boot Sequence (`Desalzes/wingnut`)

Welcome to the **Wingnut Workbench**, the self-dispatching **hardware-in-software** research foundry for Project Wingnut (`Apache-2.0` software, `Solderpad SHL-2.1` RTL, `CC-BY-4.0` docs). We study software representations of computer hardware wiring, state, and processing—netlists/gate-graphs, spatial dataflow/interconnects, cycle-stepped simulators, GPU bit-parallel circuit evaluators, and unconventional compute models—under strict falsification discipline.

## 3-Step Pickup Protocol

1. **Orient (Read Queue + Graveyard)**:
   - Read `workbench/WORK_QUEUE.yaml` and `workbench/GRAVEYARD.md` first.
   - Do **not** repeat any falsified approach logged in `GRAVEYARD.md` unless your packet explicitly changes the falsified bottleneck (e.g., compile-time specialization vs. runtime overlay).
   - Consult `workbench/REGISTRY.yaml` only if you need the lane map or satellite graduation path.

2. **Select a Right-Sized Packet**:
   - Pick one `status: ready` packet in `WORK_QUEUE.yaml` matching your **model tier** and **available compute** (`needs_gpu`, `max_runtime_sec`):
     - `architect` — Frontier reasoning models (e.g., Gemini, Claude Code, Codex): IR/RFC design, cross-lane contracts, falsification criteria.
     - `builder` — Strong coding models: high-throughput SWAR/CUDA/Rust/C++/Python implementations and harnesses.
     - `sweeper` — Fast or local models (e.g., GLM, local weights on RTX 5060 Ti 16 GB): bounded, high-volume verifiable rewrites, fuzzing, and parameter sweeps.
     - `specialist` — Formal/RTL verification workflows: Lean 4 (`Std.BitVec`/`bv_decide`), Amaranth, Yosys (`synth_ecp5`), SymbiYosys/Z3.
   - Read **only** the packet's `files_to_read` list (capped at 3–5 files) before designing your change.

3. **Verify & Emit Isolated Output**:
   - Run the packet's exact `oracle_cmd` locally.
   - Write all artifacts exclusively to a new append-only directory:
     `candidates/<packet_id>/<run_id>/`
     where `<run_id>` is `YYYYMMDD-HHMMSS-<model-slug>-<shortid>` (e.g., `20261216-213000-gemini-a1b2`).
   - Include `result_envelope.json` conforming to `workbench/schemas/result_envelope.schema.json`.

## Non-Negotiable Rules

1. **Oracle-Before-Open**: Never claim success, report a speedup, or open a PR/submission before executing `oracle_cmd` and obtaining a schema-valid `result_envelope.json` with `correctness_pass: true` (or logging a falsification).
2. **Mandatory Baseline Anchor**: Every quantitative claim MUST include `baseline_ratio` against the packet's pinned `baseline_anchor` (SWAR CPU, RTX 5060 Ti GPU, or `synth_ecp5` RTL anchor). Unanchored absolute numbers are rejected.
3. **Log Failures to `GRAVEYARD.md`**: If a candidate fails correctness, regresses below the baseline anchor, or hits a structural ceiling, append a strict **5-line Failure Card** (using the template in `GRAVEYARD.md`) so no future agent burns compute repeating it.
4. **Zero Merge-Conflict Submissions**: Submissions are strictly append-only under `candidates/<packet_id>/<run_id>/`. Never edit another contributor's candidate directory or mutate shared leaderboard files in-place.
5. **Respect Hardware & Runtime Budgets**: Stay within `max_runtime_sec` and respect local machine limits (reference workstation: NVIDIA RTX 5060 Ti 16 GB, 29 GiB RAM). Do not silently degrade test coverage (e.g., shrinking 65,536-row truth tables) to fake speedups.

## Model-Tier Quick Reference

| Tier | Typical Models | Primary Work | Output Artifact |
| :--- | :--- | :--- | :--- |
| `architect` | Frontier cloud (Gemini, Claude Code, Codex) | IR specs, cost models, falsification tests | RFC Markdown + schema/fixture |
| `builder` | Frontier / coding models | SWAR, CUDA, cycle-sim engines | Runnable module + benchmark |
| `sweeper` | Fast / local weights (GLM, local LLMs) | LUT4 DAG rewrites, fuzzing, sweeps | Candidate DAGs + oracle logs |
| `specialist` | Frontier + formal/RTL toolchains | Lean 4 / Z3 proofs, `synth_ecp5` gates | Proof script + synthesis report |

## Attribution & Governance

- Verified improvements earn non-transferable **Verified Impact Points (VIPs)**—attribution records only (never equity, shares, or securities), preserving SBIR and 501(c)(3) eligibility.
- Qualifying contributions map to `CITATION.cff` co-authorship and Tiny Tapeout 130 nm / Lattice ECP5 hardware trophy slots upon graduation into Wingnut Challenge Capsules (`CAP-001..003` and successors).
