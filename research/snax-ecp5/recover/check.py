"""Recover EXP-075 inputs from an isolated SNAX clone, or check an existing receipt."""

import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1] / "snax-stream"
PROTOCOL = "37bdb22545e1453f9d649166c419569c1a5ff529a7e763e01e6e1cfefb9187d7"
MANIFEST = "7827a8b18b01e9a2318a2881793e3efe37b9060bb25d7967be2111c3e6d76b8c"


def pinned(path, expected):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular file at {path}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA256 mismatch in {path}")
    return data


def check_kit(root):
    for row in pinned(HERE / "kit.sha256", MANIFEST).decode().splitlines():
        digest, name = row.split()
        pinned(root / name, digest)


check_kit(KIT)
spec = json.loads(pinned(HERE.parent / "protocol.json", PROTOCOL))
sys.path.insert(0, str(KIT))
import integrate
import stage

verify = stage.verify
verify.require(spec["snax_revision"] == verify.SNAX, "wrong SNAX pin")
SX = Path("snax_cluster")
LINK = "hw/chisel_acc/subprojects/chisel-float"
EDITS = {
    stage.CFG: (
        stage.prepare_config, verify.INPUTS[stage.CFG],
        "13853716097034003c08af7a657cabf8e869fc22cbbb3e3ad4724aa9f3f85de4",
    ),
    stage.READER: (
        stage.prepare_reader,
        "e5249cc7d2d6aa9c1170f7e01b7bc8c8929efa0b7acdf368d80f46e5cba23795",
        "4a5ed3473dd1e25891459fa4e5755c60cf2b2e2417864ef62fd79f5bbb14a7bb",
    ),
    stage.QUEUE: (
        stage.prepare_queue,
        "367708138beee1a786be2e6f9841d984c54b224b799decf8607d52b1cd2f16a0",
        "220b11f3ce49c696e3cd5fca652c406011378dddd0c04465aaa6958fa5302c9d",
    ),
}
PRE = (integrate.MODEL, integrate.STREAM, integrate.TOP)
RTL = {name: spec["pinned_rtl"][name] for name in (integrate.MODEL.name, integrate.STREAM.name)}
RTL["header.svh"] = spec["pinned_rtl"]["header"]


def check_jvm(lab):
    lines = (verify.KIT / "jvm.sha256").read_text().splitlines()
    pins = {name: digest for digest, name in map(str.split, lines)}
    verify.require(len(pins) == 526, "unexpected JVM inventory")
    verify.jvm_files(lab, pins)


def prepare(stock):
    source = stock / "snax_cluster"
    verify.source(source)
    verify.packages(stock, source)
    check_jvm(stock)
    verify.require(not SX.exists(), "expected fresh clone")
    stage.clone(source, SX.absolute(), verify.SNAX)
    stage.clone(source / LINK, (SX / LINK).absolute(), verify.LINKS[LINK])
    for name, (edit, before, after) in EDITS.items():
        path = SX / name
        path.write_text(edit(pinned(path, before).decode()))
        verify.check_hash(path, after)
    verify.require(not (SX / integrate.GEN).exists(), "expected fresh generated directory")


def receipt():
    return json.dumps({
        "experiment": spec["experiment_id"], "protocol_sha256": PROTOCOL,
        "kit_sha256": MANIFEST, "target": "rtl-snax-gen", "snax": verify.SNAX,
        "chisel_float": verify.LINKS[LINK],
        "staged": {name: edit[2] for name, edit in EDITS.items()},
        "preimages": {p.name: integrate.PINS[p] for p in PRE},
        "rtl": RTL,
    }, sort_keys=True)


def derive(root):
    raw = {p: pinned(root / p, integrate.PINS[p]) for p in PRE}
    head, marker, rest = raw[integrate.TOP].partition(b"\n);\n")
    verify.require(marker and b"i_snax_alu_shell_wrapper" in rest, "wrong header boundary")
    return {
        integrate.MODEL.name: integrate.expose(raw[integrate.MODEL].decode()).encode(),
        integrate.STREAM.name: integrate.bridge(raw[integrate.STREAM].decode()).encode(),
        "header.svh": head + marker,
    }


def check_rtl(rtl):
    if rtl.is_symlink() or {p.name for p in rtl.iterdir()} != set(RTL):
        raise ValueError("unexpected RTL inventory")
    for name, pin in RTL.items():
        pinned(rtl / name, pin)


def check_generated(root):
    gen = root / integrate.GEN
    expected = {root / path for path in PRE}
    expected.update({
        gen / "snax_forge.f",
        root / integrate.ACC / "snax_alu_csrman_wrapper.sv",
        root / integrate.ACC / "snax_alu_reqrspman_ReqRspManager.sv",
    })
    files = {p for p in gen.rglob("*") if p.is_file()}
    verify.require(files == expected, f"unexpected generated files {files ^ expected}")
    verify.require(not (gen / "snax_forge.f").read_bytes(), "unexpected forge list")


def export(rtl):
    check_jvm(Path.cwd())
    for name, (_, _, after) in EDITS.items():
        pinned(SX / name, after)
    check_generated(SX)
    for name, data in derive(SX).items():
        with (rtl / name).open("xb") as out:
            out.write(data)
    check_rtl(rtl)
    print("RECEIPT " + receipt())


def check(out):
    check_rtl(out / "rtl")
    verify.require((out / "status").read_bytes() == b"0\n", "failed generator")
    verify.require((out / "receipt.json").read_bytes() == (receipt() + "\n").encode(),
                   "receipt mismatch")


if __name__ == "__main__":
    action, path = sys.argv[1:]
    {"stage": prepare, "export": export, "verify": check}[action](Path(path))
