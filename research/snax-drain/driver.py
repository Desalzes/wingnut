"""Build and identify the isolated post-HTIF driver. No model execution."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

ORIGINAL = "35e05319deefa5268655abc707bc275a240f3613804c3e80b45e8a7027450e0f"
CHANGED = "5d80bbdfd6ee496491855f644e14a3b08a3734c3ef0444b38036842d63657cf1"
COMPILER = "5c3bdb89743247466eb85c4fed1e194054a62f9dc4cde0aaa6cc292245fee31c"
SOURCE = "verilator_lib.cc"
OBJECT = "verilator_lib.o"
MODEL = "snitch-drain.vlt"
LINK = ("tb/bootrom.o", "tb/ipc.o", "tb/common_lib.o", "tb/verilator_lib.o", "tb/tb_bin.o",
        "vlt/verilated.o", "vlt/verilated_dpi.o", "vlt/verilated_timing.o", "vlt/verilated_threads.o",
        "generated/bootdata.o", "Vtestharness__ALL.a", "lib/libfesvr.a")

DRAIN = r"""    // EXP-072: suspended immediately after the HTIF falling-edge poll.
    static_assert(HTIFTimeInterval == 200);
    const auto host_ticks = TIME;
    if ((rc != 0 && rc != 3) || model->clk_i || !model->rst_ni ||
        Verilated::gotFinish() || Verilated::gotError() ||
        host_ticks < 200 || host_ticks % 200 || host_ticks > 2 + 2 * 5000000 - 200)
        return 125;
    std::vector<uint8_t> snapshot(0x6800);
    MEM.read(0x81000000, snapshot.size(), snapshot.data());
    // Same half-step order as Sim::main, with no further HTIF switch.
    for (int step = 0; step < HTIFTimeInterval; ++step) {
        model->clk_i = !model->clk_i;
        model->rst_ni = 1;
        model->eval();
        ++TIME;
        if (Verilated::gotFinish() || Verilated::gotError()) return 125;
    }
    if (model->clk_i || !model->rst_ni || TIME != host_ticks + 200) return 125;
