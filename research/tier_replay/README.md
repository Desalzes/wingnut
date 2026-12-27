# Does reading one block ahead pay for itself?

This standalone Linux probe compares demand-only least-recently-used (LRU) caching with the same cache plus one predictive reader. It moves real bytes through a temporary file, RAM and optionally CUDA. It does not alter swap, install a daemon, open a network port, read model files or change CAP-002 scores.

## Run from the repository root

Use Python 3.11+ on Linux. Choose a directory on the drive you intend to test. Check the underlying mount first.

```sh
cd research/tier_replay
python3 -m unittest -v
findmnt -T "$PWD"
python3 replay.py --direct --dir "$PWD" > cpu.json
python3 -c 'import json; print(json.load(open("cpu.json"))["summary"])'
```

Direct mode requires filesystem support for O_DIRECT. If it fails, omit --direct for a buffered functional check. Buffered reads can come entirely from the OS page cache. Direct reads still encounter device and virtualization caches. No cache flushing or root access is needed.

For a GPU pass, use an existing CUDA PyTorch environment on the same machine and drive.

```sh
python3 replay.py --cuda --direct --dir "$PWD" > gpu.json
```

Defaults write 64 MiB once per invocation and can read up to 24 GiB over 24 runs plus verification. RAM payload is capped at 12 resident blocks plus one speculative block. CUDA adds four resident blocks. Each block is 1 MiB. Interpreter, allocator, trace metadata, OS cache and CUDA context memory are additional. Peak RSS and PyTorch allocated memory cover the whole invocation. Each trial starts with empty application caches. No automatic fallback to CPU or buffered I/O.

## Interpret the results

- Compare median LRU wall time divided by median predictive wall time. Above 1 favors prediction. Look at extra MiB read, too. Repeat with --delay-us 0 and --delay-us 1000 to test sensitivity to available overlap. Sleep is a stand-in for computation and can overshoot.
- The cycle is a favorable control. Shift reshuffles the cycle halfway through. Hot concentrates 80% of draws on a small subset. Uniform is a negative control. For a real access pattern use --trace ids.json with a local JSON array like [0,1,0,2]. Map each distinct (layer, expert) to one stable integer below --blocks. Only IDs are replayed against random equal-sized blocks. Reports include a trace digest, never raw IDs or paths.
- The predictor requires two consecutive matching successors for a given ID, resets on disagreement, and never sees future IDs. One read overlaps the delay. A miss drains the worker before demand, so bad predictions incur their full cost. A final unused read is charged. Useful means the next request consumed the block, even if it waited for completion. RAM and GPU caches can overlap. GPU hits skip RAM. H2D copies block until synchronized, and no GPU kernels perform inference.
- File bytes count completed application reads. Demand wait includes cache handling and any H2D staging. Wall time also includes predictor work, delays and speculative drain. Trial order alternates. Inspect raw runs before drawing conclusions from small differences.
- This is an independent lab tool. It never imports untrusted submissions. The online predictor differs from CAP-002's simulated router. No token throughput, cost savings or physical NVMe performance can be inferred from a virtual disk run.

## Next hardware decision

Collect a representative trace and compare at least five paired trials on the target drive. Keep prediction off for workloads where extra traffic outweighs the latency improvement. Only add a remote RAM backend after measuring its round-trip time and bandwidth against local misses. For application integration, verify identical outputs and measure end-to-end tokens/s separately.

