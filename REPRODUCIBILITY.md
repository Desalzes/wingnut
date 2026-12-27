# Reproducibility Specification

Every quantitative table, figure, or architectural claim in `Desalzes/wingnut` must be reproducible from a clean checkout using free and open-source tools.

## 1. Zero-Dependency Baseline Reproduction

The Phase 0 software baselines (`EXP-001`, `EXP-002`, `EXP-003`) and SQLite WAL receipt registry (`wingnut_registry`) require **only Python >= 3.11 standard library** (`sqlite3`, `hashlib`, `unittest`, `json`, `random`, `collections`).

### Check the committed receipts

Fresh clones containing the [checkout rules](.gitattributes) use LF endings for byte-sensitive text such as capsule sources and result JSON. The binary registry keeps its original bytes. An older checkout or an editor save can leave CRLF bytes on disk even when Git reports a clean tree.

Before scoring an edited submission, check its path with `git ls-files --eol -- capsules/CAP-002/submission.py`. Expect `i/lf` and `w/lf`. If a digest differs, compare with a fresh clone of the same revision before editing any evidence. For revisions predating these rules, use `git clone -c core.autocrlf=false` for **each** clone, including the disposable copies below. No global Git setting needs to change.

From the repository root, paste the whole block to verify the registered artifacts at `HEAD` in a fresh local clone. Check that the list includes the expected runs. Uncommitted changes and local registrations stay in your checkout.

```bash
(
  set -e
  rev=$(git rev-parse --verify HEAD)
  copy=$(mktemp -d)
  printf 'Checking %s in %s\n' "$rev" "$copy"
  git clone --no-hardlinks --no-checkout . "$copy" || exit 1
  cd "$copy" || exit 1
  git checkout --detach "$rev"
  test -s results/wingnut_registry.sqlite
  python3 -m wingnut_registry verify --root .
  python3 -m wingnut_registry list
)
```

### Regenerate only in a disposable clone

**The baseline script deletes `results/wingnut_registry.sqlite` before computing any results and overwrites baseline JSON files and `results/initial_receipts_bundle.json`.** A failed run can still erase uncommitted registrations that Git cannot restore.

For the full suite, paste the whole block from the same repository root after the check above passes. The detached checkout supplies the Git revision recorded in the new receipts. The last command checks only the regenerated artifacts.

```bash
(
  set -e
  rev=$(git rev-parse --verify HEAD)
  copy=$(mktemp -d)
  printf 'Regenerating %s in %s\n' "$rev" "$copy"
  git clone --no-hardlinks --no-checkout . "$copy" || exit 1
  cd "$copy" || exit 1
  git checkout --detach "$rev"
  python3 -m unittest discover -s tests -v
  python3 experiments/run_all_baselines.py
  python3 -m wingnut_registry verify --root .
)
```

Both blocks leave the printed temporary directories in place. Check that the revisions match, save any evidence you need outside those directories, then discard only the disposable clones.

## 2. Determinism & Matched-Baseline Rules

1. **Pinned Seeds & Held-Out Splits**: Any stochastic workload generator (such as `generate_moe_routing_trace` in `EXP-002`) must separate `model_dist_seed` (stationary workload parameters) from `token_stream_seed` (calibration vs. held-out evaluation trace) so calibration profiling never leaks evaluation tokens.
2. **Matched Workload Invariants**: Baseline and candidate runs in `wingnut_registry` must execute over identical `workload_id` inputs, precision/modulus definitions, and hardware capacity constraints.
3. **Mandatory Negative Controls**: `ExperimentRegistry.record_run()` rejects any run whose `negative_controls` array is empty or contains an undetected injected failure (`expected_failure_detected != True`).

## 3. Workstation Resource Hygiene (Shared Linux Hosts)

When running synthesis (`yosys`, `nextpnr-ecp5`), compiled RTL simulation (`verilator`), or large trace sweeps on desktop workstations with bounded RAM (such as a 29-32 GiB Linux host), limit memory and lower scheduling priority. This example applies the limits to the test suite.

```bash
systemd-run --user --scope -p MemoryMax=18G -p MemorySwapMax=0 nice -n 15 \
  python3 -m unittest discover -s tests -v
```

When benchmarking against local CUDA baselines, serialize GPU execution via `flock ~/.cache/gpu.lock` and log GPU clock, driver version, power draw (`nvidia-smi --query-gpu=power.draw,clocks.sm`), and ambient warmup state.

## 4. Phase 1 Open-Source RTL & FPGA Toolchain Pinning

When advancing an experiment from `SOFTWARE_TRACE_SIM` to `CYCLE_ACCURATE_RTL_SIM` and `SYNTHESIS_PNR_ESTIMATE`, record exact `--version` strings in the receipt `environment.toolchain` object for:
- `amaranth` (BSD-2-Clause)
- `yosys` (ISC)
- `verilator` (LGPL-3.0-only OR Artistic-2.0)
- `cocotb` (BSD-3-Clause)
- `nextpnr-ecp5` / `ecppack` (ISC, Project Trellis)

Pass the versions used for the run as `toolchain={"verilator": version_output}`
to `ExperimentRegistry.record_run`. Capture them in the build environment.
The JSON object may also include source hashes and seed lists.
The registry stores the same data in both the returned receipt and SQLite.
It does not probe the reporting host. Omit the argument for experiments
that use no external tools.

Always report post-place-and-route `nextpnr` static timing (`Max frequency for clock`) across **at least 5 distinct `--seed` placement seeds** (reporting median and min-max range) to account for heuristic placer variance, following Kuon & Rose's multi-seed FPGA methodology.
