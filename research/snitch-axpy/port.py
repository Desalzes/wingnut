"""Generate a standalone Snitch 8142c0f tb_memory_axi.sv overlay for issue #67.

Run python3 port.py INPUT_SV OUTPUT_SV [--depth 32]. Use a fresh OUTPUT_SV
in place of the original in the simulator source list. Never compile both.
Pass +wingnut_gap=1|4|16 and +wingnut_latency=1|8|32 to the *_bin.vlt
binary after the ELF and IPC arguments. The stock wrapper drops extra args.
Require the expected WINGNUT_CONFIG line in stdout. Defaults are 1/1.

Depth 1 preserves stock AXI credits. Use depth 32 throughout a controlled
matrix, including its own 1/1 control. Trace cycles start at 0 on the first
rising edge out of reset. Match accepts to responses in FIFO order. Stalls
count blocked backing-port request cycles since the preceding grant.
"""

import argparse
import hashlib
from pathlib import Path

SOURCE_SHA256 = "8040b04c27dc4631995e6fbd59fae3c7b8e3935fdc1a41b67cdd79cbba355ccc"
DEPTHS = (1, 8, 32)


def generate(source: Path, destination: Path, depth: int = 1) -> None:
    if depth not in DEPTHS:
        raise ValueError(f"Expected adapter depth in {DEPTHS}")
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("Expected unmodified Snitch 8142c0f target/sim/tb/tb_memory_axi.sv")

    text = raw.decode()
    fragment = Path(__file__).with_name("port.svh").read_text()
    # Keep the original registered DPI read data and valid as pipeline stage 1.
    edits = (
        ("  axi_to_mem_intf #(", fragment + "\n  axi_to_mem_intf #(", 1),
        (".NUM_BANKS     (1)", ".BUF_DEPTH     (WingnutDepth),\n    .NUM_BANKS     (1)", 1),
        (".mem_gnt_i   (1'b1), // Always ready", ".mem_gnt_i   (wingnut_gnt),", 1),
        (".mem_rvalid_i(mem_req_q)", ".mem_rvalid_i(wingnut_valid)", 1),
        (".mem_rdata_i (mem_rdata_q)", ".mem_rdata_i (wingnut_data)", 1),
        ("`FF(mem_req_q, mem_req, '0)", "`FF(mem_req_q, wingnut_accept, '0)", 1),
        ("if (rst_ni && mem_req)", "if (rst_ni && wingnut_accept)", 2),
    )
    for anchor, replacement, count in edits:
        if text.count(anchor) != count:
            raise ValueError(f"Unexpected source layout at {anchor!r}")
        text = text.replace(anchor, replacement)
    with destination.open("x", encoding="utf-8") as output:
        output.write(text.replace("@DEPTH@", str(depth)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_sv", type=Path)
    parser.add_argument("output_sv", type=Path)
    parser.add_argument("--depth", type=int, choices=DEPTHS, default=1)
    args = parser.parse_args()
    try:
        generate(args.input_sv, args.output_sv, args.depth)
    except (OSError, ValueError) as error:
        parser.error(str(error))
