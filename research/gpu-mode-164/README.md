# GPU MODE #164 · When a convolution reference disagrees

[Issue #164](https://github.com/gpu-mode/reference-kernels/issues/164) reports a large maximum absolute error on an L4. That statistic alone cannot establish a failed comparison. The threshold changes with the expected value. This diagnostic counts actual failures and checks the output with the largest error relative to its threshold.

## What we checked

At [5b8c7e99](https://github.com/gpu-mode/reference-kernels/blob/5b8c7e99bf1fb04d20f23cd30e6da324330c33df/problems/pmpp_v2/conv2d_py/reference.py), the archived [v2 task](https://github.com/gpu-mode/reference-kernels/blob/5b8c7e99bf1fb04d20f23cd30e6da324330c33df/problems/pmpp_v2/conv2d_py/task.yml) and [v3 task](https://github.com/gpu-mode/reference-kernels/blob/5b8c7e99bf1fb04d20f23cd30e6da324330c33df/problems/pmpp_v3/conv2d_py/task.yml) have identical task definitions and convolution reference files. Both [v2](https://github.com/gpu-mode/reference-kernels/blob/5b8c7e99bf1fb04d20f23cd30e6da324330c33df/problems/pmpp_v2/utils.py) and [v3](https://github.com/gpu-mode/reference-kernels/blob/5b8c7e99bf1fb04d20f23cd30e6da324330c33df/problems/pmpp_v3/utils.py) reject a finite output when

```text
abs(received - expected) > 0.001 + 0.001 * abs(expected)
```

The expected value is the FP32 convolution. Swapping the arguments can change the outcome. This source comparison does not establish which revision the hosted runner uses.

## CPU control · verified

Run `python diagnostic.py` with standard Python from this directory. A single output is a dot product of 131,072 terms with unit weights. Its inputs are +1, −1, 65,536 copies of 2⁻²⁵ and zeros.

| Sequential binary32 reduction | Output |
| --- | ---: |
| Add tiny terms between +1 and −1 | 0 |
| Cancel +1 and −1 first | 0.001953125 |

The second answer is exact. With the first answer as reference, the gate rejects it. A larger absolute error of approximately 0.04 against a reference of 100 passes. This constructed example demonstrates why the location of the error matters. It does not simulate cuDNN or reproduce the L4 measurement.

## Ranked shape · CUDA run pending

Run `python diagnostic.py --cuda` in a CUDA PyTorch environment, preferably on an L4. The diagnostic generates seed 6252 with input 1 × 128 × 256 × 256 and weights 128 × 128 × 32 × 32. It disables TF32, requests deterministic algorithms and compares FP64 convolution rounded to FP32 against the FP32 reference at all 6,480,000 outputs.

For the issue author's minimal script settings, also run `python diagnostic.py --cuda --issue-defaults` in a fresh process. This retains ambient determinism settings while still disabling TF32. Compare `max_abs_fp32_vs_fp64` and rejection counts between runs. The default CUDA mode follows the repository's stricter deterministic context.

- A positive `rejected_and_closer` identifies rejected values closer to the FP64 proxy. A zero count leaves this effect unconfirmed on that machine.
- `direct` independently sums one receptive field with Python's math.fsum at the worst normalized discrepancy. Compare it to both convolution values and inspect `direct_rounded_rejected`. One spot check cannot certify all outputs.
- `swapped_reference_rejections` tests whether replacing the reference with rounded FP64 would reject the existing FP32 implementation. Compare both directions before recommending new tolerances.

Save the JSON, GPU driver version and runner revision with any report. The diagnostic does not identify the selected cuDNN algorithm. A claim about FFT selection would require profiler evidence. No upstream changes or submissions.