"""
GUARD = """    if (Verilated::gotFinish() || Verilated::gotError() || image != snapshot) return 125;
"""
EXIT = '    std::cout << "WN_EXIT " << std::dec << rc << " TIME " << TIME << std::endl;'
REPORT = EXIT.replace("<< TIME", "<< host_ticks") + """
    std::cout << "WN_DRAIN 200 TIME " << TIME << std::endl;
    if (!std::cout) return 126;"""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def patched(source):
    require(hashlib.sha256(source).hexdigest() == ORIGINAL, "unexpected original driver")
    text = source.decode()
    for anchor, prefix in (("    model->final();", DRAIN), ('    std::ofstream output(', GUARD)):
        require(text.count(anchor) == 1, "unexpected driver layout")
        text = text.replace(anchor, prefix + anchor)
    require(text.count(EXIT) == 1, "unexpected exit message")
    data = text.replace(EXIT, REPORT).encode()
    require(hashlib.sha256(data).hexdigest() == CHANGED, "changed driver patch")
    return data


def digest(path):
    require(path.is_file() and path == path.resolve(), "expected regular file " + path.name)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inputs(work):
    target = work / "snax_cluster/target"
    source = target / "common/test" / SOURCE
    require(digest(source) == ORIGINAL, "unexpected original driver")
    build = target / "snitch_cluster/work-vlt"
    return patched(source.read_bytes()), {name: digest(build / name) for name in LINK}


def artifacts(work, output):
    source, objects = inputs(work)
    require(digest(output / SOURCE) == CHANGED and (output / SOURCE).read_bytes() == source,
            "unexpected drain source")
    obj, model = digest(output / OBJECT), digest(output / MODEL)
    require(obj != objects["tb/verilator_lib.o"] and os.access(output / MODEL, os.X_OK)
            and model != digest(work / "snax_cluster/target/snitch_cluster/bin/snitch_cluster.vlt"),
            "unmodified driver or invalid executable")
    return dict(original_sha256=ORIGINAL, source_sha256=CHANGED, compiler_sha256=COMPILER,
                objects=objects, object_sha256=obj, model_sha256=model)


def encode(record):
    return (json.dumps(record, sort_keys=True) + "\n").encode()


def verify(work, output):
    """Recheck pinned delta, original objects and the recorded link products.

    A second independent build must compare the resulting identity to prove
    reproducibility. This function never invokes a compiler or simulator.
    """
    require(not output.is_symlink(), "linked output")
    work, output = work.resolve(strict=True), output.resolve(strict=True)
    require({p.name for p in output.iterdir()} == {SOURCE, OBJECT, MODEL, "driver.json"}
            and all(p.is_file() and not p.is_symlink() and p.stat().st_nlink == 1
                    for p in output.iterdir()), "unexpected driver artifact inventory")
    result = artifacts(work, output)
    require((output / "driver.json").read_bytes() == encode(result), "driver record mismatch")
    return result


def build(stock, work, output):
    stock, work = stock.resolve(strict=True), work.resolve(strict=True)
    require(not output.is_symlink(), "linked output")
    output = output.resolve()
    for root in (stock, work, Path(__file__).resolve().parents[2]):
        require(not output.is_relative_to(root), "use a separate new output directory")
    source, objects = inputs(work)
    env = stock / "snax_cluster/.pixi/envs/default"
    cc = env / "bin/x86_64-conda-linux-gnu-c++"
    require(digest(cc) == COMPILER, "different compiler")
    tc = work / "snax_cluster/target/snitch_cluster"
    vlt = tc / "work-vlt"
    inc = env / "share/verilator/include"
    lib = env / "lib"
    require(not list(lib.glob("libfesvr.*")) and
            list((vlt / "lib").glob("libfesvr.*")) == [vlt / "lib/libfesvr.a"], "ambiguous FESVR")
    output.mkdir(mode=0o700)
    (output / SOURCE).write_bytes(source)
    # Compile from the destination using a basename so __FILE__ does not
    # embed the name of this particular output directory in the object.
    variables = dict(PATH=f"{env}/bin:/usr/bin:/bin", HOME=str(output), TMPDIR=str(output),
                     LC_ALL="C", LD_LIBRARY_PATH=str(lib))
    common = ["-std=c++20", "-pthread", "-latomic"]
    includes = (vlt, inc, inc / "vltstd", vlt / "riscv-isa-sim/include",
                tc.parent / "common/test", tc / "test")
    compile_cmd = [
        cc, "-fvisibility-inlines-hidden", "-fmessage-length=0", "-march=nocona", "-mtune=haswell",
        "-ftree-vectorize", "-fPIC", "-fstack-protector-strong", "-fno-plt", "-O2",
        "-ffunction-sections", "-pipe", "-isystem", env / "include", *common,
        *(s for path in includes for s in ("-I", path)), "-c", SOURCE, "-o", OBJECT]
    link_cmd = [
        cc, "-Wl,-O2", "-Wl,--sort-common", "-Wl,--as-needed", "-Wl,-z,relro", "-Wl,-z,now",
        "-Wl,--disable-new-dtags", "-Wl,--gc-sections", "-Wl,--allow-shlib-undefined",
        f"-Wl,-rpath,{lib}", f"-Wl,-rpath-link,{lib}", f"-L{lib}", *common,
        "-L", vlt / "lib", "-o", MODEL,
        *(OBJECT if name == "tb/verilator_lib.o" else vlt / name for name in LINK[:-1]), "-lfesvr"]
    for cmd in (compile_cmd, link_cmd):
        subprocess.run(cmd, check=True, cwd=output, env=variables)
    record = artifacts(work, output)
    require(record["objects"] == objects and digest(cc) == COMPILER, "changing build inputs")
    with (output / "driver.json").open("xb") as stream:
        stream.write(encode(record))
    return verify(work, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stock", "work", "output"):
        parser.add_argument(name, type=Path)
    print(json.dumps(build(**vars(parser.parse_args())), sort_keys=True))
