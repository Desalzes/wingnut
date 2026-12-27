"""Finite comparison of two_slot against the adjacent abstract contract.

python3 -IB simulate.py NEW_DIRECTORY [--suite /path/to/oss-cad-suite]
Exit 0 for agreement, 1 for disagreement, 2 for setup or tool errors.
"""

import argparse
from hashlib import sha256
from itertools import product, zip_longest
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract import matrix, step

PINS = {
    "bin/iverilog": "6d84be4052a92cf7184c7149506f5db6ac251f99e438a96ae3ce33f326e2ff9d",
    "bin/vvp": "9f6d770762b5e77d81216e5f21a634028a9ee062a724eeb116980bdb6cb110cc",
    "libexec/iverilog": "d4fbac00fd66e2b243511cd407995f12eb01e5f8e05269a24751e573b1cb7c6c",
    "libexec/vvp": "cdd10a63169fd4a23aac16db6002e70b7d64cbf4c01497383245c8d33cee0f7b",
}
BENCH = """module bridge;
    reg clk = 0, reset, i_valid, o_ready;
    reg [7:0] i_data;
    wire i_ready, o_valid, previous;
    wire [7:0] o_data, second;
    wire [1:0] fifo_count;
    wire [2:0] credits;
    two_slot dut (.*);

    task drive(input bit r, v, d, input bit [7:0] b);
        reset = r; i_valid = v; o_ready = d; i_data = b; #1;
    endtask
    task tick;
        clk = 1; #1; clk = 0; #1;
    endtask
    task sample(input integer id, input integer count);
        $display("%0d %b %02h %02h", id,
                 {dut.head, credits, fifo_count, previous, i_ready, o_valid, dut.accept, dut.pop},
                 count > 0 ? o_data : 8'h00, count > 1 ? second : 8'h00);
    endtask
    initial begin
"""


def generate():
    bench, expected = [BENCH], []
    payloads = (dict(A=0xa5, B=0x36, C=0x81), dict(A=0x5a, B=0x5a, C=0x5a))
    cases = product(matrix(), (0, 1), payloads, (False, True))
    for index, (row, head, data, reset) in enumerate(cases, 1):
        # Reach each precondition through ordinary external handshakes.
        bench.append("drive(1,0,0,0); tick;")
        if head:
            bench.append("drive(0,1,0,0); tick; drive(0,0,1,0); tick;")
        for word in row.before.words:
            bench.append(f"drive(0,1,0,{data[word]}); tick;")
        if row.before.words and not row.before.pipe_valid:
            bench.append("drive(0,0,0,0); tick;")

        def sample(state, pointer, offer=None, ready=False, rst=False):
            edge = step(state, offer, ready, reset=rst)
            bench.append(f"drive({int(rst)},{int(offer is not None)},{int(ready)},{data.get(offer, 0)});")
            # Reset forces quiet outputs in this RTL. Ignore all invalid payloads.
            live = () if rst else state.words
            bench.append(f"sample({index},{len(live)});")
            control = (state.pipe_valid, edge.up_ready, edge.dn_valid, edge.accepted, edge.popped)
            bits = ''.join('1' if bit else '0' for bit in control)
            words = [data[w] for w in live] + [0, 0]
            expected.append(f"{index} {pointer}{state.credits:03b}{state.fifo_count:02b}{bits} "
                            f"{words[0]:02x} {words[1]:02x}")
            return edge

        if reset:
            sample(row.before, head)
        before = sample(row.before, head, row.offer, row.dn_ready, reset)
        bench.append("tick;")
        if reset:
            sample(before.after, 0, row.offer, row.dn_ready, True)
        sample(before.after, 0 if reset else head ^ int(before.popped))
    if index != 160 or len(expected) != 480:
        raise ValueError("unexpected case inventory")
    return "\n".join(bench + ["end", "endmodule", ""]), expected


def run(out, suite):
    out.mkdir()
    for name, pin in PINS.items():
        if sha256((suite / name).read_bytes()).hexdigest() != pin:
            raise OSError(f"unexpected OSS CAD Suite 20261216 file {name}")
    bench, expected = generate()
    (out / "bridge.sv").write_text(bench)
    (out / "expected.txt").write_text("\n".join(expected) + "\n")
    (out / "symbolic.sv").write_bytes(Path(__file__).with_name("symbolic.sv").read_bytes())
    env = dict(os.environ, TMPDIR=str(out.resolve()))
    tools = suite.resolve() / "bin"
    subprocess.run([tools / "iverilog", "-g2012", "-s", "bridge", "-o", "bridge.vvp",
                    "symbolic.sv", "bridge.sv"], cwd=out, env=env, check=True, timeout=30)
    with (out / "actual.txt").open("w") as stream:
        subprocess.run([tools / "vvp", "bridge.vvp"], cwd=out, env=env, stdout=stream, check=True, timeout=30)
    actual = (out / "actual.txt").read_text().splitlines()
    for line, (want, got) in enumerate(zip_longest(expected, actual), 1):
        if want != got:
            raise ValueError(f"sample {line} expected {want!r}, got {got!r}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--suite", type=Path, default=Path.home()/".cache/wingnut-eda/oss-cad-suite")
    args = parser.parse_args()
    try:
        run(args.out, args.suite)
    except ValueError as exc:
        sys.exit(f"FIFO mismatch: {exc}")
    except (OSError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"Tool error: {exc}\n")
    print("FIFO agreement on 160 cases and 480 pre-edge, post-edge and reset samples.")
