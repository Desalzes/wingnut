"""Check the EXP-071 built image, sources and explicit passive-observer variant."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
KIT = HERE.parent / "snax-stream"
sys.path[:0] = [str(HERE), str(KIT)]
import firmware
import identity
from diagnostics import probe
from external.trace import require
from rtl import elaboration as rtl
from rtl.test_elaboration import CASES

SPEC_SHA = "fd73b1ae54afac397df13750457d23b5e1e387abd2241f2d5efcc1cbad1e0182"
OLD_KIT = "98f72d88c45c0378459743fe05711223a7bb27e4bd6fd15bf6678e252448956b"
APP_SHA = "fd28c5a9e1f9abc47806ce37be25cdadd92f14201bfd5509a5d724d43af3e7d0"
PINS = rtl.PINS | {rtl.HARNESS: probe.AFTER}


def sources():
    require(identity.digest(HERE / "protocol.json") == SPEC_SHA, "changed registration")
    diag = sorted(p.relative_to(KIT) for p in (KIT / "diagnostics").iterdir()
                  if p.is_file() and p.suffix not in (".md", ".pyc"))
    old = identity.sources() | identity.inventory(KIT, diag)
    require(sha256(identity.manifest(old)).hexdigest() == OLD_KIT, "changed parent kit")
    own = sorted(p.name for p in HERE.iterdir() if p.is_file() and p.suffix not in (".md", ".pyc"))
    return {f"snax-stream/{k}": h for k, h in old.items()} | {
        f"snax-retire/{k}": h for k, h in identity.inventory(HERE, own).items()}


def topology(inputs):
    raw = {key: rtl.normalize(key, inputs[key]) for key in PINS}
    text = {key: rtl.compact(content.decode()) for key, content in raw.items()}
    report = dict(geometry=rtl.geometry(text), queues=rtl.queues(text[rtl.MODEL]),
                  csr=rtl.csr(text, raw[rtl.HEADER].decode()), attachment=rtl.attachment(text, raw))
    for name, expected in PINS.items():
        require(sha256(raw[name]).hexdigest() == expected, "unexpected source digest " + name)
    report["verilator"] = rtl.postbuild(raw, inputs)
    return report


def inputs(root):
    return {k: rtl.read(root, k) for k in (*PINS, *rtl.POST)}


def exercise(work):
    """Mutate in memory only. Preserve all 31 registered structural controls."""
    data = inputs(work / "snax_cluster")
    original = topology(data)
    prefix = data[rtl.STAMP].partition(rtl.CFG.encode())[0]
    for name in (rtl.STAMP, rtl.FILES, rtl.DEPS):
        data[name] = data[name].replace(prefix, b"/relocated/lab/")
    require(original == topology(data), "location affects topology")
    for key, before, after, why in CASES:
        require(before.encode() in data[key], "missing mutation site")
        changed = data[key].replace(before.encode(), after.encode(), 1)
        try:
            topology(data | {key: changed})
        except ValueError as exc:
            require(why in str(exc), f"wrong rejection for {key}: {exc}")
        else:
            raise ValueError("accepted mutation in " + key)
    require(len(CASES) == 31 and original == topology(data), "changed controls")
    return dict(relocated=True, rejected=len(CASES))


def hardware(work):
    sx = work / "snax_cluster"
    verify = identity.stage.verify
    require(verify.git(sx, "rev-parse", "HEAD") == verify.SNAX, "SNAX revision")
    for path, rev in verify.LINKS.items():
        verify.revision(sx / path, rev)
    verify.checkout(sx)
    observed = probe.observed_design(work)
    structure = topology(inputs(sx))
    require(observed == structure["verilator"], "different elaboration")
    overlay = json.loads((work / "overlay.json").read_bytes())
    tracked = set(identity.PREPARED) | {p for p in overlay if "/generated/" not in p and
                                       not p.endswith("/testharness.sv")}
    require(set(verify.git(sx, "diff", "--name-only", "HEAD", "--").splitlines()) == tracked,
            "unexpected tracked changes")
    files = ("Makefile", "control.h", "pack.h", "wingnut-stream.c")
    extras = verify.git(sx, "ls-files", "--others", "--exclude-standard").splitlines()
    require(sorted(extras) == sorted(str(identity.APP / p) for p in files), "application inventory")
    app = identity.inventory(sx / identity.APP, files)
    expected = identity.inventory(KIT / "sw", files) | {"wingnut-stream.c": APP_SHA}
    require(app == expected, "unexpected firmware source")
    elf = firmware.verify(sx / identity.ELF)
    return dict(snax=verify.SNAX, overlay_sha256=identity.OVERLAY_SHA, harness_sha256=probe.AFTER,
                structure=structure, sources=app, elf_sha256=elf["elf_sha256"],
                load_sha256=elf["load_sha256"], model_sha256=identity.digest(sx / identity.MODEL),
                objects=identity.inventory(sx / identity.TC / "work-vlt", identity.LINK))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=lambda p: Path(p).resolve(strict=True), nargs="?")
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    if not args.work:
        sys.stdout.buffer.write(identity.manifest(sources()))
    else:
        print(json.dumps((exercise if args.controls else hardware)(args.work), sort_keys=True))
