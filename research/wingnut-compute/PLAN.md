# Wingnut Compute

**Research plan v0.1 · 29 December 2026 · CPU controls complete · GPU measurement pending**

Can an application send a batch of ordinary decisions to a consumer GPU, get exactly the same answer, and finish sooner than it would on an optimized multicore CPU?

**First decision.** Start with a function that processes a sequence of events. Compare three implementations against one independent reference. If the GPU wins often enough, let a small Python library choose the execution path for that function. Expand one verified workload at a time.

The working target is a Ryzen 5 7600X and a GeForce RTX 5060 Ti 16 GB on Ubuntu. Confirm the hardware locally before measuring. All current results came from a separate, shared Linux x86-64 CPU environment. No target-machine speedup has been measured.

## 1 · What to build first

Imagine 4,096 independent replay sessions. Each has 1,380 events. A decision at event 500 can depend on the first 499. There are two ways to expose parallel work.

| Method | How it works | What would make it useful |
| --- | --- | --- |
| Compiled CPU | Follow events in order. Distribute independent streams across cores. Also try a vectorized loop across streams. | Low overhead and a strong baseline for every batch size. |
| CUDA across streams | Assign one thread to each stream. The thread keeps its own state and reads events in order. | Enough independent sessions or parameter sets to occupy the GPU. |
| CUDA within a stream | Break a long stream into chunks. Compute the effect of each chunk for every possible starting state, then combine neighboring chunks in order. | Few independent streams, long histories and a small number of states. |

One application is an offline replay filter that accepts only the first entry in each session. The same mechanism can track a log parser across chunk boundaries. The pilot covers a final state and a count. A complete replay would also need event locations, prices, fills and other state. Treat each added output as a new correctness and timing test.

### The rule to implement

Each stream starts ready (0), active (1) or locked (2). Each event produces a new state and can increment a completion count. The table shows both values as `state / increment`.

| Event | Ready | Active | Locked |
| --- | --- | --- | --- |
| 0 · Wait | 0 / 0 | 1 / 0 | 2 / 0 |
| 1 · Enter | 1 / 0 | 1 / 0 | 2 / 0 |
| 2 · Exit | 0 / 0 | 2 / 1 | 2 / 0 |
| 3 · Reset | 0 / 0 | 0 / 1 | 0 / 0 |

A chunk holds three answers, one per possible starting state. If chunk A takes state s to t with count a, and B takes t to u with count b, the combined answer is u with count a + b. Grouping can change. Time order must stay fixed. An empty chunk keeps each state and adds zero. For final results use an ordered tree. Use a prefix scan when intermediate states are required.

**Example.** Starting ready, enter then exit ends locked with one completion. Reversing the pair ends active with zero. This is a simple test for a merge that incorrectly rearranges time.

## 2 · Decisions from the first checks

Evidence tier for the synthetic CPU controls is `SOFTWARE_TRACE_SIM`. [Recorded samples](records/) describe the development environment. The GPU comparison remains a proposed experiment.

| Check | What happened | Consequence |
| --- | --- | --- |
| All 65,536 eight-event sequences, three starting states | 196,608 exact agreements between the serial and chunked CPU versions | Keep these cases as the minimum regression suite. |
| 1,000 synthetic streams of 1,380 events, three starting states | 3,000 agreements with varied chunk widths | Include uneven boundaries in the GPU test. |
| Empty, short and boundary cases | 84 more agreements. The intentionally reversed merge was caught. | Require fault detection before accepting results. |
| Independent C++17 reader | Matched all 199,692 state/count pairs. Rejected an altered input in row zero. | Use the same exported data for both compiled implementations. |
| Wingnut CAP-003, existing public submission | Six isolated attempts timed out in synthesis, between 5.34 and 8.42 seconds in the CPU workspace. | Investigate search time separately. The final check happens after the five-second deadline. |
| CAP-003, separate 114-gate example | All six outputs matched across 65,536 assignments. One flipped truth-table bit failed at input zero. Median scoring time was 1.87 ms over 21 warm calls on Python 3.12.16 in the final control run. | Keep verification for a later batch experiment. Its timing comes from a different circuit and cannot establish the fraction of time in the public submission. |

