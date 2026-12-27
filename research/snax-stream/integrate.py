"""Attach the common frozen tile and observers to a fresh generated SNAX lab."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from external import overlay
from stage import replace, verify

RTL = HERE / "rtl"
TC = Path("target/snitch_cluster")
GEN = TC / "generated"
ACC = GEN / "snax_alu"
MODEL = ACC / "snax_alu_Streamer.sv"
STREAM = ACC / "snax_alu_streamer_wrapper.sv"
TOP = ACC / "snax_alu_wrapper.sv"
HARNESS = TC / "test/testharness.sv"
DRIVER = Path("target/common/test/verilator_lib.cc")
PINS = {
    MODEL: "5c0acb298a7ce293e4fdb1199c49db6f56ab5b7f6a8b0c6987f117107978a76c",
    STREAM: "4b2fda07899872eb98dd4df68da0562518b78649ca2fdf5dac521c7049ddbcdc",
    TOP: "7e6267f9ebf6248b581d7cef119d47828d572d69f473b4b6e77080c160c83a0d",
    HARNESS: "4b1c1df6958244dd902a5a8440b4dd0800309af843c3777288d65937623faa28",
    DRIVER: "58f91bc22f61fb024c9419fc6066eb332948aa1a08040b922479bfa92dd12ac2",
}
CONFIG = json.loads((HERE / "protocol.json").read_bytes())

LOAD = r"""
    // HTIF has loaded the ELF. The external job exists before reset release.
    {
        std::ifstream job("host.bin", std::ios::binary);
        std::vector<uint8_t> image(0x6800);
        job.read(reinterpret_cast<char *>(image.data()), image.size());
        if (!job || job.peek() != EOF || image[0] > 1) throw std::runtime_error("bad job image");
        MEM.write(0x81000000, image.size(), image.data(), nullptr);
    }
    auto &top = wn_model;
    top = std::make_unique<Vtestharness>();
"""

FINISH = r"""
    // Stock HTIF may treat a signal as a clean exit. A trial must terminate
    // normally and the separate reader checks the actual tohost store.
    std::signal(SIGINT, SIG_DFL);
    std::signal(SIGTERM, SIG_DFL);
    std::signal(SIGABRT, SIG_DFL);
    const int rc = htif_t::run();
    // Destroy the model before Verilator's default context is torn down.
    auto model = std::move(wn_model);
    if (!model || !done()) return 125;
    model->final();
    model.reset();
    std::vector<uint8_t> image(0x6800);
    MEM.read(0x81000000, image.size(), image.data());
    std::ofstream output("final.bin", std::ios::binary);
    output.write(reinterpret_cast<const char *>(image.data()), image.size());
    output.close();
    if (!output) return 126;
    std::cout << "WN_EXIT " << std::dec << rc << " TIME " << TIME << std::endl;
    return rc;
"""


def driver(text):
    text = replace(text, '#include <filesystem>', '#include <filesystem>\n#include <csignal>\n'
                   '#include <fstream>\n#include <stdexcept>')
    text = replace(text, 'vluint64_t TIME = 0;', 'vluint64_t TIME = 0;\n'
                   'static std::unique_ptr<Vtestharness> wn_model;')
    text = replace(text, '    return htif_t::run();', FINISH)
    return replace(text, '    auto top = std::make_unique<Vtestharness>();', LOAD)


def expose(text):
    # Bring the *actual* configuration fire and state across two module boundaries.
    head = "module snax_alu_Streamer("
    text = replace(text, head, head + "\n  output wn_fire_o,\n  output wn_busy_o,")
    body, end = text.rsplit("endmodule", 1)
    if end.strip() or head not in body[body.rfind("\nmodule "):]:
        raise ValueError("unexpected generated top")
    return body + "  assign wn_fire_o = streamer_config_fire;\n  assign wn_busy_o = cstate;\nendmodule" + end


def bridge(text):
    text = replace(text, "  input  logic clk_i,", "  output logic wn_fire_o,\n"
                   "  output logic wn_busy_o,\n  input  logic clk_i,")
    inst = "snax_alu_Streamer i_snax_alu_streamer_top ("
    return replace(text, inst, inst + "\n    .wn_fire_o, .wn_busy_o,")


def attach(text, tile):
    marker = "\n);\n"
    header, rest = text.split(marker, 1)
    if "module snax_alu_wrapper" not in header or "i_snax_alu_shell_wrapper" not in rest:
        raise ValueError("unexpected generated shell")
    wrapper = (header + marker + (RTL / "wrapper_body.svh").read_text() +
               (RTL / "trace.svh").read_text() + "\nendmodule\n")
    return wrapper + (RTL / "wn_attachment.sv").read_text() + "\n" + tile


def install(work, tile):
    work, tile = work.resolve(strict=True), tile.resolve(strict=True)
    sx = work / "snax_cluster"
    if sx.resolve() != sx or not (work / "cache/llvm-firtool").is_dir():
        raise ValueError("use a fresh generated lab")
    verify.check_hash(tile, CONFIG["reference_rtl_sha256"])
    for name, digest in PINS.items():
        file = sx / name
        if file.resolve() != file or file.stat().st_nlink != 1:
            raise ValueError(f"expected private file {file}")
        verify.check_hash(file, digest)
    generated = (sx / GEN / "snax_alu_cluster_wrapper.sv").read_text()
    for item in (".Topology (snitch_pkg::LogarithmicInterconnect)", ".RegisterTCDMCuts (0)",
                 ".SnaxTcdmPorts    ( 2 )", ".snax_tcdm_req_o  ( snax_tcdm_req[1:0] )"):
        if generated.count(item) != 1:
            raise ValueError(f"unexpected cluster geometry {item}")
    if (sx / GEN / "bender_targets.tmp").read_text().split() != [
        "-t", "snitch_cluster", "-t", "snax_alu_cluster", "-t", "snax_alu"
    ]:
        raise ValueError("wrong Bender targets")
    replacements = {
        MODEL: expose((sx / MODEL).read_text()),
        STREAM: bridge((sx / STREAM).read_text()),
        TOP: attach((sx / TOP).read_text(), tile.read_text()),
        HARNESS: replace((sx / HARNESS).read_text(), "endmodule",
                         (RTL / "banks.svh").read_text() + "\nendmodule"),
        DRIVER: driver((sx / DRIVER).read_text()),
    }
    manifest = work / "overlay.json"
    if manifest.exists():
        raise FileExistsError(manifest)
    overlay.apply(sx)
    for rel, content in replacements.items():
        (sx / rel).write_text(content)
    changed = list(PINS) + [DRIVER.parent / file for file in overlay.PINS]
    fingerprints = {str(p): sha256((sx / p).read_bytes()).hexdigest() for p in changed}
    with manifest.open("x") as f:
        json.dump(fingerprints, f, indent=2, sort_keys=True)
        f.write("\n")
    return fingerprints


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ("work", "tile"):
        parser.add_argument(item, type=Path)
    print(json.dumps(install(**vars(parser.parse_args())), indent=2, sort_keys=True))
