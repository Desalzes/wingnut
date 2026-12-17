# Reproducibility Specification

Every quantitative table, figure, or architectural claim in `Desalzes/wingnut` must be reproducible from a clean checkout using free and open-source tools.

## 1. Zero-Dependency Baseline Reproduction

The Phase 0 software baselines (`EXP-001`, `EXP-002`, `EXP-003`) and SQLite WAL receipt registry (`wingnut_registry`) require **only Python >= 3.11 standard library** (`sqlite3`, `hashlib`, `unittest`, `json`, `random`, `collections`).

From the repository root, run:

```bash
# 1. Execute bit-exactness, invariant, and negative-control unit tests
python3 -m unittest discover -s tests -v

# 2. Regenerate deterministic JSON artifacts and SQLite receipts
python3 experiments/run_all_baselines.py

# 3. Verify SHA-256 integrity of all registered artifacts
python3 -m wingnut_registry verify --root .

# 4. Inspect recorded experiment runs
python3 -m wingnut_registry list
```

## 2. Determinism & Matched-Baseline Rules

1. **Pinned Seeds & Held-Out Splits**: Any stochastic workload generator (such as `generate_moe_routing_trace` in `EXP-002`) must separate `model_dist_seed` (stationary workload parameters) from `token_stream_seed` (calibration vs. held-out evaluation trace) so calibration profiling never leaks evaluation tokens.
2. **Matched Workload Invariants**: Baseline and candidate runs in `wingnut_registry` must execute over identical `workload_id` inputs, precision/modulus definitions, and hardware capacity constraints.
3. **Mandatory Negative Controls**: `ExperimentRegistry.record_run()` rejects any run whose `negative_controls` array is empty or contains an undetected injected failure (`expected_failure_detected != True`).
4. **Maintainer Edits Are Allowed, And Must Be Declared**: the registry is **not** strictly append-only. A maintainer may edit a stored receipt, so do not read a recorded run as proof that nothing has been touched since it was written. Anyone relying on a receipt should check the history of `results/wingnut_registry.sqlite` rather than assume immutability.

   An edit must leave every measurement alone. Changing a score, a cell count, a timing figure, an artifact hash or a run timestamp is **not** a maintainer edit; it falsifies the record, and the honest move when a figure is wrong is a new run with a new `receipt_id`. Permitted edits are confined to metadata that identifies rather than measures, and each one is recorded here with what changed and why:

   | Date | Receipt | Change | Reason |
   | :--- | :--- | :--- | :--- |
   | 17 Dec 2026 | `rcpt-ffc4e91eb7fdca50` | `workload_id` renamed, in the `runs` table and the embedded `receipt_json` | The original identifier embedded the operator's workstation hostname, which cannot ship in a public repository. Every numeric field, artifact hash and timestamp is byte-identical, and `receipt_id` does not derive from `workload_id`, so no receipt identity changed. Regenerating the receipt instead was rejected because that would have re-stamped the current platform and interpreter version onto a run originally produced under different ones. |

## 3. Workstation Resource Hygiene (Shared Linux Hosts)

When running synthesis (`yosys`, `nextpnr-ecp5`), compiled RTL simulation (`verilator`), or large trace sweeps on desktop workstations with bounded RAM (such as a 29-32 GiB Linux host):

```bash
systemd-run --user --scope -p MemoryMax=18G -p MemorySwapMax=0 nice -n 15 \
  python3 experiments/run_all_baselines.py
```

When benchmarking against local CUDA baselines, serialize GPU execution via `a host-wide GPU lock` and log GPU clock, driver version, power draw (`nvidia-smi --query-gpu=power.draw,clocks.sm`), and ambient warmup state.

## 4. Phase 1 Open-Source RTL & FPGA Toolchain Pinning

When advancing an experiment from `SOFTWARE_TRACE_SIM` to `CYCLE_ACCURATE_RTL_SIM` and `SYNTHESIS_PNR_ESTIMATE`, record exact `--version` strings in the receipt `environment.toolchain` object for:
- `amaranth` (BSD-2-Clause)
- `yosys` (ISC)
- `verilator` (LGPL-3.0-only OR Artistic-2.0)
- `cocotb` (BSD-3-Clause)
- `nextpnr-ecp5` / `ecppack` (ISC, Project Trellis)

Always report post-place-and-route `nextpnr` static timing (`Max frequency for clock`) across **at least 5 distinct `--seed` placement seeds** (reporting median and min-max range) to account for heuristic placer variance, following Kuon & Rose's multi-seed FPGA methodology.
