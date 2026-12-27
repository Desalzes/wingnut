"""Create a fresh SNAX checkout and generate the common one-channel RTL inputs."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tools"))
import verify

CFG = "target/snitch_cluster/cfg/snax_alu_cluster.hjson"
CHISEL = "hw/chisel/src/main/scala/snax/"
QUEUE = CHISEL + "utils/ComplexQueue.scala"
READER = CHISEL + "readerWriter/Reader.scala"
CONFIG_EDITS = (
    ('"snax_alu_cluster", "sparse_interconnect"', '"snax_alu_cluster"'),
    ('sparse_interconnect: true', 'sparse_interconnect: false'),
    ('snax_tcdm_ports: 12,', 'snax_tcdm_ports: 2,'),
    ('            sparse_interconnect_config: [[12, 1]],\n', ''),
    ('spatial_bounds: [[4], [4]]', 'spatial_bounds: [[1]]'),
    ('spatial_bounds: [[4]]', 'spatial_bounds: [[1]]'),
    ('temporal_dim: [1, 1]', 'temporal_dim: [1]'),
    ('num_channel: [4, 4]', 'num_channel: [1]'),
    ('num_channel: [4]', 'num_channel: [1]'),
    ('fifo_depth: [8, 8]', 'fifo_depth: [8]'),
)
PRIORITY = 'fifo_depth: [8],\n            dynamicPriority: [false],\n            higherStaticPriority: [false],'


def replace(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError(f"expected {count} occurrence(s) of {old!r}")
    return text.replace(old, new)


def prepare_config(text):
    for old, new in CONFIG_EDITS:
        text = replace(text, old, new)
    return replace(text, "fifo_depth: [8],", PRIORITY, 2)


def prepare_reader(text):
    # No other readers in this elaboration. Writers and address FIFOs stay registered.
    field = 'moduleNamePrefix = s"${moduleNamePrefix}_Reader_DataBuffer"\n'
    text = replace(text, field, 'fallThrough      = true,\n      ' + field)
    # The general responder has a disabled-lane path from request fire to fake
    # data valid. With flow-through this makes a combinational loop before
    # constant folding. Specialize the data path to this one always-enabled
    # channel. Keep credit accounting on actual requests and FIFO pops.
    return replace(text, 'buffer <> responser.out.data',
                   '''require(!param.configurableChannel && param.tcdmParam.numChannel == 1)
      buffer.valid := io.tcdmRsp.head.valid
      buffer.bits  := io.tcdmRsp.head.bits.data
      responser.out.data.ready := buffer.ready''')


def prepare_queue(text):
    text = replace(text, 'moduleNamePrefix: String  = "unnamed_cluster"\n) extends Module',
                   'moduleNamePrefix: String  = "unnamed_cluster",\n  fallThrough:      Boolean = false\n) extends Module')
    return replace(text, 'new Queue(UInt(smallWidth.W), depth, pipe)',
                   'new Queue(UInt(smallWidth.W), depth, pipe, flow = fallThrough)')


def clone(repo, dest, rev):
    subprocess.run(["git", "clone", "--quiet", "--no-local",
                    "--no-checkout", "--", repo, dest], check=True)
    subprocess.run(["git", "-C", dest, "checkout", "--quiet", "--detach", rev], check=True)
    verify.revision(dest, rev)


def stage(stock, out):
    stock = stock.resolve(strict=True)
    out = out.resolve()
    if out.is_relative_to(stock) or out.is_relative_to(HERE.parents[1]):
        raise ValueError("choose an external directory distinct from the stock lab")
    source = stock / "snax_cluster"
    verify.source(source)
    verify.packages(stock, source)
    verify.checkout(source)
    verify.rtl(stock, source)
    out.mkdir()
    dest = out / "snax_cluster"
    clone(source, dest, verify.SNAX)
    for part, rev in verify.LINKS.items():
        clone(source / part, dest / part, rev)
    verify.source(dest)
    shutil.copyfile(source / "Bender.lock", dest / "Bender.lock")
    shutil.copytree(source / ".bender", dest / ".bender", symlinks=True)
    verify.checkout(dest)
    archive = Path("target/snitch_cluster/work-vlt/riscv-isa-sim") / verify.SPIKE
    (dest / archive).parent.mkdir(parents=True)
    shutil.copyfile(source / archive, dest / archive)
    for filename, function, expected in (
        (CFG, prepare_config, verify.INPUTS[CFG]),
        (QUEUE, prepare_queue, "367708138beee1a786be2e6f9841d984c54b224b799decf8607d52b1cd2f16a0"),
        (READER, prepare_reader, "e5249cc7d2d6aa9c1170f7e01b7bc8c8929efa0b7acdf368d80f46e5cba23795"),
    ):
        file = dest / filename
        verify.check_hash(file, expected)
        file.write_text(function(file.read_text()))
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("out", type=Path)
    print(stage(**vars(parser.parse_args())))
