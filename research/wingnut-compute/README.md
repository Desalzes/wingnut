# Wingnut Compute

Can a consumer GPU process stateful event streams faster than an optimized multicore CPU while returning exactly the same answers?

**Current checkpoint** · The Python serial reference, chunked implementation and C++17 checker agree. The next task is a timed CPU baseline. CUDA implementation and target hardware measurements are pending.

## Resume locally

Run from the Wingnut repository root on Linux with Python 3.11+, a C++17 compiler and standard shell utilities. No GPU or Python packages are needed.

```bash
bash research/wingnut-compute/verify.sh
```

The script builds in a temporary directory and checks the following.

- The Python reference and chunked algorithm agree on 199,608 main cases and 84 boundary cases. Reversing the order of two chunks changes the expected answer.
- The generated TSV matches the saved [SHA-256 digest](cases.tsv.sha256) of the original 66,564 streams.
- C++ agrees on all 199,692 state/count pairs. It rejects a changed event in row zero at starting state zero.

## Next task for a local session

Read the [research plan](PLAN.md) and [contribution rules](../../CONTRIBUTING.md#rules-for-research-and-rtl-changes). Keep this work separate from the challenge submissions and official verifier. Before performance tuning, review prior work and register the proposed hypothesis. The 1.5× goal is untested.

1. Run the checks above. Confirm the actual CPU, GPU and available memory locally.
2. Implement the in-memory CPU benchmark for 4,096 streams of 1,380 events. Compare scalar, vectorized and multicore implementations. Keep file parsing and correctness checks outside the measured interval. Include layout changes required by each backend.
3. Add one CUDA thread per independent stream. Test every reference case, record transfer and synchronization costs, and keep a CPU fallback.
4. Try ordered merges within long streams only after the direct GPU path has a matched baseline. Follow the batch sizes and stopping criteria in the plan.

## Reference data

Generate the original test file for a new backend from this directory. Choose an empty working directory for output.

```bash
out=$(mktemp -d)
python3 -I -B wingnut_preflight.py --vectors > "$out/cases.tsv"
(cd "$out" && sha256sum --check -) < cases.tsv.sha256
printf '%s\n' "$out/cases.tsv"
```

Each TSV row contains a case ID, group, chunk width, event string and three expected pairs of final state and completion count. A dash represents an empty stream. The [state table](PLAN.md#the-rule-to-implement) defines event codes and starting states. All streams are synthetic.

## Recorded controls

The [records](records/) come from a shared Linux x86-64 CPU workspace. The [six CAP-003 timeouts](records/timeouts.json) occurred during synthesis. The [Python 3.13 run](records/optional-313.json) is the last of the six. The [initial](records/initial-scorer-312.json) and [repeat](records/scorer-312.json) scorer checks use a separate 114-gate circuit. They do not measure the speed of the public submission. The optional scorer instructions in the plan pin the source revision. GPU timing remains open.