**Why CAP-003 moved down the list.** The existing submission explores many possible designs but sends only one to the verifier. Even instantaneous verification cannot fix a timeout inside synthesis. A different workload that already needs thousands of independent circuit checks might benefit. Profile such a workload before building it. Keep the official Python verifier, containment, CI and leaderboard untouched.

## 3 · Implementation queue

| Order | Deliverable | Completion check |
| --- | --- | --- |
| 0 · Complete | Portable CPU reference, fault tests, sample measurements and C++ checker | The Python and C++ controls agree. The intentionally corrupted examples fail. |
| 1 · Next | Compiled CPU benchmark and machine report | Read inputs once. Preallocate buffers. Compare scalar, vectorized and multicore paths. Record the fastest correct implementation for each workload size. |
| 2 | First CUDA kernel | Process whole streams on separate threads. Compare every output to the reference, including nonmultiples of the launch size. Test a forced CPU fallback. |
| 3 | Ordered CUDA merge | Try chunks of 64, 256 and 1,024 events. Keep the direct kernel if the extra work outweighs the gain. Record memory and transfer costs. |
| 4 | Local dispatch library | Offer `cpu`, `cuda` and `auto` modes for the registered function. Replay unseen requests against a fixed CPU policy. Log the decision and time. |
| 5 | Second application | Add a small quoted-field log parser or a real offline replay filter. Repeat the comparison with actual encoding and output reconstruction included. |
| 6 | Limited automation | Profile explicitly opted-in functions. Recognize pure maps, reductions and bounded state tables. Generate code only for supported operations and test it before enabling it. |

**Suggested layout.** The existing reference and checker live in `research/wingnut-compute/`. Add `cpu/` and `cuda/` for compiled implementations, `bench/` for matched runs and `dispatch/` for the Python interface.

### First implementation ticket

Build a C++17 benchmark that consumes the supplied vectors, verifies all three starting states and then times memory-resident batches with one requested starting state per stream. Keep the reader outside the stopwatch. Include any rearrangement required by a backend inside its time. For the direct GPU version, test event-major storage so adjacent threads can read adjacent streams. Return one state and one 64-bit count per stream.

Begin with host-resident byte events. Offload only the pure function. File access, application side effects, the UI and final acceptance remain on the CPU. Do not reserve the card at startup. An existing LLM session takes priority.

## 4 · How to decide whether the GPU wins

