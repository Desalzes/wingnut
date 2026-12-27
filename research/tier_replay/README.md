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
