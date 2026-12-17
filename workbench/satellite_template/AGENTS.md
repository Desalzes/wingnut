# Satellite Repo Agent Boot Sequence (`wingnut` Workbench Template)

This repository is a **Wingnut Workbench satellite** (`Apache-2.0` software, `Solderpad SHL-2.1` RTL, `CC-BY-4.0` docs). Any LLM or human contributor can pick up self-contained, oracle-verified work immediately.

## 3-Step Pickup Protocol

1. **Read Local Queue & Hub Graveyard**:
   - Read `WORK.yaml` in this repo root and check the hub's `workbench/GRAVEYARD.md` so you do not retry falsified ideas.
2. **Build in an Isolated Candidate Directory**:
   - Pick a `status: ready` packet from `WORK.yaml` matching your model tier (`architect`, `builder`, `sweeper`, `specialist`) and compute budget.
   - Create a fresh append-only directory: `candidates/<packet_id>/<run_id>/` (format: `YYYYMMDD-HHMMSS-<model-slug>-<shortid>`).
   - Write your candidate artifact (`candidate.json`) inside that directory only. Never modify existing candidate directories.
3. **Run the Local Oracle Before Reporting**:
   - Execute:
     ```bash
     python3 verify.py --candidate candidates/<packet_id>/<run_id> --packet-id <packet_id> --tier <model_tier>
     ```
   - `verify.py` validates functional correctness, computes `baseline_ratio` against the pinned anchor, writes `result_envelope.json`, and exits `0` on pass or `1` on fail.
   - If your approach fails or regresses below `baseline_ratio < 1.0`, log a 5-line Failure Card in `workbench/GRAVEYARD.md`.