The thresholds below are proposed engineering targets. Freeze them before tuning. Follow the [research rules](https://github.com/Desalzes/wingnut/blob/a6449c415eba5d7aa342c93688a9da52b8225fda/CONTRIBUTING.md#rules-for-research-and-rtl-changes), review prior art and register the hypothesis before tuning. Keep failed runs and negative controls.

| Test | Fixed workload | Decision |
| --- | --- | --- |
| Primary | 4,096 streams × 1,380 events, one requested start per stream, host input and output | Pursue GPU routing if median paired CPU time divided by GPU time is at least 1.5×, the lower 95% confidence limit exceeds 1.0× and GPU p95 latency is no worse. |
| Batch crossover | 1, 32, 256, 1,024, 4,096 and 16,384 streams × 1,380 events | Map which sizes win. Default to CPU for unmeasured sizes until the model is validated. |
| Within-stream benefit | One stream × 1,048,576 events, then 32 × 65,536 | Keep chunking for a shape if it beats the faster of the CPU and direct CUDA paths by at least 20% in median time, with exact outputs. |
| Automatic routing | A separate trace of small and large requests, including an unavailable GPU | Require zero wrong answers and at least 10% lower total elapsed time than always using the best CPU backend. Record how far routing trails the fastest measured backend per request. |

**Correctness comes first.** For every backend, check the 199,692 reference pairs, malformed inputs, long all-wait and alternating streams, uneven tails and deliberately corrupted results. Reject event codes outside 0–3 or invalid starting states. A single unexplained mismatch disables the affected backend and preserves the failing case. Test missing CUDA, low available VRAM and a simulated device error. Confirm exact CPU replay without duplicated side effects.

**Timing protocol**

1. Record CPU model, thread count, GPU model, available VRAM, OS, compiler flags, driver, CUDA runtime, code revision and input seed. Use normal clock settings. Run the primary experiment on an otherwise idle machine. Report contention separately.
2. Use the same inputs and outputs on all backends. Use seed 12072 for correctness, 27001 for development and 27002 for the frozen primary run. Match the long-stream generator in the supplied script. Add bursty, balanced and reset-heavy cases to expose branch sensitivity.
3. Measure fresh-process startup separately. For warm runs use five untimed repetitions followed by 30 paired measurements with alternating CPU/GPU order. Pin the chosen variants before the frozen run. Keep raw samples. Bootstrap paired ratios with 10,000 resamples and report the median, interval and p95 latency for each backend.
4. Time from an ordinary in-memory request to a usable host result. Include packing, allocations on the request path, transfers, GPU execution, synchronization and result handling. Verify outputs outside both timing windows. Report kernel-only and already-resident results separately. Charge any permanent buffer allocation to startup and report peak memory.
5. If the primary target fails, retain the CPU implementation. If only large batches win, expose an explicit batch path. If only resident input wins, require a real upstream GPU producer before claiming an application gain.

### What the dispatcher learns

Cache results by function version, hardware, driver, data type, batch size, sequence length and input location. Keep the first version in-process. A CPU fallback needs no GPU allocation. When hardware or code changes, invalidate stale timings. Under memory pressure, skip GPU work or split the batch only when that split was measured. For a new workload start with a CPU reference, measure its share of real application time, and only then choose a new backend.

A general x86 emulator, a system-wide process interceptor and an automatic Python compiler are separate projects. A small registered-function library can earn a place on the desktop before any of those projects are necessary.

## 5 · Reproduce the CPU checks

From the repository root, run the [CPU controls](README.md) with Python 3.11+ and a C++17 compiler.

```bash
bash research/wingnut-compute/verify.sh
```

Expect 66,564 streams and 199,692 exact comparisons. The checker reads a generated TSV and confirms that a deliberately altered stream fails. Its file parsing and comparison time should never be used as the CPU performance baseline.

The optional Wingnut checks use an existing trusted checkout of [revision a6449c4](https://github.com/Desalzes/wingnut/tree/a6449c415eba5d7aa342c93688a9da52b8225fda). Run from a trusted repository root with matching source files. The script checks the source files against the pinned snapshot. The first command scores an independent example. The second also runs the public submission through normal isolation and reports a failed evaluation with exit code 2.

```bash
python3 -I -B research/wingnut-compute/wingnut_preflight.py --wingnut .
python3 -I -B research/wingnut-compute/wingnut_preflight.py --wingnut . --evaluate
```

## Technical references

- [gpucc architecture](https://github.com/kklemon/gpucc/blob/master/docs/architecture.md) explains the lexer’s state transformations and the use of a parallel prefix scan. The [benchmark table](https://github.com/kklemon/gpucc/blob/master/docs/benchmarks.md) separates warm compilation and cold starts.
- [A Speculative Parallel DFA Membership Test](https://arxiv.org/abs/1210.5093) gives earlier work on splitting finite-state computations into chunks and combining their results.
- [NVIDIA CUDA Best Practices Guide](https://docs.nvidia.com/cuda/cuda-c-best-practices-guide/index.html) covers timing, data transfer, memory layout and divergence.
- Wingnut’s [submission](https://github.com/Desalzes/wingnut/blob/a6449c415eba5d7aa342c93688a9da52b8225fda/capsules/CAP-003/submission.py), [worker](https://github.com/Desalzes/wingnut/blob/a6449c415eba5d7aa342c93688a9da52b8225fda/wingnut_bench/_worker.py) and [scorer](https://github.com/Desalzes/wingnut/blob/a6449c415eba5d7aa342c93688a9da52b8225fda/wingnut_bench/runner.py) establish which phase the timeout covers and how the final circuit is checked.
