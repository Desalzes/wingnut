# Wingnut field guide

Start with a decision. Would a different cache policy help? Is a benchmark rejecting a correct answer? Could changing a setting save someone the price of a new graphics card?

## Research

Pick a question from the [architecture tracks](../docs/architecture-tracks.md) or the [external research queue](external-research-queue-2026-12-20.md). Reproduce the baseline and state what would change your mind before tuning anything. Follow the [research contribution rules](../CONTRIBUTING.md#rules-for-research-and-rtl-changes).

To compare CPU and GPU execution on stateful tasks, start with [Wingnut Compute](wingnut-compute/README.md). Its Python and C++ checks run without a GPU.

**Example** — The [cache migration study](cache-migration-audit/README.md) asks what happens when moving data has a cost. Reproduce one workload with and without transfer charges, then compare the policy ranking. A result that disappears under realistic costs is worth publishing.

To check a two-hart accelerator setup before changing the RTL, run the [stock SNAX ALU control](snax-stream/STOCK.md). It checks the operands linked into the program, both DMA requests on hart 1 and 100 result comparisons on hart 0.

## Contributions

These are Wingnut investigations. The linked pull requests track our work. Upstream maintainers decide what belongs in their projects.

| Investigation | Evidence so far | What would advance it |
| --- | --- | --- |
| [MoE-Infinity · switch penalty](https://github.com/Desalzes/wingnut/pull/56) | A CPU test exposes a difference in how two controllers count recent switches. The five synthetic workloads show no hit-count improvement. | Confirm whether the intended decay unit is accesses or switches. Preserve historical experiments. |
| [GPU MODE · convolution accuracy](https://github.com/Desalzes/wingnut/pull/60) | [Issue 164](https://github.com/gpu-mode/reference-kernels/issues/164) reports a grading disagreement. A CPU control demonstrates how summation order can cause this. The L4 result remains unverified. | Reproduce the reported shape and seed on the target GPU. Compare both outputs at the same failing coordinates. |
| [llama.cpp · 16 GB GPU](https://github.com/Desalzes/wingnut/pull/61) | Fixture tests cover a comparison of 8 and 99 requested GPU layers. Hardware results are pending. | Collect paired measurements on the same machine and retain the raw runs. |

**Before sharing a finding upstream**

1. Check the project's current revision, existing discussions and contribution rules. Attribute the original report.
2. Provide the smallest reproduction, an expected result and the observed result. Record what the test cannot establish.
3. Get human review and approval before posting. Disclose AI assistance as required. Link any follow-up to its original report so others can independently check the outcome.

## Products

**PC upgrade advisor · proposed pilot.** The first question is whether a configuration change can help a local AI user before they spend money on hardware.

- **Inputs** — GPU and VRAM, system RAM, CPU, model and quantization, context length and the user's target speed.
- **Output** — A setting to try, its measured trade-offs on comparable equipment and a short test the user can run. Where evidence is missing, identify the missing measurement.
- **Validation** — Compare prompt processing and token generation separately. Preserve unsuccessful runs and report variation across repeats. Label the model, build and hardware used.

A layer-offload comparison alone cannot establish the effect of an expert scheduler, SSD speed or buying a larger GPU. Each of those recommendations needs its own matched comparison. Keep machine-specific paths, device identifiers and personal prompts out of public reports.

[View the proposed funding model](../docs/business-model.md) · [Return to Wingnut](../README.md)
