# Local inference on a 16 GB GPU

**Question** — How much does requesting more GPU layers change prompt processing and generation throughput on the same consumer machine? This is a Wingnut study. No hardware measurements have been collected here.

## Run locally

Use Linux, Python 3.11+, NVIDIA drivers with `nvidia-smi`, and trusted local files. The interface was checked against [llama-bench a08d6ab7](https://github.com/ggml-org/llama.cpp/blob/a08d6ab729313aececdd998b2c803edce9600b87/tools/llama-bench/llama-bench.cpp). Prefer a CUDA-only GPU build at this revision. Pick one single-file GGUF with more than eight layers that fits comfortably on the GPU, such as a dense 7–8B Q4 model. Record the model source and quantization alongside the results.

```bash
cd research/llama-16gb
python3 -m unittest -v
nvidia-smi -L
/path/to/llama-bench --list-devices
python3 run.py --bench /path/to/llama-bench --model /path/to/model.gguf \
  --gpu 0 --threads 6 --out /tmp/wingnut-trial-01
```

Choose a new output path. Use an idle host on stable power with no competing GPU workload. The runner maps the physical NVIDIA index to CUDA0 by UUID in child processes. The GPU must report 15,000–17,000 MiB. Each of four invocations has a 30-minute timeout. Stop on an error and inspect the numbered logs before retrying.

## Compare like with like

The requested GPU layer counts are 8, 99, 99, 8 to balance a linear time drift. Each invocation uses Flash Attention on, normal warmup, five repetitions, and separate 512-token prompt and 128-token generation tests. Layer counts are requests. Confirm actual placement independently before claiming full offload.

- `manifest.json` records commands, driver, hardware, initial free memory and executable/model SHA-256 values. Keep the build settings and linked library versions with it.
- Numbered JSON and logs retain raw results, including build information. Review paths and system information before sharing.
- `summary.json` reports median, minimum and maximum tokens/second across ten samples per condition. Compare ngl99 with ngl8 separately for pp512 and tg128. Repeat the whole campaign if variability is high.

The test suite exercises mocked binaries and rejects malformed measurements. The harness cannot establish peak VRAM usage, response quality, time to first token, or MoE cache performance. This protocol differs from the upstream CUDA scoreboard. Keep findings within Wingnut pending review.