Related work includes [LLM in a Flash](https://arxiv.org/abs/2312.11514) on locality and flash transfer granularity, [Wingnut's MoE-Infinity review](../moe-infinity-2026-12-20.md) and [PyTorch CUDA transfer semantics](https://docs.pytorch.org/docs/stable/notes/cuda.html).

## Paired timing and compression controls

Use `timing.paired_median` for the median of within-trial wall time ratios (baseline divided by candidate). The older wall_speedup is the ratio of separate medians. Inspect wins and the full range. Flags mark fewer than five pairs, no prefetches or compressed inserts, ties or inconsistent direction, and a maximum/minimum ratio above 1.2. These are descriptive checks. Even a policy that inserts nothing pays for inspection.

Run the separate CPU cache test from this directory. Each command compares one codec against a fresh raw LRU under the same resident payload byte limit.

```sh
python3 compression.py --direct > zlib.json
python3 compression.py --direct --codec zero > zero.json
python3 compression.py --direct --codec zero --slots 21 > larger.json
```

The default cycle requests 32 blocks of 128 KiB four times, with space for 12 raw blocks. Random blocks are a negative control. Sparse blocks start with 75% zeros followed by random bytes. Mixed alternates sparse and random blocks. This layout deliberately favors leading-zero removal. It is not a model of quantized weights. Use --workload hot, shift or uniform to vary locality.

Zlib level 1 probes the first 4 KiB before compressing the whole block. Zero mode strips leading zero bytes only and retains at least one byte. Both require 12.5% payload savings. Block length distinguishes packed from raw. Each request checks the reconstructed bytes against a precomputed CRC32, including on hits. The timer includes checks, copying and codec work. File byte counts exclude the preliminary verification scan. Temporary buffers, metadata and OS cache are outside the resident payload limit.

To check actual data, pass --file /path/to/local-file to compression.py. It opens a regular file read-only and replays the first 4 MiB by default. Pick a stable file. The report omits the path and contents. Header blocks can be unrepresentative. This is a block sample, not inference. Remove --direct if the filesystem does not support it and label results buffered.

### Initial observations on a virtual Linux disk

Six alternating pairs per configuration with direct I/O, seed 42. Values below are per pass and exclude initialization. All zero-codec timing ranges triggered the wide-spread warning. These are diagnostic results only.

| Layout | Codec | Payload budget | Raw → candidate reads | Candidate wins |
| --- | --- | ---: | ---: | ---: |
| Random | zero | 1.5 MiB | 16 → 16 MiB | 4/6, no compressed inserts |
| Sparse | zlib | 1.5 MiB | 16 → 4 MiB | 1/6 |
| Sparse | zero | 1.5 MiB | 16 → 4 MiB | 6/6 |
| Mixed | zero | 1.5 MiB | 16 → 16 MiB | 0/6 |
| Mixed | zero | 2.625 MiB | 16 → 4 MiB | 6/6 |

The mixed cycle occupies 2.5 MiB after zero removal. At 1.5 MiB LRU evicts blocks before reuse. At 2.625 MiB all 32 fit and only the first pass reads the file. Quantify reuse at the intended budget before enabling compression. Neither codec is enabled in the predictor.

For the predictor, `python3 replay.py --direct --trials 6 --steps 320` yielded 3/6 wins on cycle and 0/6 on uniform. On cycle the ratio of medians was 1.109 while the paired median was 0.992. Keep demand-only as the reference until representative hardware trials show repeatable gains.

## Online controller

Run from research/tier_replay with Python 3.11+ on Linux.

```sh
python3 -m unittest
python3 controller.py --direct > auto.json
python3 controller.py --direct --delay-us 0 > no-overlap.json
```

This CPU experiment combines leading-zero compression, ordinary LRU and one speculative reader. Each trial starts empty. Two metadata-only LRU histories track raw and compressed residency at equal byte limits. The first demand for each immutable block supplies its compressed length estimate. No future requests or phase labels enter the selector. Every demand checks reconstructed bytes against a CRC32 from a separate initial scan.

- After each request, choose compressed admission if at least 4 of the last 16 requests hit only in the compressed history. Entries already resident retain their representation until eviction.
- Otherwise enable prefetch only with positive simulated compute delay and at least 12 correct last-successor guesses on raw misses in the last 16 requests. A wrong speculative read blocks demand until completion and suspends prediction for the next 16 decisions. A final unused read counts as wasted.
- Otherwise admit raw blocks. These thresholds are initial heuristics. Neither estimated hits nor prediction accuracy guarantees lower wall time. Payload limits exclude metadata, transient copies and one speculative buffer. No GPU or system memory settings are involved.

Default inputs are four phases of 192 requests each, covering a sparse cycle, dense cycle, random dense IDs and a four-block hot set. For local data, --file reads only the first 8 MiB of a stable regular file as 64 blocks of 128 KiB. Use --trace with a JSON array of integer IDs 0 through 63. Without a trace the default request sequence still applies. Neither paths nor raw IDs are emitted. The changes list records the completed request count and next mode.

On a virtual Linux disk with default seed and direct I/O the controller switched at 36 (zero), 205 (raw), 237 (predict) and 385 (raw). It read 389 blocks versus 517 for raw LRU, including one wasted prediction. Median paired ratio was 1.09 over six trials, range 0.91–1.29. With zero delay it skipped prediction and read 388 blocks. Timing was inconsistent in both runs. Validate against a representative trace before enabling any application policy.

Related work on [adaptive compression](https://usenix.org/legacy/publications/library/proceedings/usenix99/full_papers/wilson/wilson_html/node7.html) and [adaptive replacement](https://www.usenix.org/conference/fast-03/presentation/arc-self-tuning-low-overhead-replacement-cache) motivates tracking reuse. This experiment uses its own switching rules.
