"""Independent numerical diagnostic for GPU MODE issue 164. No submissions."""
import argparse
import json
import math
import struct


def f32(x):
    return struct.unpack("f", struct.pack("f", x))[0]


def scalar_rejected(received, expected):
    delta = abs(f32(f32(received) - f32(expected)))
    return delta > f32(f32(0.001) + f32(f32(0.001) * abs(f32(expected))))


def cpu_control():
    # A single convolution output with unit weights. All inputs are dyadic.
    # The exact sum is 65536 * 2^-25 = 1/512.
    terms = 128 * 32 * 32
    tiny = [2.0 ** -25] * (terms // 2)
    zeros = [0.0] * (terms // 2 - 2)

    def sequential(values):
        total = 0.0
        for value in values:
            total = f32(total + value)
        return total

    first = sequential([1.0] + tiny + [-1.0] + zeros)
    second = sequential([1.0, -1.0] + tiny + zeros)
    if (first, second) != (0.0, 1 / 512):
        raise ArithmeticError("unexpected rounding")
    # A larger absolute discrepancy at a large output can still pass.
    if not scalar_rejected(second, first) or scalar_rejected(100.04, 100.0):
        raise ArithmeticError("unexpected comparator behavior")
    return dict(terms=terms, reference=first, exact=second, exact_rejected=True,
                larger_error_at_100_rejected=False)


def cuda_probe(issue_defaults):
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA required for ranked shape")
    torch.backends.cudnn.allow_tf32 = False
    torch.backends.cuda.matmul.allow_tf32 = False
    if not issue_defaults:
        torch.backends.cudnn.deterministic = True
        torch.use_deterministic_algorithms(True)
    rng = torch.Generator(device="cuda").manual_seed(6252)

    def sample(*shape):
        return torch.randn(*shape, device="cuda", generator=rng, dtype=torch.float32)

    x = sample(1, 128, 256, 256)
    w = sample(128, 128, 32, 32)
    conv = torch.nn.functional.conv2d
    high = conv(x.double(), w.double())
    ref = conv(x, w)
    rounded = high.float()
    if not all(t.isfinite().all().item() for t in (ref, high, rounded)):
        raise ArithmeticError("non-finite convolution output")
    delta = (rounded - ref).abs()
    tol = 0.001 + 0.001 * ref.abs()
    bad = delta > tol
    closer = (rounded.double() - high).abs() < (ref.double() - high).abs()
    ratio = delta / tol
    idx = int(ratio.argmax().item())
    channel, offset = divmod(idx, 225 * 225)
    row, col = divmod(offset, 225)
    point = (0, channel, row, col)
    # Independent check of one output. Binary32 products fit in binary64.
    patch = x[0, :, row:row + 32, col:col + 32].double()
    direct = math.fsum((patch * w[channel].double()).flatten().tolist())
    near = ref.abs() < 1.0
    return dict(
        torch=str(torch.__version__), cuda=torch.version.cuda,
        cudnn=torch.backends.cudnn.version(), device=torch.cuda.get_device_name(),
        deterministic_algorithms=torch.are_deterministic_algorithms_enabled(),
        cudnn_deterministic=torch.backends.cudnn.deterministic,
        cudnn_benchmark=torch.backends.cudnn.benchmark,
        max_abs_fp32_vs_fp64=(ref.double() - high).abs().max().item(),
        seed=6252, outputs=ref.numel(), rejected=bad.sum().item(),
        rejected_and_closer=(bad & closer).sum().item(),
        abs_ref_below_one=near.sum().item(),
        rejected_below_one=(bad & near).sum().item(),
        max_ratio=ratio.max().item(), worst_index=point,
        fp32=ref[point].item(), fp64=high[point].item(), direct=direct,
        direct_rounded_rejected=scalar_rejected(f32(direct), ref[point].item()),
        swapped_reference_rejections=(delta > 0.001 + 0.001 * rounded.abs()).sum().item(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cuda", action="store_true", help="also run ranked shape")
    parser.add_argument("--issue-defaults", action="store_true",
                        help="retain ambient determinism settings as in issue #164")
    args = parser.parse_args()
    if args.issue_defaults and not args.cuda:
        parser.error("--issue-defaults requires --cuda")
    result = {"cpu_control": cpu_control()}
    if args.cuda:
        result["cuda_probe"] = cuda_probe(args.issue_defaults)
    print(json.dumps(result, indent=2, allow_nan=False))
